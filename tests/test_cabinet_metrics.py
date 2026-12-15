"""Сборщик метрик кабинета: разбор series, тоталов и формы notice."""
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import cabinet_metrics as cm


def fake_rows():
    return [
        {'dimensionValues': [{'value': '20261201'}],
         'metricValues': [{'value': '10'}, {'value': '50'}, {'value': '7'}]},
        {'dimensionValues': [{'value': '20261214'}],
         'metricValues': [{'value': '20'}, {'value': '80'}, {'value': '12'}]},
        {'dimensionValues': [{'value': '20261208'}],
         'metricValues': [{'value': '5'}, {'value': '25'}, {'value': '4'}]},
    ]


class FetchSeriesTests(unittest.TestCase):
    def test_series_sorted_and_parsed(self):
        series = cm.fetch_series('tok',
                                 request=lambda *a: {'rows': fake_rows()},
                                 verify=lambda t: True)
        self.assertEqual([r['date'] for r in series],
                         ['2026-12-01', '2026-12-08', '2026-12-14'])
        self.assertEqual(series[1], {'date': '2026-12-08',
                                     'sessions': 5, 'views': 25, 'users': 4})

    def test_unverified_identity_fails(self):
        with self.assertRaises(cm.MetricsError):
            cm.fetch_series('tok', request=lambda *a: {}, verify=lambda t: False)

    def test_invalid_rows_fail_closed(self):
        with self.assertRaises(cm.MetricsError):
            cm.fetch_series('tok',
                            request=lambda *a: {'rows': [{'dimensionValues': []}]},
                            verify=lambda t: True)


class TotalsTests(unittest.TestCase):
    def test_totals_take_tail(self):
        series = [{'date': f'2026-12-{d:02d}', 'sessions': 1, 'views': 2, 'users': 1}
                  for d in range(1, 15)]
        t7 = cm.totals(series, 7)
        self.assertEqual(t7, {'sessions': 7, 'views': 14, 'users': 7, 'days': 7})

    def test_sparse_series_uses_calendar_window_not_last_rows(self):
        # GA4 не отдаёт дни без трафика: без календарного окна «7 дней»
        # захватило бы и06.12, хотя окно —09–14.12.
        series = [{'date': '2026-12-06', 'sessions': 2, 'views': 3, 'users': 1},
                  {'date': '2026-12-13', 'sessions': 2, 'views': 2, 'users': 2}]
        t7 = cm.totals(series, 7, end='2026-12-14')
        self.assertEqual(t7, {'sessions': 2, 'views': 2, 'users': 2, 'days': 1})
        t14 = cm.totals(series, 14, end='2026-12-14')
        self.assertEqual(t14, {'sessions': 4, 'views': 5, 'users': 3, 'days': 2})


class NoticeTests(unittest.TestCase):
    def test_notice_contains_totals_and_series(self):
        series = cm.fetch_series('tok',
                                 request=lambda *a: {'rows': fake_rows()},
                                 verify=lambda t: True)
        notice = cm.build_notice(series, '2026-12-15T06:17:00Z')
        self.assertIn('::notice title=Cabinet GA4 metrics::', notice)
        self.assertIn('views_7d=', notice)
        self.assertIn('series=12-01:10/50/7', notice)
        self.assertIn('generated=2026-12-15T06:17:00Z', notice)


class MainTests(unittest.TestCase):
    def test_missing_token_fails(self):
        self.assertEqual(cm.main([], {}, now=None), 1)

    def test_success_prints_notice(self):
        with mock.patch.object(cm, 'fetch_series',
                               return_value=[{'date': '2026-12-14',
                                              'sessions': 3, 'views': 9, 'users': 2}]):
            with mock.patch('sys.stdout') as out:
                code = cm.main([], {'MONITOR_WIF_ACCESS_TOKEN': 'x'})
        self.assertEqual(code, 0)
        written = ' '.join(str(c) for call in out.write.call_args_list
                           for c in call.args)
        self.assertIn('Cabinet GA4 metrics', written)


class WorkflowIntegrationTests(unittest.TestCase):
    def test_metrics_run_only_inside_authorized_ga4_jobs(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-wif.yml').read_text(encoding='utf-8')
        # Шаг стоит и в превью-джобе (по запросу), и в ежедневной расписной.
        self.assertEqual(workflow.count('python3 scripts/cabinet_metrics.py'), 2)
        self.assertIn('Collect cabinet visits and views metrics', workflow)
        # Отдельный workflow не получает GA4-токен: attribute condition
        # bootstrap_ga4_wif.py привязан к analytics-ga4-wif.yml@refs/heads/main.
        self.assertFalse((ROOT / '.github/workflows/cabinet-metrics.yml').exists())
        self.assertNotIn('cabinet-metrics.yml', workflow)


if __name__ == '__main__':
    unittest.main()
