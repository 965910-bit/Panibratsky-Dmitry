#!/usr/bin/env python3
"""Public executive vitrine: GA4 aggregates + first-party PV → data/executive_snapshot.json.

Aggregate numbers only (users/sessions/pageviews, channel split, goal event
counts) — no query strings, no user rows, no GSC data: everything that lands
in the file is safe to publish, same nature as the open /api/pv/stats.
CI logs print stages only, never the counts (house rule).
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analytics_ga4_diagnostic import PROPERTY, inventory                      # noqa: E402
from analytics_ga4_reports_diagnostic import REPORT_GOALS, request as ga     # noqa: E402
from webmaster_after_deploy import refresh_google                             # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..',
                   'data', 'executive_snapshot.json')


class VitrineError(Exception):
    pass


def digits(value):
    if not isinstance(value, str) or not value.isascii() or not value.isdigit() or len(value) > 18:
        raise VitrineError('ga count')
    return int(value)


def totals(prop, token, start, end):
    body = {
        'dateRanges': [{'startDate': start, 'endDate': end}],
        'metrics': [{'name': 'activeUsers'}, {'name': 'sessions'},
                    {'name': 'screenPageViews'}],
        'limit': '1',
    }
    rows = ga(prop, token, 'runReport', body).get('rows', [])
    if not isinstance(rows, list) or len(rows) > 1:
        raise VitrineError('ga rows')
    if not rows:
        return {'active_users': 0, 'sessions': 0, 'page_views': 0}
    vals = rows[0].get('metricValues') if isinstance(rows[0], dict) else None
    if not isinstance(vals, list) or len(vals) != 3 or any(not isinstance(v, dict) for v in vals):
        raise VitrineError('ga metrics')
    return dict(zip(('active_users', 'sessions', 'page_views'),
                    [digits(v.get('value')) for v in vals]))


def channels(prop, token):
    body = {
        'dateRanges': [{'startDate': '28daysAgo', 'endDate': 'yesterday'}],
        'dimensions': [{'name': 'sessionDefaultChannelGroup'}],
        'metrics': [{'name': 'sessions'}],
        'limit': '20',
    }
    rows = ga(prop, token, 'runReport', body).get('rows', [])
    if not isinstance(rows, list) or len(rows) > 20:
        raise VitrineError('channel rows')
    out = []
    for row in rows:
        if not isinstance(row, dict):
            raise VitrineError('channel row')
        d = row.get('dimensionValues')
        v = row.get('metricValues')
        if (not isinstance(d, list) or len(d) != 1 or not isinstance(d[0], dict)
                or not isinstance(v, list) or len(v) != 1 or not isinstance(v[0], dict)):
            raise VitrineError('channel cells')
        name = d[0].get('value')
        if not isinstance(name, str) or not name.isprintable():
            raise VitrineError('channel name')
        out.append({'channel': name[:60], 'sessions': digits(v[0].get('value'))})
    out.sort(key=lambda x: -x['sessions'])
    return out[:6]


def goals(prop, token):
    body = {
        'dateRanges': [{'startDate': '28daysAgo', 'endDate': 'yesterday'}],
        'dimensions': [{'name': 'eventName'}],
        'metrics': [{'name': 'eventCount'}],
        'dimensionFilter': {'filter': {'fieldName': 'eventName',
                                       'inListFilter': {'values': list(REPORT_GOALS)}}},
        'limit': '100',
    }
    rows = ga(prop, token, 'runReport', body).get('rows', [])
    if not isinstance(rows, list) or len(rows) > len(REPORT_GOALS):
        raise VitrineError('goal rows')
    counts = {}
    for row in rows:
        d = row.get('dimensionValues') if isinstance(row, dict) else None
        v = row.get('metricValues') if isinstance(row, dict) else None
        if (not isinstance(d, list) or len(d) != 1 or not isinstance(d[0], dict)
                or not isinstance(v, list) or len(v) != 1 or not isinstance(v[0], dict)):
            raise VitrineError('goal cells')
        name = d[0].get('value')
        if name in REPORT_GOALS and name not in counts:
            counts[name] = digits(v[0].get('value'))
    return dict(sorted(counts.items(), key=lambda kv: -kv[1]))


def pv_stats():
    req = urllib.request.Request('https://scm-news.ru/api/pv/stats',
                                 headers={'accept': 'application/json',
                                          'User-Agent': 'executive-vitrine/1.0'})
    with urllib.request.urlopen(req, timeout=25) as res:
        data = json.loads(res.read().decode('utf-8'))
    if not isinstance(data, dict) or not data.get('ok'):
        raise VitrineError('pv stats')
    days = data.get('days') if isinstance(data.get('days'), list) else []
    if not isinstance(days, list) or any(not isinstance(d, dict) for d in days):
        raise VitrineError('pv days')
    last7 = sum(d.get('views', 0) for d in days[-7:] if isinstance(d.get('views'), int))
    prev7 = sum(d.get('views', 0) for d in days[-14:-7] if isinstance(d.get('views'), int))
    top = data.get('top') if isinstance(data.get('top'), list) else []
    return {
        'today': data.get('today', 0),
        'total14': data.get('total14', 0),
        'last7': last7,
        'prev7': prev7,
        'top': [{'path': t.get('path', ''), 'views': t.get('views', 0)}
                for t in top[:5] if isinstance(t, dict)][:5],
    }


def main():
    admin = (os.environ.get('SCM_GA4_CLIENT_ID', ''),
             os.environ.get('SCM_GA4_CLIENT_SECRET', ''),
             os.environ.get('SCM_GA4_REFRESH_TOKEN', ''))
    report = (os.environ.get('SCM_GA4_REPORT_CLIENT_ID', ''),
              os.environ.get('SCM_GA4_REPORT_CLIENT_SECRET', ''),
              os.environ.get('SCM_GA4_REPORT_REFRESH_TOKEN', ''))
    if not all(isinstance(x, str) and x and '\n' not in x and '\r' not in x for x in (*admin, *report)):
        raise VitrineError('credentials missing')

    print('vitrine: identify property')
    info = inventory(*admin)
    prop = info.get('property', '') if isinstance(info, dict) else ''
    if not isinstance(prop, str) or not PROPERTY.fullmatch(prop):
        raise VitrineError('property')

    print('vitrine: refresh report token')
    token = refresh_google(*report)

    print('vitrine: ga totals (28d + previous)')
    current = totals(prop, token, '28daysAgo', 'yesterday')
    previous = totals(prop, token, '56daysAgo', '29daysAgo')

    print('vitrine: ga channels')
    chan = channels(prop, token)

    print('vitrine: ga goals')
    gcounts = goals(prop, token)

    print('vitrine: first-party pv stats (private: skipped when not readable)')
    try:
        pv = pv_stats()
    except Exception as exc:  # the stats endpoint is owner-only now
        print(f'vitrine: pv stats skipped ({type(exc).__name__})')
        pv = None

    snapshot = {
        'generated': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'ga4': {
            'period': '28d',
            'current': current,
            'previous': previous,
            'channels': chan,
            'goals': gcounts,
        },
    }
    if pv is not None:
        snapshot['pv'] = pv
    # Round-trip validation before touching the published file.
    encoded = json.dumps(snapshot, ensure_ascii=False, indent=1, sort_keys=True) + '\n'
    json.loads(encoded)
    tmp = OUT + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        fh.write(encoded)
    os.replace(tmp, OUT)
    print('vitrine: snapshot written (counts not logged)')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:  # noqa: BLE001 — one clear line for CI annotations
        print(f'vitrine failed: {type(exc).__name__}: {exc}', file=sys.stderr)
        sys.exit(1)
