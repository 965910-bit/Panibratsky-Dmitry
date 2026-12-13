"""Search Console query exports are private, bounded and conservative."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, quote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import demand_coverage as coverage
import demand_exports
from demand_paths import data_path
import webmaster_google_queries as q
import webmaster_readonly

META = {'requested': {'from': '2026-12-01', 'to': '2026-12-07'},
        'actual': None, 'row_limit_reached': False}
ENV = {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
       'SCM_WM_GOOGLE_CLIENT_ID': 'id', 'SCM_WM_GOOGLE_CLIENT_SECRET': 'secret-token',
       'SCM_WM_GOOGLE_REFRESH_TOKEN': 'refresh'}


def responder(data):
    def call(url, token, scheme, body=None):
        return data
    return call


def identity(*args, **kwargs):
    return {'status': 'connected', 'property_type': 'url_prefix'}


class WindowTests(unittest.TestCase):
    def test_window_ends_before_recent_data_and_is_seven_dates(self):
        with patch.dict(os.environ, {}, clear=True):
            start, end = q.window(date(2026, 12, 10))
        self.assertEqual(end, date(2026, 12, 7))
        self.assertEqual((end - start).days + 1, 7)

    def test_window_limits_and_monthly_window(self):
        with patch.dict(os.environ, {'QUERIES_WINDOW_DAYS': '30'}, clear=True):
            start, end = q.window(date(2026, 12, 10))
            self.assertEqual((end - start).days + 1, 30)
        for value in ('', '0', '91', '-1', 'bad'):
            with self.subTest(value=value), patch.dict(os.environ, {'QUERIES_WINDOW_DAYS': value}), \
                    self.assertRaises(q.QueriesError):
                q.window(date(2026, 12, 10))
        self.assertEqual(q.ROW_LIMIT, 1000)


class FetchTests(unittest.TestCase):
    def fetch(self, data):
        with patch.dict(os.environ, {}, clear=True):
            return q.fetch(('a', 'b', 'c'), refresh=lambda *a: 'token',
                           identify=identity, request=responder(data),
                           today=date(2026, 12, 10))

    def test_rows_and_requested_dates_are_preserved(self):
        rows, meta = self.fetch({'rows': [{'keys': ['склад'], 'impressions': 12}]})
        self.assertEqual(rows, [('склад', 12)])
        self.assertEqual(meta, META)

    def test_both_fixed_properties_request_only_query_and_impressions(self):
        for kind, prop in (('domain', q.DOMAIN_PROPERTY), ('url_prefix', q.SITE)):
            with self.subTest(kind=kind), patch.dict(os.environ, {}, clear=True):
                request = Mock(return_value={'rows': [{'keys': ['private phrase'], 'impressions': 7}]})
                rows, metadata = q.fetch(('id', 'secret', 'refresh'), refresh=lambda *_: 'access-token',
                                         identify=lambda *_, **__: {'status': 'connected', 'property_type': kind},
                                         request=request, today=date(2026, 12, 10))
                url, token, scheme, body = request.call_args.args
                parsed = urlsplit(url)
                self.assertEqual(parsed.path, '/webmasters/v3/sites/' + quote(prop, safe='') + '/searchAnalytics/query')
                self.assertEqual(parse_qs(parsed.query), {'fields': ['rows(keys,impressions)']})
                self.assertEqual((token, scheme), ('access-token', 'Bearer'))
                self.assertEqual(body, {'startDate': '2026-12-01', 'endDate': '2026-12-07',
                                        'type': 'web', 'dataState': 'final',
                                        'dimensions': ['query'], 'rowLimit': 1000})
                self.assertEqual(rows, [('private phrase', 7)])
                self.assertEqual(metadata, META)
                self.assertNotIn('access-token', url)
        with self.assertRaises(q.QueriesError):
            q.query_url('https://unrelated.example/')

    def test_http_transport_keeps_the_mask_in_the_post_url(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_): return False
            def read(self, limit):
                self.limit = limit
                return b'{"rows":[{"keys":["synthetic"],"impressions":1}]}'
        response = Response()
        opener = Mock()
        opener.open.return_value = response
        with patch.dict(os.environ, {}, clear=True), \
                patch('urllib.request.build_opener', return_value=opener):
            rows, _ = q.fetch(('id', 'secret', 'refresh'), refresh=lambda *_: 'access-token',
                              identify=identity, today=date(2026, 12, 10))
        self.assertEqual(rows, [('synthetic', 1)])
        http_request = opener.open.call_args.args[0]
        self.assertEqual(http_request.get_method(), 'POST')
        self.assertEqual(parse_qs(urlsplit(http_request.full_url).query),
                         {'fields': ['rows(keys,impressions)']})
        self.assertEqual(http_request.get_header('Authorization'), 'Bearer access-token')
        self.assertNotIn('access-token', http_request.full_url)
        self.assertEqual(json.loads(http_request.data)['dimensions'], ['query'])
        self.assertEqual(opener.open.call_args.kwargs['timeout'], 20)
        self.assertEqual(response.limit, 2 * 1024 * 1024 + 1)

    def test_http_transport_rejects_hidden_duplicate_rows(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_): return False
            def read(self, limit):
                return (b'{"rows":[{"keys":["private"],"impressions":1,"clicks":2}],'
                        b'"rows":[{"keys":["other"],"impressions":1}]}')[:limit]
        opener = Mock()
        opener.open.return_value = Response()
        with patch.dict(os.environ, {}, clear=True), \
                patch('urllib.request.build_opener', return_value=opener), \
                self.assertRaises(webmaster_readonly.SnapshotError):
            q.fetch(('id', 'secret', 'refresh'), refresh=lambda *_: 'access-token',
                    identify=identity, today=date(2026, 12, 10))

    def test_unrequested_fields_are_rejected(self):
        payloads = [
            {'rows': [], 'responseAggregationType': 'byProperty'},
            {'rows': [], 'metadata': {}},
            {'rows': [{'keys': ['private'], 'impressions': 1, 'clicks': 2}]},
            {'rows': [{'keys': ['private'], 'impressions': 1, 'ctr': 0.5}]},
            {'rows': [{'keys': ['private'], 'impressions': 1, 'position': 3}]},
            {'rows': [{'keys': ['private'], 'impressions': 1, 'unexpected': 'secret'}]},
        ]
        for payload in payloads:
            with self.subTest(payload=payload), self.assertRaises(q.QueriesError):
                self.fetch(payload)

    def test_omitted_rows_are_empty_but_error_payload_is_rejected(self):
        self.assertEqual(self.fetch({})[0], [])
        with self.assertRaises(q.QueriesError):
            self.fetch({'error': {'message': 'secret'}, 'rows': []})
        for bad in ({'rows': None}, {'message': 'provider failure'}, {'metadata': 'bad'},
                    {'responseAggregationType': 'invalid'}):
            with self.subTest(data=bad), self.assertRaises(q.QueriesError):
                self.fetch(bad)

    def test_bad_metrics_and_keys_are_refused_without_rounding(self):
        for value in (None, -1, 1.5, float('nan'), True):
            with self.subTest(value=value), self.assertRaises(q.QueriesError):
                self.fetch({'rows': [{'keys': ['склад'], 'impressions': value}]})
        with self.assertRaises(q.QueriesError):
            self.fetch({'rows': [{'keys': ['a', 'b'], 'impressions': 3}]})

    def test_empty_phrase_and_zero_impressions_are_dropped(self):
        rows, _ = self.fetch({'rows': [{'keys': ['   '], 'impressions': 3},
                                       {'keys': ['склад'], 'impressions': 0}]})
        self.assertEqual(rows, [])

    def test_full_first_page_is_flagged_not_claimed_complete(self):
        rows = [{'keys': ['фраза'], 'impressions': 1}] * q.ROW_LIMIT
        self.assertTrue(self.fetch({'rows': rows})[1]['row_limit_reached'])
        with self.assertRaises(q.QueriesError):
            self.fetch({'rows': rows + rows[:1]})

    def test_missing_credentials_are_refused(self):
        with self.assertRaises(q.QueriesError):
            q.fetch(('', '', ''))

    def test_verified_token_reader_uses_one_fixed_property_and_bounded_rows(self):
        request = Mock(return_value={'rows': [{'keys': ['private phrase'], 'impressions': 2}]})
        with patch.dict(os.environ, {}, clear=True):
            rows, meta = q.fetch_with_token('short-lived-token', q.DOMAIN_PROPERTY, request=request,
                                            today=date(2026, 12, 10), row_limit=1)
        self.assertEqual(rows, [('private phrase', 2)])
        self.assertTrue(meta['row_limit_reached'])
        url, token, scheme, body = request.call_args.args
        self.assertEqual(url, q.query_url(q.DOMAIN_PROPERTY))
        self.assertEqual((token, scheme), ('short-lived-token', 'Bearer'))
        self.assertEqual(body, {'startDate': '2026-12-01', 'endDate': '2026-12-07',
                                'type': 'web', 'dataState': 'final',
                                'dimensions': ['query'], 'rowLimit': 1})

    def test_verified_token_reader_refuses_bad_inputs_and_oversized_response(self):
        request = Mock()
        for token, prop, limit in (('', q.DOMAIN_PROPERTY, 1), ('line\nbreak', q.DOMAIN_PROPERTY, 1),
                                   ('token', 'https://other.example/', 1),
                                   ('token', q.DOMAIN_PROPERTY, True), ('token', q.DOMAIN_PROPERTY, 0),
                                   ('token', q.DOMAIN_PROPERTY, 1001), ('token', q.DOMAIN_PROPERTY, '1')):
            with self.subTest(token=token, prop=prop, limit=limit), self.assertRaises(q.QueriesError):
                q.fetch_with_token(token, prop, request=request, row_limit=limit)
        request.assert_not_called()
        request.return_value = {'rows': [{'keys': ['one'], 'impressions': 1},
                                         {'keys': ['two'], 'impressions': 1}]}
        with self.assertRaises(q.QueriesError):
            q.fetch_with_token('token', q.DOMAIN_PROPERTY, request=request, row_limit=1)


class PrivateOutputTests(unittest.TestCase):
    def test_main_saves_queries_and_period_without_printing_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp, 'queries.csv')
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.dict(os.environ, ENV, clear=True), patch.object(q, 'OUT', str(output)), \
                    patch.object(q, 'fetch', return_value=([('private-phrase', 5)], META)), \
                    contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                self.assertEqual(q.main(), 0)
            self.assertNotIn('private-phrase', stdout.getvalue() + stderr.getvalue())
            self.assertNotIn('secret-token', stdout.getvalue() + stderr.getvalue())
            self.assertIn('private-phrase', output.read_text(encoding='utf-8'))
            self.assertEqual(demand_exports.read(data_path(output), expected_source='google')['rows'],
                             [['private-phrase', 5]])
            for path in (output, data_path(output)):
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_empty_success_and_failure_are_distinguishable_without_leaking(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp, 'queries.csv')
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.dict(os.environ, ENV, clear=True), patch.object(q, 'OUT', str(output)), \
                    patch.object(q, 'fetch', return_value=([], META)), \
                    contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                self.assertEqual(q.main(), 0)
            self.assertEqual(coverage.read_wordstat(output), [])
            self.assertEqual(demand_exports.read(data_path(output))['rows'], [])
            with patch.dict(os.environ, ENV, clear=True), patch.object(q, 'OUT', str(output)), \
                    patch.object(q, 'fetch', side_effect=RuntimeError('secret-token private-phrase')), \
                    contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                self.assertEqual(q.main(), 1)
            self.assertNotIn('private-phrase', stdout.getvalue() + stderr.getvalue())
            self.assertNotIn('secret-token', stdout.getvalue() + stderr.getvalue())
            self.assertTrue(data_path(output).is_file())

    def test_legacy_csv_remains_readable(self):
        rows = [('оборачиваемость запасов', 120), ('фрахт расчёт', 40)]
        with tempfile.TemporaryDirectory() as tmp:
            path = q.write(rows, Path(tmp, 'out.csv'))
            self.assertEqual(coverage.read_wordstat(path), rows)


if __name__ == '__main__':
    unittest.main()
