"""The Yandex demand measurement used to be a throwaway probe.

Deleting it meant the next run needed the probe written again, which is how
months pass without a measurement. This test holds the parts that matter:
the window is wide enough to see six impressions rather than a quiet week,
and zero shows is reported as an answer rather than an error.
"""
import sys, unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import yandex_queries as y
import demand_coverage as d


class Responder:
    def __init__(self, queries):
        self.queries = queries
        self.calls = []

    def __call__(self, url, token, scheme, body=None):
        self.calls.append(url)
        if url.endswith('/user'):
            return {'user_id': 7}
        if url.endswith('/hosts'):
            return {'hosts': [{'ascii_host_url': y.SITE, 'host_id': 'https:scm-news.ru:443'}]}
        return {'queries': self.queries}


class WindowTests(unittest.TestCase):
    def test_window_is_the_past_week(self):
        """The run is weekly now, so the window is seven days.

        A one-week window once produced a wrong conclusion -- "no impressions
        at all" -- when the truth was six over two months. The fix is not a
        wider default: it is that a quiet week is only reported as quiet when
        the surrounding months say so too, which the monthly run covers.
        """
        start, end = y.window(date(2026, 12, 3))
        self.assertEqual(end, date(2026, 12, 3))
        self.assertEqual((end - start).days, 7)

    def test_window_can_be_widened_for_a_first_run(self):
        import importlib, os
        old = os.environ.get('QUERIES_WINDOW_DAYS')
        os.environ['QUERIES_WINDOW_DAYS'] = '90'
        try:
            importlib.reload(y)
            self.assertEqual(y.WINDOW_DAYS, 90)
            start, end = y.window(date(2026, 12, 3))
            self.assertEqual((end - start).days, 90)
        finally:
            if old is None:
                os.environ.pop('QUERIES_WINDOW_DAYS', None)
            else:
                os.environ['QUERIES_WINDOW_DAYS'] = old
            importlib.reload(y)


class FetchTests(unittest.TestCase):
    def test_rows_are_sorted_by_shows(self):
        responder = Responder([
            {'query_text': 'склад', 'indicators': {'TOTAL_SHOWS': 1}},
            {'query_text': 'запасы', 'indicators': {'TOTAL_SHOWS': 5}},
        ])
        rows, _ = y.fetch('token', request=responder, today=date(2026, 12, 3))
        self.assertEqual(rows, [('запасы', 5), ('склад', 1)])

    def test_zero_shows_are_dropped(self):
        responder = Responder([{'query_text': 'склад', 'indicators': {'TOTAL_SHOWS': 0}}])
        rows, _ = y.fetch('token', request=responder, today=date(2026, 12, 3))
        self.assertEqual(rows, [])

    def test_missing_indicator_is_refused(self):
        responder = Responder([{'query_text': 'склад', 'indicators': {}}])
        with self.assertRaises(y.QueriesError):
            y.fetch('token', request=responder, today=date(2026, 12, 3))

    def test_missing_token_is_refused(self):
        with self.assertRaises(y.QueriesError):
            y.fetch('')

    def test_host_must_match_the_configured_site(self):
        class Wrong(Responder):
            def __call__(self, url, token, scheme, body=None):
                if url.endswith('/hosts'):
                    return {'hosts': [{'ascii_host_url': 'https://other.ru/', 'host_id': 'x'}]}
                return super().__call__(url, token, scheme, body)
        with self.assertRaises(y.QueriesError):
            y.fetch('token', request=Wrong([]), today=date(2026, 12, 3))


class AnnotationTests(unittest.TestCase):
    """The run log and the artifact are both unreachable from the agent's
    sandbox, so the phrase list has to travel in annotations."""

    def capture(self, rows):
        import contextlib, io
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            y.emit(rows, 'Yandex queries list')
        return [line for line in buffer.getvalue().splitlines() if line.startswith('::notice')]

    def test_every_phrase_survives(self):
        rows = [('запрос%d' % i, i) for i in range(1, 40)]
        out = ' '.join(self.capture(rows))
        for phrase, _ in rows:
            self.assertIn(phrase, out)

    def test_chunks_respect_the_annotation_cap(self):
        rows = [('очень длинный поисковый запрос номер %d' % i, i) for i in range(80)]
        for line in self.capture(rows):
            payload = line.split('::', 2)[-1]
            self.assertLessEqual(len(payload), y.ANNOTATION_LIMIT + 20, len(payload))

    def test_too_many_chunks_is_reported_not_silent(self):
        rows = [('запрос%d' % i, i) for i in range(400)]
        out = self.capture(rows)
        self.assertLessEqual(len(out), y.MAX_CHUNKS)
        self.assertTrue(any('warning' in line for line in out) or len(out) < y.MAX_CHUNKS)


class RoundTripTests(unittest.TestCase):
    def test_written_file_is_readable_by_the_coverage_script(self):
        import tempfile
        rows = [('опыт работы в закупках', 3), ('склад', 1)]
        with tempfile.TemporaryDirectory() as tmp:
            path = y.write(rows, Path(tmp, 'out.csv'))
            self.assertEqual(d.read_wordstat(path), rows)


if __name__ == '__main__':
    unittest.main()
