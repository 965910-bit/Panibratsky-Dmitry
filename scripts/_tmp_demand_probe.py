#!/usr/bin/env python3
"""One-off: does the site have any impressions or clicks in Yandex at all?

The audit answered `count: 0` for popular queries over one week. Before
building an alarm on that, it needs a firmer reading: a longer window and
a per-device split. A single zero can be a quiet week; zero across devices
over sixty days is a finding.

Read-only. Deleted once the answer is recorded.
"""
import json
import os
import sys
import urllib.parse

from webmaster_actions import ActionError, ApiError, NetworkError, SITE, YANDEX_API, api


def host_base(token, request=api):
    uid = request(YANDEX_API + '/user', token, 'OAuth').get('user_id')
    root = YANDEX_API + '/user/' + str(uid) + '/hosts'
    hosts = request(root, token, 'OAuth').get('hosts') or []
    hosts = [h for h in hosts if isinstance(h, dict)
             and h.get('ascii_host_url') == SITE and h.get('verified') is True]
    if len(hosts) != 1:
        raise ActionError('verified exact host unavailable')
    return root + '/' + urllib.parse.quote(hosts[0]['host_id'], safe='')


def query(base, token, extra, request=api):
    url = (base + '/search-queries/popular?order_by=TOTAL_SHOWS'
           '&query_indicator=TOTAL_SHOWS&query_indicator=TOTAL_CLICKS'
           '&' + extra)
    answer = request(url, token, 'OAuth')
    return {'count': answer.get('count'), 'queries': answer.get('queries'),
            'from': answer.get('date_from'), 'to': answer.get('date_to')}


def main():
    token = os.environ.pop('SCM_WM_YANDEX_ACCESS_TOKEN', '')
    try:
        base = host_base(token)
        sixty = query(base, token, 'date_from=2026-10-01&date_to=2026-12-03')
        desktop = query(base, token, 'date_from=2026-11-01&date_to=2026-12-03'
                                    '&device_type_indicator=DESKTOP')
        mobile = query(base, token, 'date_from=2026-11-01&date_to=2026-12-03'
                                   '&device_type_indicator=MOBILE_AND_TABLET')
        summary = api(base + '/summary', token, 'OAuth')
        allq = query(base, token, 'date_from=2026-10-01&date_to=2026-12-03&limit=50')
    except (ActionError, ApiError, NetworkError) as error:
        print('::error title=Demand probe::' + type(error).__name__ + ': ' + str(error))
        return 1
    for label, answer in (('60 дней', sixty), ('компьютеры', desktop),
                          ('телефоны и планшеты', mobile), ('все запросы', allq)):
        rows = answer['queries'] or []
        # Every query with its impressions and clicks: totals alone hide where demand sits.
        detail = '; '.join(
            f"{r.get('query_text')}={r.get('indicators',{}).get('TOTAL_SHOWS')}"
            f"/{r.get('indicators',{}).get('TOTAL_CLICKS')}"
            for r in rows[:20])
        print(f"::notice title=Показы/клики {label}::count={answer['count']} "
              f"период={answer['from']}…{answer['to']} {detail[:800] or 'пусто'}")
    print('::warning title=Сводка::' + json.dumps(
        {k: summary.get(k) for k in ('sqi', 'searchable_pages_count',
                                     'excluded_pages_count')}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
