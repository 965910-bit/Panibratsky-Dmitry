"""A private demand report must never mistake source failure for zero demand."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import demand_exports
from demand_paths import data_path
import weekly_demand_report as w

META = {'requested': {'from': '2026-11-26', 'to': '2026-12-02'},
        'actual': None, 'row_limit_reached': False}


class CollectTests(unittest.TestCase):
    def test_matching_phrases_in_successful_exports_are_summed(self):
        exports = [{'rows': [['склад', 3]]}, {'rows': [['Склад', 4]]}]
        self.assertEqual(w.collect(exports), [('склад', 7)])

    def test_no_exports_returns_no_rows(self):
        self.assertEqual(w.collect([]), [])


class ReportTests(unittest.TestCase):
    def capture(self, rows):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = w.report(rows)
        return code, buffer.getvalue()

    def test_empty_success_does_not_claim_zero_impressions(self):
        code, out = self.capture([])
        self.assertEqual(code, 0)
        self.assertIn('Нет фраз с положительными показами', out)
        self.assertIn('не доказывает отсутствие показов', ' '.join(out.split()))

    def test_report_lists_gaps_and_caveats(self):
        code, out = self.capture([('герасимов дмитрий сергеевич', 5), ('фрахт расчёт', 1)])
        self.assertEqual(code, 0)
        self.assertIn('фрахт расчёт', out)
        self.assertIn('не весь трафик сайта', out)
        self.assertIn('не доказывает', out)

    def test_person_queries_are_qualified(self):
        _, out = self.capture([('герасимов дмитрий строи', 2)])
        self.assertIn('проверьте, относится ли уточнение к вам', out)


class PrivateReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.yandex = root / 'yandex.csv'
        self.google = root / 'google.csv'
        self.target = root / 'report.txt'
        self.env = {'YANDEX_QUERIES_FILE': str(self.yandex),
                    'GOOGLE_QUERIES_FILE': str(self.google),
                    'DEMAND_REPORT_FILE': str(self.target),
                    'DEMAND_YANDEX_OUTCOME': 'not_requested',
                    'DEMAND_GOOGLE_OUTCOME': 'not_requested'}

    def make_export(self, source, rows, metadata=META):
        path = self.yandex if source == 'yandex' else self.google
        return demand_exports.write(path, source, rows, metadata)

    def run_report(self, **overrides):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {**self.env, **overrides}, clear=True), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = w.main()
        return code, stdout.getvalue() + stderr.getvalue(), self.target.read_text(encoding='utf-8')

    def test_details_and_actual_dates_only_enter_private_output(self):
        metadata = {**META, 'actual': {'from': '2026-11-27', 'to': '2026-12-01'},
                    'row_limit_reached': True}
        self.make_export('yandex', [('private-query-xyz', 5)], metadata)
        code, log, report = self.run_report(DEMAND_YANDEX_OUTCOME='success')
        self.assertEqual(code, 0)
        self.assertNotIn('private-query-xyz', log)
        self.assertIn('private-query-xyz', report)
        self.assertIn('Google: в этом запуске не запрашивался', report)
        self.assertIn('2026-11-27 — 2026-12-01', report)
        self.assertIn('Достигнут лимит', report)
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)

    def test_partial_failure_returns_nonzero_and_does_not_consume_stale_export(self):
        self.make_export('yandex', [('stale-private-query', 50)])
        self.make_export('google', [('fresh-private-query', 2)])
        code, log, report = self.run_report(DEMAND_YANDEX_OUTCOME='failure', DEMAND_GOOGLE_OUTCOME='success')
        self.assertEqual(code, 1)
        self.assertIn('Яндекс: не удалось получить или сохранить данные', report)
        self.assertIn('fresh-private-query', report)
        self.assertNotIn('stale-private-query', report)
        self.assertNotIn('private-query', log)

    def test_missing_sources_are_not_claimed_to_have_zero_queries(self):
        code, _, report = self.run_report(DEMAND_YANDEX_OUTCOME='failure', DEMAND_GOOGLE_OUTCOME='failure')
        self.assertEqual(code, 1)
        self.assertIn('ни один источник не предоставил проверенные данные', report)
        self.assertNotIn('Нет фраз с положительными показами', report)

    def test_unknown_status_never_uses_existing_data(self):
        self.make_export('yandex', [('stale-query', 1)])
        code, _, report = self.run_report(DEMAND_YANDEX_OUTCOME='unknown')
        self.assertEqual(code, 1)
        self.assertNotIn('stale-query', report)
        self.assertIn('состояние источника или данные не подтверждены', report)

    def test_successful_empty_export_is_not_mistaken_for_failure(self):
        self.make_export('yandex', [])
        code, _, report = self.run_report(DEMAND_YANDEX_OUTCOME='success')
        self.assertEqual(code, 0)
        self.assertIn('Нет фраз с положительными показами', report)
        self.assertIn('не доказывает отсутствие показов', ' '.join(report.split()))

    def test_missing_or_corrupt_success_output_is_an_error(self):
        code, _, report = self.run_report(DEMAND_YANDEX_OUTCOME='success')
        self.assertEqual(code, 1)
        self.assertIn('не подтверждены', report)
        data_path(self.yandex).write_text('{broken', encoding='utf-8')
        code, _, report = self.run_report(DEMAND_YANDEX_OUTCOME='success')
        self.assertEqual(code, 1)
        self.assertNotIn('Нет фраз с положительными показами', report)

    def test_unexpected_error_does_not_leak_query_or_claim_zero(self):
        self.make_export('yandex', [('private-query-xyz', 5)])
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(w, 'collect', side_effect=RuntimeError('private-query-xyz')), \
                patch.dict(os.environ, {**self.env, 'DEMAND_YANDEX_OUTCOME': 'success'}, clear=True), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            self.assertEqual(w.main(), 1)
        self.assertNotIn('private-query-xyz', stdout.getvalue() + stderr.getvalue())
        self.assertIn('Отчёт недоступен', self.target.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
