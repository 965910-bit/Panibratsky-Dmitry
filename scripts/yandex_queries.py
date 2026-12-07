#!/usr/bin/env python3
"""Collect Yandex Webmaster's popular queries into private temporary files.

Read-only. Only impressions are requested as a query indicator. The JSON
companion records requested and returned periods; only the first page is
fetched, so its rows are not necessarily all queries.
"""
import csv
import math
import os
import sys
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

import demand_exports
from demand_paths import open_private, query_path
from webmaster_readonly import YANDEX_API, request_json

SITE = 'https://scm-news.ru/'
ROW_LIMIT = 500  # Yandex's documented per-page maximum.
OUT = str(query_path('yandex'))


class QueriesError(Exception):
    pass


def window(today):
    value = os.environ.get('QUERIES_WINDOW_DAYS', '7')
    if not isinstance(value, str) or not value.isascii() or not value.isdigit() or not 1 <= int(value) <= 90:
        raise QueriesError('invalid window')
    # Both endpoints are calendar dates; request seven completed days by default.
    end = today - timedelta(days=1)
    return end - timedelta(days=int(value) - 1), end


def _returned_period(data):
    first, last = data.get('date_from'), data.get('date_to')
    if first is None and last is None:
        return None
    try:
        # Only retain validated ISO dates, never arbitrary provider text.
        if not all(isinstance(x, str) and (len(x) == 10 or x[10:11] == 'T') for x in (first, last)):
            raise ValueError()
        first_date, last_date = (date.fromisoformat(x[:10]) for x in (first, last))
        return {'from': first_date.isoformat(), 'to': last_date.isoformat()}
    except (TypeError, ValueError):
        raise QueriesError('invalid returned period') from None


def fetch(token, *, request=request_json, today=None):
    if not isinstance(token, str) or not token or '\n' in token or '\r' in token:
        raise QueriesError('missing token')
    uid = request(YANDEX_API + '/user', token, 'OAuth').get('user_id')
    if type(uid) is not int or uid < 1:
        raise QueriesError('no user id')
    hosts = request(YANDEX_API + '/user/' + str(uid) + '/hosts', token, 'OAuth').get('hosts', [])
    if not isinstance(hosts, list):
        raise QueriesError('invalid hosts')
    matching = [item for item in hosts if isinstance(item, dict) and item.get('ascii_host_url') == SITE]
    if len(matching) != 1 or matching[0].get('verified') is not True:
        raise QueriesError('verified host not found or ambiguous')
    host = matching[0].get('host_id')
    if not isinstance(host, str) or not host or '\n' in host or '\r' in host:
        raise QueriesError('invalid host')
    start, end = window(today or date.today())
    url = (YANDEX_API + '/user/' + str(uid) + '/hosts/' + quote(host, safe='')
           + '/search-queries/popular?order_by=TOTAL_SHOWS'
           + '&query_indicator=TOTAL_SHOWS'
           + '&date_from=' + start.isoformat() + '&date_to=' + end.isoformat()
           + '&limit=' + str(ROW_LIMIT) + '&offset=0')
    data = request(url, token, 'OAuth')
    queries = data.get('queries') if isinstance(data, dict) else None
    if not isinstance(queries, list) or len(queries) > ROW_LIMIT:
        raise QueriesError('invalid response')
    total = data.get('count')
    if isinstance(total, str) and total.isascii() and total.isdigit():
        total = int(total)
    if total is not None and (type(total) is not int or total < len(queries)):
        raise QueriesError('invalid count')
    rows = []
    for item in queries:
        if not isinstance(item, dict):
            raise QueriesError('invalid item')
        # Extra indicators would already be in memory if the provider ignored
        # the request; do not include them in any report and fail closed.
        indicators = item.get('indicators')
        if isinstance(indicators, dict) and set(indicators) - {'TOTAL_SHOWS'}:
            raise QueriesError('unexpected indicator')
        phrase = item.get('query_text')
        if not isinstance(phrase, str):
            raise QueriesError('invalid phrase')
        if not phrase.strip():
            continue
        shows = indicators.get('TOTAL_SHOWS') if isinstance(indicators, dict) else None
        if (type(shows) not in (int, float) or not math.isfinite(shows)
                or shows < 0 or int(shows) != shows):
            raise QueriesError('invalid metric')
        if shows:
            rows.append((phrase.strip(), int(shows)))
    rows.sort(key=lambda row: -row[1])
    return rows, {
        'requested': {'from': start.isoformat(), 'to': end.isoformat()},
        'actual': _returned_period(data),
        'row_limit_reached': len(queries) == ROW_LIMIT or (total is not None and total > len(queries)),
    }


def write(rows, path=OUT):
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
    token = os.environ.get('SCM_WM_YANDEX_ACCESS_TOKEN', '')
    try:
        rows, metadata = fetch(token)
        # Empty successful responses still produce valid header-only outputs.
        write(rows, OUT)
        demand_exports.write(OUT, 'yandex', rows, metadata)
    except Exception:
        # Do not reveal queries, account information, tokens, or provider errors.
        print('::error title=Yandex queries::источник или сохранение недоступны', file=sys.stderr)
        return 1
    print('::notice title=Yandex queries::данные подготовлены для личного отчёта')
    return 0


if __name__ == '__main__':
    sys.exit(main())
