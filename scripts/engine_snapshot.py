#!/usr/bin/env python3
"""Write one readable snapshot of what both search engines say about the site.

The sandbox this repository is worked in cannot reach Yandex, Google or the
site itself. GitHub Actions can. This script runs there, and its only job is
to turn API answers into one JSON file that a human (or an agent reading the
artefact) can read without parsing CI notices.

Read-only: it never submits, never requests indexing, never changes settings.
"""
import json
import os
import sys
import urllib.parse
from datetime import datetime, timezone

from webmaster_actions import ActionError, ApiError, NetworkError, SITE, YANDEX_API, api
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
        out['recrawl_quota_remaining'] = quota.get('quota_remainder')
        # /sitemaps is the crawler's view and carries last_access_date and
        # errors_count. /user-added-sitemaps is only what was submitted, and it
        # can be empty while the crawler knows the map perfectly well. Reading
        # the wrong one made the summary say 'sitemap: нет' while it existed.
        maps = request(base + '/sitemaps?limit=100', token, 'OAuth')
        listed = [m for m in maps.get('sitemaps', []) if isinstance(m, dict)]
        out['sitemaps'] = [m.get('sitemap_url') for m in listed]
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
    except (ActionError, ApiError, NetworkError) as error:
        out['status'] = 'error'
        out['error'] = str(error)
        # Nothing in this repository records when the token expires, and a
        # Yandex grant dies together with its refresh token: no renewal is
        # possible, the owner must authorise again by hand. Naming 401 here
        # turns a silent daily failure into an instruction.
        if getattr(error, 'status', None) == 401:
            out['action'] = ('токен Яндекса истёк; нужен новый: запустить '
                             'scripts/webmaster_yandex_connect.py на своей машине')
    return out


def _errors(entry):
    """True when Search Console reports any error for this sitemap.

    Counters arrive as strings; an unreadable value counts as an error so a
    broken sitemap is never silently filed as healthy.
    """
    value = entry.get('errors')
    if value is None:
        return False
    try:
        return int(str(value).strip()) > 0
    except (TypeError, ValueError):
        return True


def google_snapshot(credentials, request=request_json, refresh=refresh_google):
    """Search Console summary the API will give us, read-only."""
    out = {}
    try:
        token = refresh(*credentials)
        url = GOOGLE_API + '/sites/' + urllib.parse.quote(DOMAIN_PROPERTY, safe='')
        out['property'] = request(url, token, 'Bearer').get('siteUrl', DOMAIN_PROPERTY)
        query = {'startDate': '2026-11-01', 'endDate': '2026-11-30', 'type': 'web',
                 'dataState': 'final', 'rowLimit': 1}
        totals = request(url + '/searchAnalytics/query', token, 'Bearer', query)
        rows = totals.get('rows') or [{}]
        first = rows[0] if isinstance(rows, list) and rows else {}
        out['clicks_last_month'] = first.get('clicks')
        out['impressions_last_month'] = first.get('impressions')
        sitemaps = request(url + '/sitemaps', token, 'Bearer')
        listed = [s for s in sitemaps.get('sitemap', []) if isinstance(s, dict)]
        # The API returns these counters as strings, which is how a naive
        # '>' comparison blew up the first run. Count what is there.
        out['sitemaps'] = [s.get('path') for s in listed if not _errors(s)]
        out['sitemaps_with_errors'] = [s.get('path') for s in listed if _errors(s)]
        out['sitemaps_detail'] = [
            {'path': s.get('path'), 'errors': s.get('errors'),
             'warnings': s.get('warnings'), 'lastDownloaded': s.get('lastDownloaded')}
            for s in listed]
        out['status'] = 'ok'
    except Exception as error:  # a broken Google call must not hide Yandex data
        out['status'] = 'error'
        out['error'] = f'{type(error).__name__}: {error}'
    return out


def build(path, yandex, google, now=None):
    now = now or datetime.now(timezone.utc)
    document = {
        'generated_at': now.isoformat(),
        'site': SITE,
        'note': ('Read-only snapshot assembled inside GitHub Actions. The working '
                 'environment cannot reach these APIs, so this file is how their '
                 'answers reach a human. Nothing here changes any setting.'),
        'yandex': yandex,
        'google': google,
    }
    with open(path, 'w', encoding='utf-8') as handle:
        json.dump(document, handle, ensure_ascii=False, indent=2, sort_keys=True)
    return document


def summary(document):
    """Plain markdown for the run page; the same facts, no JSON."""
    lines = ['## Состояние в поисковиках', '',
             f"Сформировано: {document['generated_at']}", '']
    yandex = document['yandex']
    lines.append(f"**Яндекс:** {yandex.get('status')}")
    if yandex.get('status') == 'ok':
        lines.append('- sitemap: ' + (', '.join(yandex.get('sitemaps') or []) or 'нет'))
        for entry in yandex.get('sitemaps_detail') or []:
            lines.append(
                f"  - робот был: {entry.get('last_access') or 'никогда'}; "
                f"адресов: {entry.get('urls')}; ошибок: {entry.get('errors')}")
        lines.append(f"- квота переобхода: {yandex.get('recrawl_quota_remaining')}")
        present = yandex.get('diagnostics_present') or []
        lines.append('- проблемы по данным API: ' + (', '.join(present) or 'нет'))
    else:
        lines.append('- ошибка: ' + str(yandex.get('error', 'нет данных')))
        if yandex.get('action'):
            lines.append('- **что нужно сделать:** ' + str(yandex['action']))
    google = document['google']
    lines.append('')
    lines.append(f"**Google:** {google.get('status')}")
    if google.get('status') == 'ok':
        lines.append(f"- клики за период: {google.get('clicks_last_month')}")
        lines.append(f"- показы за период: {google.get('impressions_last_month')}")
        bad = google.get('sitemaps_with_errors') or []
        lines.append('- sitemap с ошибками: ' + (', '.join(bad) or 'нет'))
    else:
        lines.append('- ошибка: ' + str(google.get('error', 'нет данных')))
    return '\n'.join(lines)


MARKER = '<!-- engine-snapshot:v1 -->'


def publish(document, repo, token, *, call=None):
    """Post the snapshot as an issue comment so it can be read from anywhere.

    Artefacts live on blob storage this environment cannot reach, and CI logs
    come back empty. The GitHub API is the one channel that works, so the
    snapshot goes there. No secrets: only states, counts and quota.
    """
    if call is None:
        from live_seo_issue import request as call
    if not repo or not token:
        return None
    import json as json_module
    import re
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
        return None
    body = (MARKER + '\n\n' + summary(document) + '\n\n<details><summary>JSON</summary>\n\n'
            '```json\n' + json_module.dumps(document, ensure_ascii=False, indent=2)
            + '\n```\n</details>')
    if len(body) > 60000:
        body = body[:60000]
    result = call(f'https://api.github.com/repos/{repo}/issues/244/comments', token,
                  method='POST', body={'body': body})
    return result.get('id') if isinstance(result, dict) else None


def main():
    path = os.environ.get('SNAPSHOT_PATH', 'engine-snapshot.json')
    yandex_token = os.environ.pop('SCM_WM_YANDEX_ACCESS_TOKEN', '')
    google_creds = (
        os.environ.get('SCM_WM_GOOGLE_CLIENT_ID', ''),
        os.environ.get('SCM_WM_GOOGLE_CLIENT_SECRET', ''),
        os.environ.get('SCM_WM_GOOGLE_REFRESH_TOKEN', ''),
    )
    yandex = yandex_snapshot(yandex_token) if yandex_token else {'status': 'not_configured'}
    google = google_snapshot(google_creds) if all(google_creds) else {'status': 'not_configured'}
    document = build(path, yandex, google)
    print('::notice title=Engine snapshot::yandex=' + str(yandex.get('status'))
          + '; google=' + str(google.get('status')) + '; file=' + path)
    summary_path = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary_path:
        with open(summary_path, 'a', encoding='utf-8') as handle:
            handle.write(summary(document) + '\n')
    token = os.environ.pop('GITHUB_TOKEN', '')
    repo = os.environ.get('GITHUB_REPOSITORY', '')
    try:
        comment = publish(document, repo, token)
        if comment:
            print('::notice title=Engine snapshot::commented=' + str(comment))
    except Exception as error:
        print('::warning title=Engine snapshot::comment_failed=' + type(error).__name__)
    # Never fail the run on a read: a missing answer is data too.
    return 0


if __name__ == '__main__':
    sys.exit(main())
