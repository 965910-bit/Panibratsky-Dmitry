#!/usr/bin/env python3
"""Collect real GA4 visits and views metrics for the owner cabinet (read-only).

Requires MONITOR_WIF_ACCESS_TOKEN — a short-lived read-only token produced by
the google-github-actions/auth WIF step. Prints one parseable ::notice
annotation with totals and the daily series, and optionally writes a JSON
file when a path argument is given.

No Google writes, no Telegram delivery, no GitHub issue updates.
"""
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analytics_ga4_wif_read as ga4
from analytics_ga4_reports_diagnostic import request as ga4_request

DATE_RE = re.compile(r'^\d{8}$')


class MetricsError(Exception):
    pass


def fetch_series(token, *, request=ga4_request, verify=ga4.verify):
    """Return the last 14 days of sessions/views/users as sorted dicts."""
    if verify(token) is not True:
        raise MetricsError('identity_unconfirmed')
    body = {
        'dateRanges': [{'startDate': '14daysAgo', 'endDate': 'yesterday'}],
        'dimensions': [{'name': 'date'}],
        'metrics': [
            {'name': 'sessions'},
            {'name': 'screenPageViews'},
            {'name': 'activeUsers'},
        ],
        # порядок дат обеспечивает локальный series.sort ниже; лишних полей
        # в запросе нет, чтобы не ловить INVALID_ARGUMENT от Data API.
    }
    data = request(ga4.PROPERTY, token, 'runReport', body)
    if not isinstance(data, dict) or not isinstance(data.get('rows'), list):
        raise MetricsError('invalid_response')
    series = []
    for row in data['rows']:
        dims = row.get('dimensionValues') or []
        mets = row.get('metricValues') or []
        if len(dims) != 1 or len(mets) != 3:
            raise MetricsError('invalid_rows')
        raw = (dims[0] or {}).get('value') if isinstance(dims[0], dict) else None
        if not raw or not DATE_RE.match(raw):
            raise MetricsError('invalid_date')

        def num(index):
            value = (mets[index] or {}).get('value', '0') if isinstance(mets[index], dict) else None
            try:
                return int(float(value))
            except (TypeError, ValueError):
                raise MetricsError('invalid_metric') from None

        series.append({'date': f'{raw[0:4]}-{raw[4:6]}-{raw[6:8]}',
                       'sessions': num(0), 'views': num(1), 'users': num(2)})
    series.sort(key=lambda item: item['date'])
    return series


def totals(series, days, end=None):
    """Суммы за days календарных дней, заканчивающихся на end (включительно).

    GA4 опускае�� дни без трафика, поэтому окно считается от календаря,
    а не от последних N строк series: иначе «7 дней» на разреженных данных
    превращается в «последние 7 строк с данными».
    """
    if not series:
        return {'sessions': 0, 'views': 0, 'users': 0, 'days': 0}
    last = end or series[-1]['date']
    cutoff = (datetime.date.fromisoformat(last)
              - datetime.timedelta(days=days - 1)).isoformat()
    rows = [r for r in series if r['date'] >= cutoff]
    return {'sessions': sum(r['sessions'] for r in rows),
            'views': sum(r['views'] for r in rows),
            'users': sum(r['users'] for r in rows),
            'days': len(rows)}


def build_notice(series, generated):
    # Окна заканчиваются ВЧЕРА (как и запрос14daysAgo..yesterday).
    end = (datetime.date.fromisoformat(generated[:10])
           - datetime.timedelta(days=1)).isoformat()
    t7 = totals(series, 7, end=end)
    t14 = totals(series, 14, end=end)
    compact = ','.join(f"{r['date'][5:]}:{r['sessions']}/{r['views']}/{r['users']}"
                       for r in series)
    return ('::notice title=Cabinet GA4 metrics::'
            f"sessions_7d={t7['sessions']}; views_7d={t7['views']}; users_7d={t7['users']}; "
            f"sessions_14d={t14['sessions']}; views_14d={t14['views']}; "
            f"series={compact}; generated={generated}")


def main(argv=None, env=None, now=None):
    argv = sys.argv[1:] if argv is None else argv
    env = os.environ if env is None else env
    if len(argv) > 1:
        print('usage: cabinet_metrics.py [metrics.json]', file=sys.stderr)
        return 1
    token = env.get('MONITOR_WIF_ACCESS_TOKEN', '')
    if not token:
        print('::error title=Cabinet GA4 metrics::missing_token; ga4_writes=0',
              file=sys.stderr)
        return 1
    now = now or datetime.datetime.now(datetime.timezone.utc)
    generated = now.replace(microsecond=0).isoformat().replace('+00:00', 'Z')
    try:
        series = fetch_series(token)
        if not series:
            raise MetricsError('empty_series')
        print(build_notice(series, generated))
        end = (datetime.date.fromisoformat(generated[:10])
               - datetime.timedelta(days=1)).isoformat()
        payload = {'generated': generated, 'source': 'GA4 WIF read-only',
                   'totals_7d': totals(series, 7, end=end),
                   'totals_14d': totals(series, 14, end=end),
                   'series': series}
        if argv:
            with open(argv[0], 'w', encoding='utf-8') as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=1)
        return 0
    except MetricsError as error:
        print(f'::error title=Cabinet GA4 metrics::status={error}; ga4_writes=0',
              file=sys.stderr)
        return 1
    except Exception as error:  # маскируем детали: в аннотацию — только класс
        print(f'::error title=Cabinet GA4 metrics::status=source_unavailable; '
              f'error={type(error).__name__}; ga4_writes=0',
              file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
