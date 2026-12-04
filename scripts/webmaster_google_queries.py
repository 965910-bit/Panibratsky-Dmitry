#!/usr/bin/env python3
"""Collect the queries Google actually showed the site for, and save them.

The site has no other source of real demand: Yandex Wordstat needs a login
and has no API, Bing is unwired, and GA4 reports traffic rather than
questions. Search Console is the only place where a person's words arrive
as data.

Writes a CSV that scripts/demand_coverage.py can read directly. Row limit is
capped well below the API maximum so one run cannot produce an unbounded
file.
"""
import csv
import json
import math
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

from webmaster_after_deploy import refresh_google
from webmaster_google_diagnostic import inspect
from webmaster_readonly import DOMAIN_PROPERTY, SITE, GOOGLE_API, request_json

# 90 days is the window where Search Console still returns final data for a
# low-traffic property, and 1000 rows is far more than this site can produce.
WINDOW_DAYS = int(os.environ.get('QUERIES_WINDOW_DAYS', '7'))
ROW_LIMIT = 1000
OUT = 'audit/продвижение/google-запросы.csv'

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
    end = today - timedelta(days=3)  # the last two days are never final
    return end - timedelta(days=WINDOW_DAYS - 1), end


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
    start, end = window(today or datetime.now(ZoneInfo('America/Los_Angeles')).date())
    url = GOOGLE_API + '/sites/' + quote(prop, safe='') + '/searchAnalytics/query'
    data = request(url, token, 'Bearer', {
        'startDate': start.isoformat(), 'endDate': end.isoformat(),
        'type': 'web', 'dataState': 'final',
        'dimensions': ['query'], 'rowLimit': ROW_LIMIT,
    })
    rows = data.get('rows', []) if isinstance(data, dict) else None
    if not isinstance(rows, list) or len(rows) > ROW_LIMIT:
        raise QueriesError('invalid response')
    out = []
    for row in rows:
        keys = row.get('keys') if isinstance(row, dict) else None
        if not isinstance(keys, list) or len(keys) != 1 or not isinstance(keys[0], str):
            raise QueriesError('invalid row')
        phrase = keys[0].strip()
        if not phrase:
            continue
        value = row.get('impressions')
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise QueriesError('invalid metric')
        out.append((phrase, int(value)))
    return out, (start, end)


def write(rows, path):
    """Header plus phrase/count pairs, comma separated and quoted."""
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
    creds = tuple(os.environ.get(name, '') for name in (
        'SCM_WM_GOOGLE_CLIENT_ID', 'SCM_WM_GOOGLE_CLIENT_SECRET',
        'SCM_WM_GOOGLE_REFRESH_TOKEN'))
    try:
        rows, (start, end) = fetch(creds)
    except QueriesError as error:
        print('Не удалось получить запросы: ' + str(error), file=sys.stderr)
        return 1
    if not rows:
        print('::notice title=Google queries::за период %s — %s запросов нет' % (start, end))
        return 0
    target = write(rows, OUT)
    total = sum(count for _, count in rows)
    print('::notice title=Google queries::%d запросов, %d показов, %s — %s' % (
        len(rows), total, start, end))
    # The list itself is the deliverable: without it there is nothing to
    # compare the site against.
    print('файл: ' + str(target))
    for phrase, count in rows[:15]:
        print('%6d  %s' % (count, phrase))
    emit(rows, 'Google queries list')
    return 0


if __name__ == '__main__':
    sys.exit(main())
