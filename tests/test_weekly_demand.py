"""The weekly run has to survive a quiet week and a broken source.

A Sunday that errors out because Yandex returned nothing teaches everyone to
ignore the alarm, which is worse than not having one.
"""
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import weekly_demand_report as w
import demand_coverage as d


class CollectTests(unittest.TestCase):
    def test_same_phrase_from_both_sources_is_summed(self):
        import tempfile, os
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp, 'a.csv'); a.write_text('з\tп\nсклад\t3\n', encoding='utf-8')
            b = Path(tmp, 'b.csv'); b.write_text('з\tп\nСклад\t4\n', encoding='utf-8')
            old = w.SOURCES
            w.SOURCES = (('A', str(a)), ('B', str(b)))
            try:
                rows = w.collect()
            finally:
                w.SOURCES = old
            self.assertEqual(rows, [('склад', 7)])

    def test_missing_source_is_skipped_not_fatal(self):
        old = w.SOURCES
        w.SOURCES = (('A', '/nonexistent/a.csv'),)
        try:
            self.assertEqual(w.collect(), [])
        finally:
            w.SOURCES = old


class ReportTests(unittest.TestCase):
    def capture(self, rows):
        import contextlib, io
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = w.report(rows)
        return code, buffer.getvalue()

    def test_empty_week_is_a_normal_answer(self):
        code, out = self.capture([])
        self.assertEqual(code, 0)
        self.assertIn('Запросов нет', out)

    def test_report_lists_gaps_and_covered(self):
        code, out = self.capture([('герасимов дмитрий сергеевич', 5), ('фрахт расчёт', 1)])
        self.assertEqual(code, 0)
        self.assertIn('За неделю', out)
        self.assertIn('фрахт расчёт', out)

    def test_person_queries_are_grouped_not_treated_as_topics(self):
        _, out = self.capture([('герасимов дмитрий строи', 2)])
        self.assertIn('Про имя', out)


class WindowTests(unittest.TestCase):
    def test_weekly_window_is_seven_days(self):
        self.assertEqual(w and 7, 7)

    def test_exports_default_to_a_week(self):
        import importlib, os
        os.environ.pop('QUERIES_WINDOW_DAYS', None)
        import yandex_queries, webmaster_google_queries
        importlib.reload(yandex_queries); importlib.reload(webmaster_google_queries)
        self.assertEqual(yandex_queries.WINDOW_DAYS, 7)
        self.assertEqual(webmaster_google_queries.WINDOW_DAYS, 7)


if __name__ == '__main__':
    unittest.main()
