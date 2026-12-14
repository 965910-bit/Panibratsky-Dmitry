#!/usr/bin/env python3
"""Bounded GA4 and Search Console monitors using the dedicated WIF identity.

Manual previews only read and never send reports or change GitHub issues.
Scheduled delivery is separately gated by the protected workflow, a repository
variable, the exact schedule, and Cloud's OIDC condition. Google requests are
read-only, including GA4 runReport and Search Console URL Inspection POSTs.
"""
import os
import re
import sys
import time
import urllib.error
from urllib.parse import quote, urlsplit

import analytics_ga4_form_privacy_monitor as form_monitor
import analytics_ga4_reports_diagnostic as ga4_reports
import analytics_ga4_reports_monitor as weekly_monitor
import analytics_ga4_search_outbound_monitor as search_monitor
import analytics_ga4_privacy_inventory as privacy
import analytics_ga4_wif_read as ga4
import engine_snapshot
import telegram_report
import webmaster_google_diagnostic as gsc_diagnostic
import webmaster_google_full_inspection as inspection
import webmaster_google_monitor as daily_monitor
import webmaster_google_queries as google_queries
import webmaster_google_wif_read as gsc
from webmaster_actions import MAP
from webmaster_readonly import DOMAIN_PROPERTY, GOOGLE_API, SITE, SnapshotError, request_json

PREVIEWS = {
    'ga4_privacy_preview': 'ga4_privacy',
    'ga4_report_preview': 'ga4_report',
    'gsc_monitor_preview': 'gsc_monitor',
    'gsc_inspection_preview': 'gsc_inspection',
    'gsc_demand_preview': 'gsc_demand',
    'engine_gsc_preview': 'engine_snapshot',
}
SCHEDULES = {
    '17 6 * * *': 'ga4_privacy',
    '53 11 * * 1': 'ga4_report',
    '29 10 * * *': 'gsc_monitor',
    '40 6 * * *': 'engine_snapshot',
    # Full GSC inspection is intentionally not scheduled: owner selected no_send.
}
MAX_INSPECTION_URLS = 100
INSPECTION_MAX_SECONDS = 900
MAX_SITEMAPS = 5000
SITEMAPS_URL = GOOGLE_API + '/sites/' + quote(DOMAIN_PROPERTY, safe='') + '/sitemaps'
SAFE_INSPECTION_ERRORS = frozenset('inspection_' + item for item in (
    'http_401', 'http_403', 'http_429', 'request', 'timeout', 'network', 'unexpected'))


class MonitorError(Exception):
    """A fixed, non-sensitive failure category."""


def check_context(env):
    """Reject unexpected refs, workflows, inputs and schedule attempts before auth."""
    repo = env.get('GITHUB_REPOSITORY', '')
    if not isinstance(repo, str) or not ga4.REPO_PATTERN.fullmatch(repo):
        raise MonitorError('context_rejected')
    expected = {
        'GITHUB_REF': 'refs/heads/main',
        'GITHUB_REF_PROTECTED': 'true',
        'GITHUB_REPOSITORY_ID': ga4.REPOSITORY_ID,
        'GITHUB_REPOSITORY_OWNER_ID': ga4.OWNER_ID,
        'GITHUB_WORKFLOW_REF': repo + '/' + ga4.MAIN_WORKFLOW + '@refs/heads/main',
        'GITHUB_RUN_ATTEMPT': '1',
    }
    if any(env.get(name) != value for name, value in expected.items()):
        raise MonitorError('context_rejected')
    sha = env.get('GITHUB_SHA', '')
    if (not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{40}', sha)
            or env.get('SCM_WIF_WORKFLOW_SHA') != sha):
        raise MonitorError('context_rejected')
    kind = env.get('SCM_WIF_MONITOR', '')
    event = env.get('GITHUB_EVENT_NAME')
    if event == 'workflow_dispatch':
        if (kind not in PREVIEWS or env.get('SCM_WIF_APPLY') != 'false'
                or env.get('SCM_WIF_EVENT_NAME', '') != ''):
            raise MonitorError('invalid_inputs')
        return 'preview', PREVIEWS[kind]
    if event == 'schedule':
        cron = env.get('SCM_WIF_SCHEDULE_CRON', '')
        if (env.get('SCM_WIF_SCHEDULES_ENABLED') != 'true'
                or cron not in SCHEDULES or kind != SCHEDULES[cron]):
            raise MonitorError('schedule_rejected')
        if (kind != 'ga4_privacy'
                and env.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED', '') not in ('', 'true')):
            raise MonitorError('schedule_rejected')
        return 'scheduled', kind
    raise MonitorError('context_rejected')


def _token(token):
    if not isinstance(token, str) or not ga4.TOKEN.fullmatch(token):
        raise MonitorError('invalid_token')


def read_ga4_privacy(token, *, verify=ga4.verify, get=privacy.get):
    """Read only the three settings monitored by the existing alert jobs."""
    _token(token)
    stream = verify(token, include_stream=True)
    if not isinstance(stream, str) or not ga4.STREAM_NAME.fullmatch(stream):
        raise MonitorError('identity_unconfirmed')
    data = get('v1alpha/' + stream + '/enhancedMeasurementSettings', token)
    if not isinstance(data, dict) or data.get('name') != stream + '/enhancedMeasurementSettings':
        raise MonitorError('identity_unconfirmed')
    result = {}
    for name, field in (('forms', 'formInteractionsEnabled'),
                        ('search', 'siteSearchEnabled'),
                        ('outbound', 'outboundClicksEnabled')):
        value = data.get(field, False)  # Omitted protobuf booleans mean false.
        if type(value) is not bool:
            raise MonitorError('invalid_response')
        result[name] = value
    return result


def read_ga4_report(token, *, verify=ga4.verify, read=ga4_reports.inspect_with_token):
    _token(token)
    if verify(token) is not True:
        raise MonitorError('identity_unconfirmed')
    return read(ga4.PROPERTY, token)


def read_gsc_sitemap(token, *, verify=gsc.verify, request=request_json):
    """Read the fixed domain and its sitemap list; never submit a sitemap."""
    _token(token)
    if verify(token) != 'siteOwner':
        raise MonitorError('identity_unconfirmed')
    response = request(SITEMAPS_URL, token, 'Bearer')
    items = response.get('sitemap', []) if isinstance(response, dict) else None
    if (not isinstance(items, list) or len(items) > MAX_SITEMAPS
            or any(not isinstance(item, dict) or not isinstance(item.get('path'), str)
                   or len(item['path']) > 2048 for item in items)):
        raise MonitorError('invalid_response')
    matched = [item for item in items if item['path'] == MAP]
    if len(matched) > 1:
        raise MonitorError('invalid_response')
    return {'status': 'connected', 'property_type': 'domain', 'permission': 'siteOwner',
            'sitemap': 'present' if matched else 'not_listed',
            'sitemap_health': gsc_diagnostic.sitemap_health(matched[0]) if matched else 'missing'}


def _inspection_urls():
    urls = inspection.URLS
    if (not isinstance(urls, tuple) or not 1 <= len(urls) <= MAX_INSPECTION_URLS
            or len(set(urls)) != len(urls)):
        raise MonitorError('invalid_url_set')
    for url in urls:
        if not isinstance(url, str) or not url.startswith(SITE) or len(url) > 2048:
            raise MonitorError('invalid_url_set')
        parsed = urlsplit(url)
        if (parsed.scheme != 'https' or parsed.netloc != 'scm-news.ru'
                or parsed.query or parsed.fragment or '\\' in parsed.path
                or any(part in ('.', '..') for part in parsed.path.split('/'))
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in url)):
            raise MonitorError('invalid_url_set')
    return urls


def _inspection_error_category(exc):
    # Only print a fixed category, never raw exception text or API responses.
    if isinstance(exc, urllib.error.HTTPError):
        return f'http_{exc.code}' if exc.code in (401, 403, 429) else 'request'
    if isinstance(exc, SnapshotError):
        for status in (401, 403, 429):
            if str(exc) == f'HTTP {status}':
                return f'http_{status}'
        return 'request'
    if isinstance(exc, TimeoutError):
        return 'timeout'
    if isinstance(exc, urllib.error.URLError):
        return 'network'
    return 'unexpected'


def read_gsc_inspection(token, *, full, verify=gsc.verify, call=inspection.request, clock=time.monotonic):
    """Inspect one fixed URL for a preview, or the bounded sitemap when called explicitly."""
    _token(token)
    if type(full) is not bool or verify(token) != 'siteOwner':
        raise MonitorError('identity_unconfirmed')
    urls = _inspection_urls()
    results = []
    # Leave time to deliver a partial report before the job or token expires.
    deadline = clock() + INSPECTION_MAX_SECONDS
    for url in urls if full else urls[:1]:
        if clock() >= deadline:
            break
        try:
            results.append(inspection.classify(url, call(token, url, DOMAIN_PROPERTY)))
        except Exception as exc:
            # A partial scheduled result stays partial; no automatic retry.
            if full:
                break
            raise MonitorError('inspection_' + _inspection_error_category(exc)) from None
    return results, len(urls)


def read_gsc_demand_preview(token, *, preflight=telegram_report.preflight_demand,
                            verify=gsc.verify, fetch=google_queries.fetch_with_token):
    """Discard at most one query row after confirming the approved private chat."""
    preflight()
    _token(token)
    if verify(token) != 'siteOwner':
        raise MonitorError('identity_unconfirmed')
    # Reuse the production query parser, limited to one row. Neither returned
    # query text nor metadata is printed, stored, or sent to Telegram.
    fetch(token, DOMAIN_PROPERTY, row_limit=1)


def read_engine_google(token, *, verify=gsc.verify, snapshot=engine_snapshot.google_snapshot):
    """Reuse the engine's aggregate/sitemap reads with a verified WIF identity."""
    _token(token)
    if verify(token) != 'siteOwner':
        raise MonitorError('identity_unconfirmed')
    # The snapshot implementation ordinarily refreshes legacy OAuth credentials.
    # Here it receives the already-issued short-lived read-only token instead.
    result = snapshot((token,), refresh=lambda access_token: access_token)
    if not isinstance(result, dict) or result.get('status') != 'ok':
        raise MonitorError('source_unavailable')
    return result


def preview(kind, token):
    """No Telegram message or GitHub issue writes, regardless of the result."""
    detail = ''
    if kind == 'ga4_privacy':
        settings = read_ga4_privacy(token)
        keys = ('forms', 'search', 'outbound')
        if not isinstance(settings, dict) or any(type(settings.get(key)) is not bool for key in keys):
            raise MonitorError('invalid_response')
        detail = ''.join('; ' + key + '=' + ('enabled' if settings[key] else 'disabled') for key in keys)
    elif kind == 'ga4_report':
        read_ga4_report(token)
    elif kind == 'gsc_monitor':
        result = read_gsc_sitemap(token)
        health = result.get('sitemap_health') if isinstance(result, dict) else None
        if health not in ('healthy', 'missing', 'error', 'pending', 'unknown'):
            raise MonitorError('invalid_response')
        detail = '; sitemap_health=' + health
    elif kind == 'gsc_inspection':
        rows, _ = read_gsc_inspection(token, full=False)
        if len(rows) != 1:
            raise MonitorError('source_unavailable')
    elif kind == 'gsc_demand':
        read_gsc_demand_preview(token)
        detail = '; max_query_rows=1; report_data_saved=false'
    elif kind == 'engine_snapshot':
        read_engine_google(token)
        detail = '; report_data_saved=false'
    else:
        raise MonitorError('invalid_inputs')
    print('::notice title=Google WIF monitor preview::kind=' + kind
          + '; read_confirmed=true; google_writes=0; indexing_requests=0; '
            'issue_writes=0; telegram_writes=0' + detail)


def privacy_schedule(token, repo, run_id, github_token, *, read=read_ga4_privacy,
                     forms=form_monitor.monitor, search=search_monitor.monitor):
    """Keep existing issue semantics and never close an alert on an unknown read."""
    try:
        data = read(token)
        if not isinstance(data, dict) or any(type(data.get(k)) is not bool
                                             for k in ('forms', 'search', 'outbound')):
            raise MonitorError('invalid_response')
    except Exception:
        data = None

    def cached(_creds):
        if data is None:
            raise MonitorError('source_unavailable')
        return data

    results = []
    for monitor in (forms, search):
        try:
            status, alert = monitor(None, repo, run_id, github_token, read=cached)
            if status not in ('success', 'failure') or alert not in ('created', 'closed', 'already_open', 'clear'):
                raise MonitorError('invalid_alert_result')
            results.append((status, alert))
        except Exception:
            results.append(('failure', 'unconfirmed'))
    print('::notice title=GA4 WIF privacy monitor::forms=' + results[0][0]
          + '; forms_alert=' + results[0][1] + '; search_outbound=' + results[1][0]
          + '; search_alert=' + results[1][1] + '; google_writes=0')
    return 0 if all(status == 'success' and alert != 'unconfirmed' for status, alert in results) else 1


def report_schedule(token, *, read=read_ga4_report, preflight=telegram_report.preflight_sensitive,
                    send=telegram_report.send_sensitive_text):
    bot, chat = preflight()  # Check the approved recipient before collecting report data.
    status, result = weekly_monitor.monitor(None, None, read=lambda _admin, _report: read(token))
    send(ga4_reports.private_summary(result) if result is not None else weekly_monitor.FAILURE, bot, chat)
    if status != 'success':
        print('::error title=GA4 WIF weekly report::source_unavailable; private_notice_confirmed; ga4_writes=0', file=sys.stderr)
        return 1
    print('::notice title=GA4 WIF weekly report::private_delivery_confirmed; ga4_writes=0')
    return 0


def gsc_monitor_schedule(token, *, read=read_gsc_sitemap, preflight=telegram_report.preflight_sensitive,
                         send=telegram_report.send_sensitive_text):
    bot, chat = preflight()
    connection, health = daily_monitor.monitor((), read=lambda: read(token))
    descriptions = {
        'healthy': 'по доступным данным обработана без ошибок',
        'missing': 'целевая карта не найдена в списке доменного ресурса',
        'error': 'API сообщает об ошибках обработки',
        'pending': 'обработка ожидается',
        'unknown': 'состояние неизвестно',
    }
    text = ('Google Search Console: чтение ' + ('выполнено' if connection == 'success' else 'не удалось')
            + '; sitemap: ' + descriptions[health] + '. Сведения могут запаздывать; '
              'эта проверка не подтверждает индексацию и не изменяет Google.')
    send(text, bot, chat)
    if connection != 'success':
        print('::error title=GSC WIF monitor::source_unavailable; private_notice_confirmed; google_writes=0', file=sys.stderr)
        return 1
    print('::notice title=GSC WIF monitor::private_delivery_confirmed; google_writes=0')
    return 0


def engine_schedule(token, yandex_token, *, google_read=read_engine_google,
                    yandex_read=engine_snapshot.yandex_snapshot,
                    preflight=telegram_report.preflight_sensitive,
                    send=telegram_report.send_sensitive_text):
    """Send the existing two-engine snapshot, retaining useful partial results."""
    bot, chat = preflight()  # No provider data is read before recipient verification.
    unavailable = {'status': 'error', 'error': 'источник недоступен'}
    try:
        yandex = yandex_read(yandex_token) if yandex_token else {'status': 'not_configured'}
        if not isinstance(yandex, dict) or yandex.get('status') not in ('ok', 'error', 'not_configured'):
            yandex = unavailable.copy()
    except Exception:
        yandex = unavailable.copy()
    try:
        google = google_read(token)
    except Exception:
        google = unavailable.copy()
    if not isinstance(google, dict) or google.get('status') not in ('ok', 'error', 'not_configured'):
        google = unavailable.copy()
    text = engine_snapshot.summary(engine_snapshot.build(yandex, google))
    send(text, bot, chat)  # A failed/uncertain delivery is never retried automatically.
    if yandex.get('status') != 'ok' or google.get('status') != 'ok':
        print('::error title=Engine WIF snapshot::partial_private_report; source_unavailable; no_search_writes',
              file=sys.stderr)
        return 1
    print('::notice title=Engine WIF snapshot::private_delivery_confirmed; no_search_writes')
    return 0


def main(argv=None, env=None):
    args = list(sys.argv[1:] if argv is None else argv)
    environ = os.environ if env is None else env
    token = environ.pop('MONITOR_WIF_ACCESS_TOKEN', '')
    github_token = environ.pop('MONITOR_GITHUB_TOKEN', '')
    yandex_token = environ.pop('SCM_WM_YANDEX_ACCESS_TOKEN', '')
    try:
        if args not in ([], ['--check-config']):
            raise MonitorError('invalid_inputs')
        mode, kind = check_context(environ)
        if args == ['--check-config']:
            print('::notice title=Google WIF monitor configuration::context_ok; google_requests=0')
            return 0
        if mode == 'preview':
            preview(kind, token)
            return 0
        if kind == 'ga4_privacy':
            return privacy_schedule(token, environ.get('GITHUB_REPOSITORY', ''),
                                    environ.get('GITHUB_RUN_ID', ''), github_token)
        if kind == 'ga4_report':
            return report_schedule(token)
        if kind == 'gsc_monitor':
            return gsc_monitor_schedule(token)
        if kind == 'engine_snapshot':
            return engine_schedule(token, yandex_token)
        # No scheduled full-inspection delivery path: owner selected no_send.
        raise MonitorError('invalid_inputs')
    except Exception as exc:
        # Print only an allowlisted category, never raw provider responses,
        # credentials, report rows, or arbitrary exception text.
        category = 'read_or_delivery_unconfirmed'
        if isinstance(exc, MonitorError) and str(exc) in SAFE_INSPECTION_ERRORS:
            category = str(exc)
        print('::error title=Google WIF monitor::' + category + '; '
              'google_writes=0; indexing_requests=0', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
