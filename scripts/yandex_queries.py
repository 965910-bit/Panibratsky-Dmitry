#!/usr/bin/env python3
"""Collect the queries Yandex showed the site for, and save them.

The measurement was done once as a throwaway probe and then deleted, which
meant repeating it required writing the probe again. This is the same call,
kept: search-queries/popular over a 90-day window, written as a CSV that
scripts/demand_coverage.py reads.

Read-only. Never submits anything to Yandex.
"""
import csv
import math
import os
import sys
from datetime import date, timedelta
from pathlib import Path

from webmaster_readonly import YANDEX_API, request_json

SITE = 'https://scm-news.ru/'
# A weekly run asks for the week that just finished. The first run after a
# quiet month still gets a 90-day view by passing --days 90.
WINDOW_DAYS = int(os.environ.get('QUERIES_WINDOW_DAYS', '7'))
OUT = 'audit/продвижение/яндекс-запросы.csv'

# Annotations are readable through the API even when the run log and the
# artifact are not, so the phrases themselves travel that way. GitHub keeps
# at most ten annotations per step, hence a hard cap on chunks.
ANNOTATION_LIMIT = 900
MAX_CHUNKS = 8


def emit(rows, label):
    """Print the phrase list as notice annotations, chunked.

    Returns the number of chunks printed. The full file stays an artifact;
    this is the copy that survives when the artifact cannot be downloaded.
    """
    pieces, current = [], ''
    for phrase, count in rows:
        item = '%s: %d; ' % (phrase, count)
        if len(current) + len(item) > ANNOTATION_LIMIT:
            pieces.append(current)
            current = ''
        current += item
    if current:
        pieces.append(current)
    for i, piece in enumerate(pieces[:MAX_CHUNKS], 1):
        print('::notice title=%s (%d/%d)::%s' % (label, i, min(len(pieces), MAX_CHUNKS), piece))
    if len(pieces) > MAX_CHUNKS:
        print('::warning title=%s::список не поместился в аннотации, полный файл — в артефакте' % label)
    return min(len(pieces), MAX_CHUNKS)



class QueriesError(Exception):
    pass


def window(today):
    return today - timedelta(days=WINDOW_DAYS), today


def fetch(token, *, request=request_json, today=None):
    if not isinstance(token, str) or not token or '\n' in token or '\r' in token:
        raise QueriesError('missing token')
    uid = request(YANDEX_API + '/user', token, 'OAuth').get('user_id')
    if type(uid) is not int or uid < 1:
        raise QueriesError('no user id')
    hosts = request(YANDEX_API + '/user/' + str(uid) + '/hosts', token, 'OAuth').get('hosts', [])
    host = None
    for item in hosts:
        if isinstance(item, dict) and item.get('ascii_host_url') == SITE:
            host = item.get('host_id')
            break
    if not isinstance(host, str) or not host:
        raise QueriesError('host not found')
    start, end = window(today or date.today())
    url = (YANDEX_API + '/user/' + str(uid) + '/hosts/' + host
           + '/search-queries/popular?order_by=TOTAL_SHOWS'
           + '&query_indicator=TOTAL_SHOWS&query_indicator=TOTAL_CLICKS'
           + '&date_from=' + start.isoformat() + '&date_to=' + end.isoformat())
    data = request(url, token, 'OAuth')
    queries = data.get('queries') if isinstance(data, dict) else None
    if not isinstance(queries, list):
        raise QueriesError('invalid response')
    rows = []
    for item in queries:
        if not isinstance(item, dict):
            raise QueriesError('invalid item')
        phrase = item.get('query_text')
        if not isinstance(phrase, str) or not phrase.strip():
            continue
        shows = item.get('indicators', {}).get('TOTAL_SHOWS')
        if type(shows) not in (int, float) or not math.isfinite(shows) or shows < 0:
            raise QueriesError('invalid metric')
        if shows == 0:
            continue
        rows.append((phrase.strip(), int(shows)))
    rows.sort(key=lambda r: -r[1])
    return rows, (start, end)


def write(rows, path=OUT):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('w', encoding='utf-8', newline='') as handle:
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
        rows, (start, end) = fetch(token)
    except QueriesError as error:
        print('Не удалось получить запросы: ' + str(error), file=sys.stderr)
        return 1
    if not rows:
        # Zero is a real answer here, not a failure: the site may simply not
        # be shown for anything. Say so instead of writing an empty file.
        print('::notice title=Yandex queries::за %s — %s показов нет' % (start, end))
        return 0
    target = write(rows)
    total = sum(count for _, count in rows)
    print('::notice title=Yandex queries::%d запросов, %d показов, %s — %s' % (
        len(rows), total, start, end))
    for phrase, count in rows[:15]:
        print('%6d  %s' % (count, phrase))
    emit(rows, 'Yandex queries list')
    print('файл: ' + str(target))
    return 0


if __name__ == '__main__':
    sys.exit(main())
