#!/usr/bin/env python3
"""Read Google's indexed-version status for fixed sitemap URLs, without writes.

URL inspection is not a live test and does not request indexing. No arbitrary URLs,
provider strings, credentials, or private search metrics are printed.
"""
import json
import os
import sys
import urllib.request
from collections import Counter
import telegram_report
from generate_sitemap import BASE, PAGES
from webmaster_actions import DOMAIN_PROPERTY, SITE
from webmaster_after_deploy import refresh_google
from webmaster_google_diagnostic import inspect
from webmaster_readonly import NoRedirect

ENDPOINT = 'https://searchconsole.googleapis.com/v1/urlInspection/index:inspect'
URLS = tuple(BASE + p for p in PAGES)
COVERAGE = {
    'Submitted and indexed': 'submitted_indexed',
    'Indexed, not submitted in sitemap': 'indexed_not_submitted',
    'Crawled - currently not indexed': 'crawled_not_indexed',
    'Discovered - currently not indexed': 'discovered_not_indexed',
    'URL is unknown to Google': 'unknown_to_google',
    'Page with redirect': 'redirect',
    'Alternate page with proper canonical tag': 'alternate_canonical',
    'Duplicate without user-selected canonical': 'duplicate_no_canonical',
    'Duplicate, Google chose different canonical than user': 'duplicate_google_canonical',
    'Excluded by noindex tag': 'noindex',
    'Blocked by robots.txt': 'robots_blocked',
    'Not found (404)': 'not_found',
    'Soft 404': 'soft_404',
    'Server error (5xx)': 'server_error',
}
ENUMS = {
    'verdict': {'PASS', 'FAIL', 'NEUTRAL', 'PARTIAL', 'VERDICT_UNSPECIFIED'},
    'robotsTxtState': {'ALLOWED', 'DISALLOWED', 'ROBOTS_TXT_STATE_UNSPECIFIED'},
    'indexingState': {'INDEXING_ALLOWED', 'BLOCKED_BY_META_TAG', 'BLOCKED_BY_HTTP_HEADER', 'BLOCKED_BY_ROBOTS_TXT', 'INDEXING_STATE_UNSPECIFIED'},
    'pageFetchState': {'SUCCESSFUL', 'SOFT_404', 'BLOCKED_ROBOTS_TXT', 'NOT_FOUND', 'ACCESS_DENIED', 'SERVER_ERROR', 'REDIRECT_ERROR', 'ACCESS_FORBIDDEN', 'BLOCKED_4XX', 'INTERNAL_CRAWL_ERROR', 'INVALID_URL', 'PAGE_FETCH_STATE_UNSPECIFIED'},
}


def request(token, url, prop):
    if url not in URLS or prop not in (SITE, DOMAIN_PROPERTY) or not token or '\n' in token or '\r' in token:
        raise ValueError('invalid request')
    body = json.dumps({'inspectionUrl': url, 'siteUrl': prop, 'languageCode': 'en-US'}).encode()
    req = urllib.request.Request(ENDPOINT, data=body, method='POST', headers={
        'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json', 'Accept': 'application/json'})
    with urllib.request.build_opener(NoRedirect).open(req, timeout=20) as response:
        raw = response.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError('oversized response')
    return json.loads(raw)


def classify(url, payload):
    data = payload['inspectionResult']['indexStatusResult']
    if not isinstance(data, dict):
        raise ValueError('invalid response')
    out = {'url': url, 'coverage': COVERAGE.get(data.get('coverageState'), 'other_or_unknown')}
    for key, allowed in ENUMS.items():
        value = data.get(key)
        out[key] = value if value in allowed else 'UNKNOWN'
    canonical = data.get('googleCanonical')
    out['google_canonical'] = 'same' if canonical == url else ('missing' if not canonical else 'different')
    out['last_crawl'] = 'reported' if isinstance(data.get('lastCrawlTime'), str) and data['lastCrawlTime'] else 'not_reported'
    return out


def run(creds, *, identify=inspect, refresh=refresh_google, call=request):
    info = identify(*creds)
    if info.get('status') != 'connected' or info.get('property_type') not in ('domain', 'url_prefix'):
        raise ValueError('property unavailable')
    prop = DOMAIN_PROPERTY if info['property_type'] == 'domain' else SITE
    token = refresh(*creds)
    results = []
    for url in URLS:
        try:
            results.append(classify(url, call(token, url, prop)))
        except Exception:
            # Stop on quota, malformed response or network failure. Do not claim remainder checked.
            break
    return results


def main():
    # The owner chose no_send for automatic full reports. A legacy scheduled
    # event (including an already queued one using this revision) must never
    # collect or send. A later manual report requires an explicit confirmation.
    if (os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or os.environ.get('SCM_FULL_GSC_REPORT_CONFIRMATION') != 'SEND_FULL_REPORT'
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_RUN_ATTEMPT') != '1' or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388'
            or os.environ.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED') != 'true'):
        print('Full inspection blocked.', file=sys.stderr)
        return 1
    try:
        token, chat = telegram_report.preflight_sensitive()
        creds = [os.environ.pop(k, '') for k in ('SCM_WM_GOOGLE_CLIENT_ID', 'SCM_WM_GOOGLE_CLIENT_SECRET', 'SCM_WM_GOOGLE_REFRESH_TOKEN')]
        results = run(creds)
        counts = Counter(r['coverage'] for r in results)
        summary = ', '.join(f'{k}: {v}' for k, v in sorted(counts.items())) or 'нет данных'
        rows = ['; '.join(f'{key}={value}' for key, value in row.items()) for row in results]
        text = (f'Google: проверка индексированной версии, не live-тест; проверено {len(results)} из {len(URLS)}.\n'
                f'Состояния: {summary}. Непроверенные адреса неизвестны. Индексация не запрашивалась.\n'
                + '\n'.join(rows))
        telegram_report.send_sensitive_text(text, token, chat)
        if len(results) != len(URLS):
            print('::error title=Google full inspection::partial_private_report; indexing_requests=0', file=sys.stderr)
            return 1
        print('::notice title=Google full inspection::private_delivery_confirmed; indexing_requests=0')
        return 0
    except Exception:
        print('::error title=Google full inspection::report_or_delivery_unconfirmed; indexing_requests=0', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
