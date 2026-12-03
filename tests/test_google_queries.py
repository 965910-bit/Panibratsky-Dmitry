"""The query export is the only real-demand input the site has.

It must write a file demand_coverage.py can read, and it must not invent rows.
"""
import sys, unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import webmaster_google_queries as q
import demand_coverage as d


def responder(rows):
    def call(url, token, scheme, body=None):
        return {'rows': rows}
    return call


def identity(*args, **kwargs):
    # The real inspect() receives the credentials positionally.
    return {'status': 'connected', 'property_type': 'url_prefix'}


class WindowTests(unittest.TestCase):
    def test_window_ends_before_final_data(self):
        start, end = q.window(date(2026, 12, 10))
        self.assertEqual(end, date(2026, 12, 7))
        self.assertEqual((end - start).days + 1, q.WINDOW_DAYS)

    def test_row_limit_is_small_enough_to_bound_the_file(self):
        self.assertLessEqual(q.ROW_LIMIT, 1000)


class FetchTests(unittest.TestCase):
    def fetch(self, rows):
        return q.fetch(('a', 'b', 'c'), refresh=lambda *a: 'token',
                       identify=identity, request=responder(rows),
                       today=date(2026, 12, 10))

    def test_rows_are_parsed(self):
        rows, _ = self.fetch([{'keys': ['склад'], 'impressions': 12}])
        self.assertEqual(rows, [('склад', 12)])

    def test_missing_impressions_is_refused(self):
        with self.assertRaises(q.QueriesError):
            self.fetch([{'keys': ['склад']}])

    def test_negative_impressions_is_refused(self):
        with self.assertRaises(q.QueriesError):
            self.fetch([{'keys': ['склад'], 'impressions': -1}])

    def test_empty_phrase_is_dropped(self):
        rows, _ = self.fetch([{'keys': ['   '], 'impressions': 3}])
        self.assertEqual(rows, [])

    def test_multiple_keys_is_refused(self):
        with self.assertRaises(q.QueriesError):
            self.fetch([{'keys': ['a', 'b'], 'impressions': 3}])

    def test_missing_credentials_are_refused(self):
        with self.assertRaises(q.QueriesError):
            q.fetch(('', '', ''))


class RoundTripTests(unittest.TestCase):
    def test_written_file_is_readable_by_the_coverage_script(self):
        """The two scripts must agree; a format change on one side would
        silently produce an empty demand table on the other."""
        import tempfile
        rows = [('оборачиваемость запасов', 120), ('фрахт расчёт', 40)]
        with tempfile.TemporaryDirectory() as tmp:
            path = q.write(rows, Path(tmp, 'out.csv'))
            self.assertEqual(d.read_wordstat(path), rows)


if __name__ == '__main__':
    unittest.main()
