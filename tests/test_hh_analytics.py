import importlib.util
import contextlib
import io
import os
import json
from pathlib import Path
import tempfile
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('hh_analytics', ROOT / 'scripts/hh_analytics.py')
hh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hh)


class HHAnalyticsTests(unittest.TestCase):
    def test_only_ruble_salaries_are_used_in_regional_and_overall_stats(self):
        vacancies = [
            {'id': '1', 'area': {'name': 'Сургут'}, 'salary': {'from': 100000, 'currency': 'RUR'}},
            {'id': '2', 'area': {'name': 'Сургут'}, 'salary': {'from': 1000, 'currency': 'USD'}},
        ]
        with patch.object(hh, 'fetch_hh_data', return_value=vacancies):
            result = hh.collect_analytics(['склад'], 'test.json')
        self.assertEqual(result['total_vacancies'], 2)
        self.assertEqual(result['salary_stats']['avg'], 100000)
        self.assertEqual(result['salary_sample_size'], 1)
        self.assertEqual(result['source'], 'hh.ru API')
        self.assertEqual(result['schema_version'], 1)
        self.assertEqual(result['avg_salary_by_region']['Сургут'], 100000)

    def test_missing_salary_is_not_zero_and_skills_do_not_overwrite_metadata(self):
        vacancies = [{'id': '1', 'key_skills': [{'name': 'total_vacancies'}], 'salary': None}]
        with patch.object(hh, 'fetch_hh_data', return_value=vacancies):
            result = hh.collect_analytics(['склад'], 'test.json')
        self.assertEqual(result['total_vacancies'], 1)
        self.assertEqual(result['salary_sample_size'], 0)
        self.assertIsNone(result['salary_stats']['avg'])
        self.assertEqual(result['top_skills'], [{'skill': 'total_vacancies', 'count': 1}])
        self.assertEqual(result['experience_distribution']['no_experience'], 0)

    def test_new_salary_range_uses_monthly_amounts_only(self):
        vacancies = [
            {'id': '1', 'salary_range': {'from': 90000, 'currency': 'RUR', 'mode': {'id': 'MONTH'}}},
            {'id': '2', 'salary_range': {'from': 1000, 'currency': 'RUR', 'mode': {'id': 'HOUR'}}, 'salary': {'from': 1000, 'currency': 'RUR'}},
            {'id': '3', 'salary_range': {'from': 2000, 'currency': 'RUR', 'mode': None}},
            {'id': '4', 'salary': {'from': 110000, 'currency': 'RUR'}},
        ]
        with patch.object(hh, 'fetch_hh_data', return_value=vacancies):
            result = hh.collect_analytics(['склад'], 'test.json')
        self.assertEqual(result['salary_sample_size'], 2)
        self.assertEqual(result['salary_stats']['avg'], 100000)

    def test_experience_ids_from_hh_are_mapped(self):
        vacancies = [{'id': str(i), 'experience': {'id': exp}} for i, exp in enumerate(
            ['noExperience', 'between1And3', 'between3And6', 'moreThan6', 'unknown'])]
        with patch.object(hh, 'fetch_hh_data', return_value=vacancies):
            result = hh.collect_analytics(['склад'], 'test.json')
        self.assertEqual(list(result['experience_distribution'].values()), [1, 1, 1, 1])

    def test_empty_or_failed_collection_does_not_return_a_successful_result(self):
        with patch.object(hh, 'fetch_hh_data', return_value=[]):
            with self.assertRaises(RuntimeError):
                hh.collect_analytics(['склад'], 'test.json')
        with patch.object(hh, 'fetch_hh_data', side_effect=RuntimeError('network')):
            with self.assertRaises(RuntimeError):
                hh.collect_analytics(['склад'], 'test.json')

    def test_pagination_stops_at_reported_last_page_and_rejects_partial_results(self):
        def collect(pages):
            calls = []
            class Connection:
                def __init__(self, host, timeout): self.host = host
                def request(self, method, path, headers): calls.append((self.host, method, path, headers))
                def getresponse(self):
                    payload = json.dumps(pages[len(calls)-1]).encode()
                    return types.SimpleNamespace(status=200, read=lambda limit: payload)
                def close(self): pass
            with patch.dict(os.environ, {'HH_APP_ACCESS_TOKEN': 'TOKEN'}), patch.object(hh.http.client, 'HTTPSConnection', Connection), patch.object(hh.time, 'sleep'):
                result = hh.fetch_hh_data('склад')
            self.assertTrue(all(c[0] == 'api.hh.ru' and c[1] == 'GET' and c[3]['Authorization'] == 'Bearer TOKEN' for c in calls))
            self.assertTrue(all('TOKEN' not in c[2] for c in calls))
            return len(calls), result
        calls, result = collect([{'pages': 2, 'items': [{'id': '1'}]}, {'pages': 2, 'items': [{'id': '2'}]}])
        self.assertEqual((calls, len(result)), (2, 2))
        with self.assertRaises(RuntimeError):
            collect([{'pages': 2, 'items': [{'id': '1'}]}, {'pages': 2, 'items': []}])

    def test_missing_token_blocks_requests(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(hh.http.client, 'HTTPSConnection') as connection:
            with self.assertRaises(hh.HHCollectionError): hh.fetch_hh_data('склад')
            connection.assert_not_called()

    def test_redirect_is_not_followed(self):
        class Conn:
            def __init__(self, *args, **kwargs): pass
            def request(self, *args, **kwargs): pass
            def getresponse(self): return types.SimpleNamespace(status=302, read=lambda limit: b'')
            def close(self): pass
        with patch.dict(os.environ, {'HH_APP_ACCESS_TOKEN':'TOKEN'}), patch.object(hh.http.client, 'HTTPSConnection', Conn):
            with self.assertRaises(hh.HHCollectionError) as e: hh.fetch_hh_data('склад')
        self.assertEqual(e.exception.status, 302)

    def test_failure_annotation_is_bounded_and_never_includes_raw_exceptions(self):
        failure = hh.HHCollectionError('http_error', page=2, status=403)
        self.assertEqual(hh.failure_annotation(failure), '::error title=HH analytics::reason=http_error page=2 http=403')
        self.assertEqual(hh.failure_annotation(RuntimeError('secret\n::error::unsafe')), '::error title=HH analytics::reason=other_error')
        with patch.object(hh, 'main', side_effect=failure), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(hh.cli(), 1)
        self.assertIn('reason=http_error page=2 http=403', out.getvalue())
        self.assertNotIn('secret', out.getvalue())

    def test_api_error_classification_is_allowlisted_and_never_exposes_body(self):
        def response(body): return types.SimpleNamespace(body=lambda: body)
        for error in ('captcha_required', 'bad_authorization', 'token_expired', 'api_access_payment'):
            payload = json.dumps({'errors': [{'type': error, 'value': 'secret', 'captcha_url': 'https://secret.invalid'}]}).encode()
            category = hh.classify_api_error(response(payload))
            self.assertEqual(category, error)
            annotation = hh.failure_annotation(hh.HHCollectionError('http_error', 1, 403, category))
            self.assertIn('api_error=' + error, annotation)
            self.assertNotIn('secret', annotation)
        for body in (b'not json', b'{"errors":[{"type":"secret"}]}', b'[]', b'x' * 16385):
            self.assertIsNone(hh.classify_api_error(response(body)))
        self.assertNotIn('secret', hh.failure_annotation(hh.HHCollectionError('http_error', 1, 403, 'secret')))
        self.assertIsNone(hh.classify_api_error(types.SimpleNamespace(body=lambda: 1 / 0)))

    def test_diagnostic_mode_does_not_write_data_even_if_collection_succeeds(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); (root/'data').mkdir()
            for name in ('hh_warehouse.json','hh_transport.json'):
                (root/'data'/name).write_text('old',encoding='utf8')
            old=os.getcwd()
            try:
                os.chdir(root)
                with patch.dict(os.environ, {'HH_DIAGNOSTIC_ONLY':'1'}), patch.object(hh,'collect_analytics',return_value={'total_vacancies':1, 'salary_sample_size':0, 'salary_stats':{'avg':None}, 'updated_at':'2026-12-01T00:00:00Z', 'date_from':'2026-11-01', 'queries':['склад']}):
                    hh.main()
                self.assertEqual((root/'data'/'hh_warehouse.json').read_text(),'old')
                self.assertEqual((root/'data'/'hh_transport.json').read_text(),'old')
                self.assertEqual(sorted(p.name for p in (root/'data').iterdir()), ['hh_transport.json','hh_warehouse.json'])
            finally:
                os.chdir(old)

    def test_http_failure_is_reported_without_response_body_or_partial_success(self):
        class Conn:
            def __init__(self, *args, **kwargs): pass
            def request(self, *args, **kwargs): pass
            def getresponse(self): return types.SimpleNamespace(status=403, read=lambda limit: b'{"errors":[{"type":"captcha_required","captcha_url":"secret"}]}')
            def close(self): pass
        with patch.dict(os.environ, {'HH_APP_ACCESS_TOKEN':'TOKEN'}), patch.object(hh.http.client, 'HTTPSConnection', Conn):
            with self.assertRaises(hh.HHCollectionError) as caught: hh.fetch_hh_data('склад')
        self.assertEqual(hh.failure_annotation(caught.exception), '::error title=HH analytics::reason=http_error page=1 http=403 api_error=captcha_required')

    def test_workflow_restricts_writes_to_main_and_non_main_is_diagnostic(self):
        workflow=(ROOT/'.github/workflows/hh_analytics.yml').read_text(encoding='utf-8')
        self.assertIn("HH_DIAGNOSTIC_ONLY: ${{ github.ref != 'refs/heads/main' && !(github.event_name == 'workflow_dispatch' && inputs.capture_to_branch == true) && '1' || '0' }}",workflow)
        self.assertIn("if: github.ref == 'refs/heads/main'",workflow)
        self.assertIn("0 21 * * 6", workflow)
        self.assertIn('publication_pr.py --kind hh', workflow)
        self.assertIn("github.event_name == 'workflow_dispatch' && inputs.capture_to_branch == true",workflow)
        self.assertIn('git push origin "HEAD:refs/heads/$GITHUB_REF_NAME"', workflow)
        self.assertIn("format('hh-diagnostic-{0}', github.ref)",workflow)

    def test_history_records_verified_aggregates_and_preserves_existing_series(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / 'history.json')
            def output(t, n):
                return {'updated_at':t, 'date_from':'2026-11-01', 'queries':['склад'], 'total_vacancies':n,
                        'salary_sample_size':1, 'salary_stats':{'avg':100}, 'secret_detail':'not retained'}
            outputs = {'hh_warehouse.json':output('2026-12-01T00:00:00+00:00', 2), 'hh_transport.json':output('2026-12-01T00:00:00+00:00', 3)}
            history = hh.update_history(outputs, path)
            Path(path).write_text(json.dumps(history))
            outputs['hh_warehouse.json'] = output('2026-12-08T00:00:00+00:00', 4)
            history = hh.update_history(outputs, path)
            self.assertEqual(len(history['series']['warehouse']), 2)
            self.assertEqual(len(history['series']['transport']), 1)
            self.assertNotIn('secret_detail', history['series']['warehouse'][0])
            Path(path).write_text('{}')
            with self.assertRaises(hh.HHCollectionError): hh.update_history(outputs, path)

    def test_second_collection_failure_preserves_existing_files(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / 'data'
            data.mkdir()
            (data / 'hh_warehouse.json').write_text('old warehouse')
            (data / 'hh_transport.json').write_text('old transport')
            import os
            old = os.getcwd()
            try:
                os.chdir(directory)
                with patch.object(hh, 'collect_analytics', side_effect=[{'total_vacancies': 1}, RuntimeError('failed')]):
                    with self.assertRaises(RuntimeError):
                        hh.main()
                self.assertEqual((data / 'hh_warehouse.json').read_text(), 'old warehouse')
                self.assertEqual((data / 'hh_transport.json').read_text(), 'old transport')
            finally:
                os.chdir(old)


if __name__ == '__main__':
    unittest.main()
