#!/usr/bin/env python3
"""Collect Search Console query rows into private temporary files.

The API can omit anonymized or other queries and is limited to its first 1000
rows here. Only the query keys and impressions needed for the report are
requested. The JSON companion records the requested dates for the report.
"""
import csv
import math
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

import demand_exports
from demand_paths import open_private, query_path
from webmaster_after_deploy import refresh_google
from webmaster_google_diagnostic import inspect
from webmaster_readonly import DOMAIN_PROPERTY, SITE, GOOGLE_API, request_json

ROW_LIMIT = 1000
RESPONSE_FIELDS = 'rows(keys,impressions)'
OUT = str(query_path('google'))


class QueriesError(Exception):
    pass


def query_url(property_name):
    """Use a fixed property and request only fields needed by the report."""
    if property_name not in (DOMAIN_PROPERTY, SITE):
        raise QueriesError('invalid property')
    return (GOOGLE_API + '/sites/' + quote(property_name, safe='')
            + '/searchAnalytics/query?' + urlencode({'fields': RESPONSE_FIELDS}))


def window(today):
    value = os.environ.get('QUERIES_WINDOW_DAYS', '7')
    if not isinstance(value, str) or not value.isascii() or not value.isdigit() or not 1 <= int(value) <= 90:
        raise QueriesError('invalid window')
    end = today - timedelta(days=3)  # recent Search Console data can be delayed
    return end - timedelta(days=int(value) - 1), end


def fetch(creds, *, refresh=refresh_google, identify=inspect, request=request_json, today=None):
    if not all(isinstance(x, str) and x and '\n' not in x and '\r' not in x for x in creds):
        raise QueriesError('missing credentials')
    token = refresh(*creds)
    info = identify(*creds, refresh=lambda *args: token)
    if info.get('status') != 'connected':
        raise QueriesError('property unavailable')
    if info.get('property_type') not in ('domain', 'url_prefix'):
        raise QueriesError('invalid property')
    prop = DOMAIN_PROPERTY if info['property_type'] == 'domain' else SITE
    return fetch_with_token(token, prop, request=request, today=today)


def fetch_with_token(token, property_name, *, request=request_json, today=None, row_limit=ROW_LIMIT):
    """Read a bounded fixed property with a token whose identity the caller verified."""
    if (not isinstance(token, str) or not token or '\n' in token or '\r' in token
            or type(row_limit) is not int or not 1 <= row_limit <= ROW_LIMIT):
        raise QueriesError('invalid token or limit')
    url = query_url(property_name)
    start, end = window(today or datetime.now(ZoneInfo('America/Los_Angeles')).date())
    data = request(url, token, 'Bearer', {
        'startDate': start.isoformat(), 'endDate': end.isoformat(),
        'type': 'web', 'dataState': 'final',
        'dimensions': ['query'], 'rowLimit': row_limit,
    })
    # Fail closed if a provider ignores the field mask. Extra fields would
    # already have reached memory by then, but must not enter the report.
    if not isinstance(data, dict) or set(data) - {'rows'}:
        raise QueriesError('invalid response')
    # Search Console can omit rows when a successful query returns no rows.
    rows = data.get('rows', [])
    if not isinstance(rows, list) or len(rows) > row_limit:
        raise QueriesError('invalid response')
    out = []
    for row in rows:
        if not isinstance(row, dict) or set(row) - {'keys', 'impressions'}:
            raise QueriesError('invalid row')
        keys = row.get('keys')
        if not isinstance(keys, list) or len(keys) != 1 or not isinstance(keys[0], str):
            raise QueriesError('invalid row')
        phrase = keys[0].strip()
        if not phrase:
            continue
        value = row.get('impressions')
        if (type(value) not in (int, float) or not math.isfinite(value)
                or value < 0 or int(value) != value):
            raise QueriesError('invalid metric')
        if value:
            out.append((phrase, int(value)))
    return out, {
        'requested': {'from': start.isoformat(), 'to': end.isoformat()},
        # Search Console does not confirm complete coverage of every requested date.
        'actual': None,
        'row_limit_reached': len(rows) == row_limit,
    }


def write(rows, path):
    """Header plus phrase/count pairs, comma separated and quoted."""
    target = Path(path)
    with open_private(target, newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['Поисковый запрос', 'Показы'])
        for phrase, count in rows:
            writer.writerow([phrase, count])
    return target


def main():
    if os.environ.get('GITHUB_EVENT_NAME') not in ('workflow_dispatch', 'schedule'):
        print('Blocked: manual or scheduled runs only.', file=sys.stderr)
        return 1
    if os.environ.get('GITHUB_REF') != 'refs/heads/main':
        print('Blocked: main branch only.', file=sys.stderr)
        return 1
    creds = tuple(os.environ.get(name, '') for name in (
        'SCM_WM_GOOGLE_CLIENT_ID', 'SCM_WM_GOOGLE_CLIENT_SECRET',
        'SCM_WM_GOOGLE_REFRESH_TOKEN'))
    try:
        rows, metadata = fetch(creds)
        # Empty successful responses still produce valid header-only outputs.
        write(rows, OUT)
        demand_exports.write(OUT, 'google', rows, metadata)
    except Exception:
        # Do not reveal queries, account information, tokens, or provider errors.
        print('::error title=Google queries::источник или сохранение недоступны', file=sys.stderr)
        return 1
    print('::notice title=Google queries::данные подготовлены для личного отчёта')
    return 0


if __name__ == '__main__':
    sys.exit(main())
