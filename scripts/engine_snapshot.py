#!/usr/bin/env python3
"""Read both search engines and send a summary only to an approved private chat.

The snapshot is assembled in memory. No GitHub comment, public Actions summary
or artifact is produced. Reads never submit URLs or change search settings.
"""
import math
import os
import sys
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import telegram_report

from webmaster_actions import ActionError, SITE, YANDEX_API, api
from webmaster_readonly import GOOGLE_API, DOMAIN_PROPERTY, SITE as GOOGLE_SITE, request_json
from webmaster_after_deploy import refresh_google

YANDEX_DIAGNOSTICS = (
    'DISALLOWED_IN_ROBOTS', 'DNS_ERROR', 'MAIN_PAGE_ERROR', 'THREATS',
    'SLOW_AVG_RESPONSE_TIME', 'SSL_CERTIFICATE_ERROR', 'ERROR_IN_ROBOTS_TXT',
    'ERRORS_IN_SITEMAPS', 'NO_SITEMAPS', 'NO_SITEMAP_MODIFICATIONS',
    'MAIN_MIRROR_IS_NOT_HTTPS', 'MAIN_PAGE_REDIRECTS', 'SOFT_404',
    'TOO_MANY_PAGE_DUPLICATES', 'DOCUMENTS_MISSING_DESCRIPTION',
    'DOCUMENTS_MISSING_TITLE',
)


def yandex_base(token, request=api):
    """Return (user_id, host_id) for the verified exact host, or raise."""
    uid = request(YANDEX_API + '/user', token, 'OAuth').get('user_id')
    if type(uid) is not int or uid < 1:
        raise ActionError('invalid user')
    root = YANDEX_API + '/user/' + str(uid) + '/hosts'
    hosts = request(root, token, 'OAuth').get('hosts')
    if not isinstance(hosts, list):
        raise ActionError('invalid hosts')
    hosts = [h for h in hosts if isinstance(h, dict)
             and h.get('ascii_host_url') == SITE and h.get('verified') is True
             and isinstance(h.get('host_id'), str) and h['host_id']]
    if len(hosts) != 1:
        raise ActionError('verified exact host unavailable')
    return uid, hosts[0]['host_id']


def yandex_snapshot(token, request=api):
    """Everything the Yandex Webmaster API will tell us, read-only."""
    out = {}
    try:
        uid, host = yandex_base(token, request)
        base = YANDEX_API + '/user/' + str(uid) + '/hosts/' + urllib.parse.quote(host, safe='')
        out['host_id'] = host
        quota = request(base + '/recrawl/quota', token, 'OAuth')
        quota_value = quota.get('quota_remainder')
        out['recrawl_quota_remaining'] = quota_value if type(quota_value) is int and quota_value >= 0 else None
        # /sitemaps is the crawler's view and carries last_access_date and
        # errors_count. /user-added-sitemaps is only what was submitted, and it
        # can be empty while the crawler knows the map perfectly well. Reading
        # the wrong one made the summary say 'sitemap: нет' while it existed.
        maps = request(base + '/sitemaps?limit=100', token, 'OAuth')
        listed = maps.get('sitemaps', [])
        if (not isinstance(listed, list) or len(listed) > 100
                or any(not isinstance(m, dict) or not isinstance(m.get('sitemap_url'), str) for m in listed)):
            raise ActionError('invalid sitemaps')
        out['sitemaps'] = [m['sitemap_url'] for m in listed]
        out['sitemaps_detail'] = [
            {'url': m.get('sitemap_url'), 'last_access': m.get('last_access_date'),
             'urls': m.get('urls_count'), 'errors': m.get('errors_count'),
             'sources': m.get('sources')}
            for m in listed]
        problems = request(base + '/diagnostics', token, 'OAuth').get('problems')
        if isinstance(problems, dict):
            states = {}
            for code in YANDEX_DIAGNOSTICS:
                entry = problems.get(code)
                if entry is None:
                    states[code] = 'NOT_REPORTED'
                elif isinstance(entry, dict) and entry.get('state') in ('PRESENT', 'ABSENT', 'UNDEFINED'):
                    states[code] = entry['state']
                else:
                    states[code] = 'UNKNOWN_STATE'
            out['diagnostics'] = states
            # Only states that claim something is wrong; ABSENT is good news.
            out['diagnostics_present'] = sorted(k for k, v in states.items() if v == 'PRESENT')
        out['status'] = 'ok'
    except Exception as error:
        out['status'] = 'error'
        status = getattr(error, 'status', None)
        out['error'] = 'HTTP ' + str(status) if type(status) is int and 100 <= status <= 599 else 'источник недоступен'
        # HTTP 401 is not proof of expiry. Do not print an arbitrary exception
        # or provider body, which can contain credentials or account details.
        if status == 401:
            out['action'] = ('доступ отклонён; проверьте токен и авторизацию. При необходимости '
                             'запустите scripts/webmaster_yandex_connect.py на своей машине')
    return out


def _errors(entry):
    """Return True/False for a reported nonnegative counter, else unknown."""
    value = entry.get('errors')
    try:
        if isinstance(value, bool) or value is None:
            return None
        count = int(str(value).strip())
        return count > 0 if count >= 0 else None
    except (TypeError, ValueError):
        return None


def google_snapshot(credentials, request=request_json, refresh=refresh_google, today=None):
    """Search Console summary the API will give us, read-only."""
    out = {}
    try:
        token = refresh(*credentials)
        url = GOOGLE_API + '/sites/' + urllib.parse.quote(DOMAIN_PROPERTY, safe='')
        out['property'] = request(url, token, 'Bearer').get('siteUrl', DOMAIN_PROPERTY)
        today = today or datetime.now(ZoneInfo('America/Los_Angeles')).date()
        end = date(today.year, today.month, 1) - timedelta(days=1)
        start = end.replace(day=1)
        out['period_start'], out['period_end'] = start.isoformat(), end.isoformat()
        query = {'startDate': start.isoformat(), 'endDate': end.isoformat(), 'type': 'web',
                 'dataState': 'final', 'rowLimit': 1}
        totals = request(url + '/searchAnalytics/query', token, 'Bearer', query)
        rows = totals.get('rows', []) if isinstance(totals, dict) else None
        if not isinstance(rows, list) or len(rows) > 1:
            raise ActionError('invalid search rows')
        first = rows[0] if rows else None
        if first is not None:
            if not isinstance(first, dict):
                raise ActionError('invalid search row')
            for key in ('clicks', 'impressions'):
                value = first.get(key)
                if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                    raise ActionError('invalid search metric')
        # No returned row is unknown, not a verified zero.
        out['clicks_last_month'] = first.get('clicks') if first is not None else None
        out['impressions_last_month'] = first.get('impressions') if first is not None else None
        sitemaps = request(url + '/sitemaps', token, 'Bearer')
        listed = sitemaps.get('sitemap', []) if isinstance(sitemaps, dict) else None
        if (not isinstance(listed, list) or any(not isinstance(s, dict)
                or not isinstance(s.get('path'), str) for s in listed)):
            raise ActionError('invalid sitemap list')
        # Missing or unreadable counters are unknown, never healthy by default.
        out['sitemaps'] = [s['path'] for s in listed if _errors(s) is False]
        out['sitemaps_with_errors'] = [s['path'] for s in listed if _errors(s) is True]
        out['sitemaps_unknown'] = [s['path'] for s in listed if _errors(s) is None]
        out['sitemaps_detail'] = [
            {'path': s.get('path'), 'errors': s.get('errors'),
             'warnings': s.get('warnings'), 'lastDownloaded': s.get('lastDownloaded')}
            for s in listed]
        out['status'] = 'ok'
    except Exception:  # a broken Google call must not hide Yandex data
        out['status'] = 'error'
        # Exception messages can contain account data or credentials.
        out['error'] = 'источник недоступен'
    return out


def build(yandex, google, now=None):
    """Assemble the report in memory; never create an artifact or local file."""
    now = now or datetime.now(timezone.utc)
    return {
        'generated_at': now.isoformat(),
        'site': SITE,
        'note': 'Read-only snapshot; no indexing requests or settings changes.',
        'yandex': yandex,
        'google': google,
    }


def _display_count(value):
    if type(value) is int and 0 <= value <= 10**15:
        return str(value)
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 15:
        return str(int(value))
    return 'неизвестно'


def _display_date(value):
    if isinstance(value, str) and len(value) <= 40:
        try:
            return datetime.fromisoformat(value.replace('Z', '+00:00')).date().isoformat()
        except ValueError:
            pass
    return 'нет данных'


def summary(document):
    """Plain private text; do not echo arbitrary provider fields or exceptions."""
    lines = ['Состояние в поисковиках', '',
             f"Сформировано: {document['generated_at']}", '']
    yandex = document['yandex']
    lines.append(f"Яндекс: {yandex.get('status')}")
    if yandex.get('status') == 'ok':
        maps = yandex.get('sitemaps') or []
        canonical = SITE + 'sitemap.xml'
        lines.append('- основная sitemap в ответе: ' + ('найдена' if canonical in maps else 'не найдена в полученном списке'))
        lines.append(f'- других карт в ответе: {sum(1 for value in maps if value != canonical)}')
        for entry in yandex.get('sitemaps_detail') or []:
            if not isinstance(entry, dict) or entry.get('url') != canonical:
                continue
            lines.append(
                f"  - последнее обращение: {_display_date(entry.get('last_access'))}; "
                f"адресов: {_display_count(entry.get('urls'))}; ошибок: {_display_count(entry.get('errors'))}")
        lines.append('- квота переобхода: ' + _display_count(yandex.get('recrawl_quota_remaining')))
        present = [code for code in yandex.get('diagnostics_present') or [] if code in YANDEX_DIAGNOSTICS]
        lines.append('- подтверждённые проблемы API: ' + (', '.join(present) if present else 'не сообщены'))
        states = yandex.get('diagnostics')
        if not states or any(state not in ('PRESENT', 'ABSENT') for state in states.values()):
            lines.append('- некоторые статусы диагностики неизвестны; отсутствие сообщений не доказывает отсутствие проблем')
    else:
        lines.append('- ошибка или нет данных: ' + str(yandex.get('error', 'источник не настроен')))
        if yandex.get('action'):
            lines.append('- что нужно сделать: ' + str(yandex['action']))
    google = document['google']
    lines.append('')
    lines.append(f"Google: {google.get('status')}")
    if google.get('status') == 'ok':
        lines.append(f"- запрошенный период: {google.get('period_start', 'не указан')} — {google.get('period_end', 'не указан')}; окончательные данные могут запаздывать")
        clicks, impressions = google.get('clicks_last_month'), google.get('impressions_last_month')
        if clicks is None or impressions is None:
            lines.append('- строка показателей не возвращена; это не доказанный ноль')
        else:
            lines.append(f'- клики за период: {clicks}')
            lines.append(f'- показы за период: {impressions}')
        bad = google.get('sitemaps_with_errors') or []
        unknown = google.get('sitemaps_unknown') or []
        canonical = SITE + 'sitemap.xml'
        lines.append(f'- sitemap с сообщёнными ошибками: {len(bad)}; основная карта среди них: '
                     + ('да' if canonical in bad else 'нет'))
        if unknown:
            lines.append(f'- состояние ошибок неизвестно для {len(unknown)} карт')
    else:
        lines.append('- ошибка или нет данных: ' + str(google.get('error', 'источник не настроен')))
    return '\n'.join(lines)


def main():
    if (os.environ.get('GITHUB_EVENT_NAME') not in ('workflow_dispatch', 'schedule')
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388'
            or (os.environ.get('GITHUB_EVENT_NAME') == 'schedule'
                and os.environ.get('SCM_WIF_SCHEDULES_ENABLED', '') != '')
            or os.environ.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED') != 'true'):
        print('Engine snapshot blocked.', file=sys.stderr)
        return 1
    try:
        # Do not collect sensitive search data until the destination is approved.
        token, chat = telegram_report.preflight_sensitive()
        yandex_token = os.environ.pop('SCM_WM_YANDEX_ACCESS_TOKEN', '')
        google_creds = tuple(os.environ.pop(name, '') for name in (
            'SCM_WM_GOOGLE_CLIENT_ID', 'SCM_WM_GOOGLE_CLIENT_SECRET', 'SCM_WM_GOOGLE_REFRESH_TOKEN'))
        yandex = yandex_snapshot(yandex_token) if yandex_token else {'status': 'not_configured'}
        google = google_snapshot(google_creds) if all(google_creds) else {'status': 'not_configured'}
        document = build(yandex, google)
        telegram_report.send_sensitive_text(summary(document), token, chat)
        if yandex.get('status') != 'ok' or google.get('status') != 'ok':
            print('::error title=Engine snapshot::partial_private_report; source_unavailable', file=sys.stderr)
            return 1
        print('::notice title=Engine snapshot::private_delivery_confirmed; no_search_writes')
        return 0
    except Exception:
        # A failure after a send can mean delivery is uncertain; do not echo data.
        print('::error title=Engine snapshot::report_or_delivery_unconfirmed', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
