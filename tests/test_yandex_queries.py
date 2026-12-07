"""Yandex query exports must distinguish empty responses, failures and stale data."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import demand_coverage as coverage
import demand_exports
from demand_paths import data_path
import yandex_queries as y

META = {'requested': {'from': '2026-11-26', 'to': '2026-12-02'},
        'actual': {'from': '2026-11-27', 'to': '2026-12-01'}, 'row_limit_reached': False}
ENV = {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
       'SCM_WM_YANDEX_ACCESS_TOKEN': 'secret-token'}


class Responder:
    def __init__(self, queries, **extra):
        self.data = {'queries': queries, **extra}
        self.calls = []

    def __call__(self, url, token, scheme, body=None):
        self.calls.append(url)
        if url.endswith('/user'):
            return {'user_id': 7}
        if url.endswith('/hosts'):
            return {'hosts': [{'ascii_host_url': y.SITE, 'host_id': 'https:scm-news.ru:443', 'verified': True}]}
        return self.data


class WindowTests(unittest.TestCase):
    def test_default_is_seven_completed_calendar_dates(self):
        with patch.dict(os.environ, {}, clear=True):
            start, end = y.window(date(2026, 12, 3))
        self.assertEqual((start, end), (date(2026, 11, 26), date(2026, 12, 2)))
        self.assertEqual((end - start).days + 1, 7)

    def test_window_can_be_widened_and_invalid_values_are_refused(self):
        with patch.dict(os.environ, {'QUERIES_WINDOW_DAYS': '30'}, clear=True):
            start, end = y.window(date(2026, 12, 3))
            self.assertEqual((end - start).days + 1, 30)
        for value in ('', '0', '91', '-1', 'x'):
            with self.subTest(value=value), patch.dict(os.environ, {'QUERIES_WINDOW_DAYS': value}), \
                    self.assertRaises(y.QueriesError):
                y.window(date(2026, 12, 3))


class FetchTests(unittest.TestCase):
    def test_rows_are_sorted_and_returned_period_is_preserved(self):
        responder = Responder([
            {'query_text': 'склад', 'indicators': {'TOTAL_SHOWS': 1}},
            {'query_text': 'запасы', 'indicators': {'TOTAL_SHOWS': 5}},
        ], date_from='2026-11-27', date_to='2026-12-01', count='3')
        with patch.dict(os.environ, {}, clear=True):
            rows, meta = y.fetch('token', request=responder, today=date(2026, 12, 3))
        self.assertEqual(rows, [('запасы', 5), ('склад', 1)])
        self.assertEqual(meta['requested'], META['requested'])
        self.assertEqual(meta['actual'], META['actual'])
        self.assertTrue(meta['row_limit_reached'])
        url = responder.calls[-1]
        self.assertIn('https%3Ascm-news.ru%3A443', url)
        self.assertNotIn('token', url)
        self.assertEqual(parse_qs(urlsplit(url).query), {
            'order_by': ['TOTAL_SHOWS'],
            'query_indicator': ['TOTAL_SHOWS'],
            'date_from': ['2026-11-26'], 'date_to': ['2026-12-02'],
            'limit': ['500'], 'offset': ['0'],
        })

    def test_unrequested_indicators_are_refused_even_for_blank_phrases(self):
        for phrase in ('private-phrase', '   '):
            for extra in ('TOTAL_CLICKS', 'AVG_SHOW_POSITION', 'unexpected'):
                with self.subTest(phrase=phrase, extra=extra), self.assertRaises(y.QueriesError):
                    y.fetch('token', request=Responder([{
                        'query_text': phrase,
                        'query_id': 'documented-but-unused-id',
                        'indicators': {'TOTAL_SHOWS': 5, extra: 1},
                    }]), today=date(2026, 12, 3))

    def test_documented_query_id_is_accepted_but_not_returned(self):
        rows, _ = y.fetch('token', request=Responder([{
            'query_id': 'unused-query-id', 'query_text': 'private-phrase',
            'indicators': {'TOTAL_SHOWS': 5},
        }]), today=date(2026, 12, 3))
        self.assertEqual(rows, [('private-phrase', 5)])

    def test_zero_shows_are_dropped_but_missing_metric_is_an_error(self):
        rows, meta = y.fetch('token', request=Responder([
            {'query_text': 'склад', 'indicators': {'TOTAL_SHOWS': 0}}]), today=date(2026, 12, 3))
        self.assertEqual(rows, [])
        self.assertIsNone(meta['actual'])
        for value in (None, -1, 1.5, float('nan'), True):
            with self.subTest(value=value), self.assertRaises(y.QueriesError):
                y.fetch('token', request=Responder([
                    {'query_text': 'склад', 'indicators': {'TOTAL_SHOWS': value}}]),
                    today=date(2026, 12, 3))

    def test_missing_token_and_malformed_response_are_refused(self):
        with self.assertRaises(y.QueriesError):
            y.fetch('')
        with self.assertRaises(y.QueriesError):
            y.fetch('token', request=Responder([], date_from='bad', date_to='2026-12-01'),
                    today=date(2026, 12, 3))
        with self.assertRaises(y.QueriesError):
            y.fetch('token', request=Responder([{}], count=0), today=date(2026, 12, 3))
        with self.assertRaises(y.QueriesError):
            y.fetch('token', request=Responder([{'indicators': {'TOTAL_SHOWS': 3}}]),
                    today=date(2026, 12, 3))

    def test_host_must_match_exactly_and_be_unambiguous(self):
        for hosts in ([{'ascii_host_url': 'https://other.ru/', 'host_id': 'x', 'verified': True}],
                      [{'ascii_host_url': y.SITE, 'host_id': 'x', 'verified': False}],
                      [{'ascii_host_url': y.SITE, 'host_id': 'x'}],
                      [{'ascii_host_url': y.SITE, 'host_id': 'x', 'verified': True},
                       {'ascii_host_url': y.SITE, 'host_id': 'y', 'verified': False}],
                      'invalid'):
            class Wrong(Responder):
                def __call__(self, url, token, scheme, body=None):
                    if url.endswith('/hosts'):
                        return {'hosts': hosts}
                    return super().__call__(url, token, scheme, body)
            with self.assertRaises(y.QueriesError):
                y.fetch('token', request=Wrong([]), today=date(2026, 12, 3))


class PrivateOutputTests(unittest.TestCase):
    def test_main_saves_queries_and_period_without_printing_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp, 'queries.csv')
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.dict(os.environ, ENV, clear=True), patch.object(y, 'OUT', str(output)), \
                    patch.object(y, 'fetch', return_value=([('private-phrase', 5)], META)), \
                    contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                self.assertEqual(y.main(), 0)
            self.assertNotIn('private-phrase', stdout.getvalue() + stderr.getvalue())
            self.assertNotIn('secret-token', stdout.getvalue() + stderr.getvalue())
            self.assertIn('private-phrase', output.read_text(encoding='utf-8'))
            self.assertEqual(demand_exports.read(data_path(output), expected_source='yandex')['rows'],
                             [['private-phrase', 5]])
            for path in (output, data_path(output)):
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_empty_success_and_failure_are_distinguishable_without_leaking(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp, 'queries.csv')
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.dict(os.environ, ENV, clear=True), patch.object(y, 'OUT', str(output)), \
                    patch.object(y, 'fetch', return_value=([], META)), \
                    contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                self.assertEqual(y.main(), 0)
            self.assertEqual(coverage.read_wordstat(output), [])
            self.assertEqual(demand_exports.read(data_path(output))['rows'], [])
            with patch.dict(os.environ, ENV, clear=True), patch.object(y, 'OUT', str(output)), \
                    patch.object(y, 'fetch', side_effect=RuntimeError('secret-token private-phrase')), \
                    contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                self.assertEqual(y.main(), 1)
            self.assertNotIn('private-phrase', stdout.getvalue() + stderr.getvalue())
            self.assertNotIn('secret-token', stdout.getvalue() + stderr.getvalue())
            # Old data is deliberately not deleted; the report must use step outcome, not its existence.
            self.assertTrue(data_path(output).is_file())

    def test_legacy_csv_remains_readable(self):
        rows = [('опыт работы в закупках', 3), ('склад', 1)]
        with tempfile.TemporaryDirectory() as tmp:
            path = y.write(rows, Path(tmp, 'out.csv'))
            self.assertEqual(coverage.read_wordstat(path), rows)


if __name__ == '__main__':
    unittest.main()
