#!/usr/bin/env python3
"""Read coarse Search Console page-level signals without exposing queries or counts."""
import math
import os
import sys
from urllib.parse import quote
import telegram_report
from generate_sitemap import BASE, PAGES
from webmaster_after_deploy import refresh_google
from webmaster_google_diagnostic import inspect
from webmaster_google_performance import periods
from webmaster_readonly import DOMAIN_PROPERTY, SITE, GOOGLE_API, request_json
from datetime import datetime
from zoneinfo import ZoneInfo

URLS = tuple(BASE + p for p in PAGES)


def collect(creds, *, identity=inspect, refresh=refresh_google, fetch=request_json, today=None):
    token = refresh(*creds)
    info = identity(*creds, refresh=lambda *args: token)
    if info.get('status') != 'connected' or info.get('property_type') not in ('domain', 'url_prefix'):
        raise ValueError('property unavailable')
    prop = DOMAIN_PROPERTY if info['property_type'] == 'domain' else SITE
    start, end = periods(today or datetime.now(ZoneInfo('America/Los_Angeles')).date())[0]
    endpoint = GOOGLE_API + '/sites/' + quote(prop, safe='') + '/searchAnalytics/query'
    data = fetch(endpoint, token, 'Bearer', {'startDate': start.isoformat(), 'endDate': end.isoformat(),
                 'type': 'web', 'dataState': 'final', 'dimensions': ['page'], 'rowLimit': 250})
    rows = data.get('rows', []) if isinstance(data, dict) else None
    if not isinstance(rows, list) or len(rows) > 250:
        raise ValueError('invalid response')
    observed = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('keys'), list) or len(row['keys']) != 1:
            raise ValueError('invalid row')
        url = row['keys'][0]
        if url not in URLS:
            continue
        if url in observed:
            raise ValueError('duplicate row')
        imp, clicks, ctr = (row.get(k) for k in ('impressions', 'clicks', 'ctr'))
        if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in (imp, clicks, ctr)) or ctr > 1 or clicks > imp:
            raise ValueError('invalid metrics')
        # Heuristic is a triage hint, not a target CTR or evidence of a defect.
        observed[url] = 'review_snippet' if imp >= 20 and ctr < 0.03 else ('observed' if imp else 'no_reported_impressions')
    return observed


def main():
    if (os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch' or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388'
            or os.environ.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED') != 'true'):
        print('Report blocked.', file=sys.stderr); return 1
    try:
        token, chat = telegram_report.preflight_sensitive()
        creds = [os.environ.pop(k, '') for k in ('SCM_WM_GOOGLE_CLIENT_ID', 'SCM_WM_GOOGLE_CLIENT_SECRET', 'SCM_WM_GOOGLE_REFRESH_TOKEN')]
        rows = collect(creds)
        # A missing row is unknown, never evidence of zero impressions.
        lines = ['Google Поиск: предварительная оценка страниц за 28 дней; это не доказательство ошибки.',
                 f'Совпало строк с картой сайта: {len(rows)} из {len(URLS)}. Отсутствующие строки неизвестны.']
        lines.extend(f'{url}; {state}' for url, state in rows.items())
        telegram_report.send_sensitive_text('\n'.join(lines), token, chat)
        print('::notice title=Search page triage::private_delivery_confirmed; writes=0')
        return 0
    except Exception:
        print('::error title=Search page triage::report_or_delivery_unconfirmed; writes=0', file=sys.stderr); return 1


if __name__ == '__main__':
    sys.exit(main())
