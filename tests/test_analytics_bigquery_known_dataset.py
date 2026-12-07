"""Synthetic tests only: no Google calls or real credentials."""
import contextlib
import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import analytics_bigquery_known_dataset as diagnostic

SYNTHETIC_TOKEN = 'synthetic-token-never-log'


def dataset(project=diagnostic.PROJECT, name=diagnostic.DATASET):
    return {'datasetReference': {'projectId': project, 'datasetId': name}}


def tables(*names, project=diagnostic.PROJECT, name=diagnostic.DATASET, next_page=None):
    payload = {'tables': [{'tableReference': {'projectId': project, 'datasetId': name, 'tableId': item}}
                          for item in names]}
    if next_page is not None:
        payload['nextPageToken'] = next_page
    return payload


def good_refresh(_credentials):
    return 'ok', SYNTHETIC_TOKEN


def dispatch_env():
    return {'GITHUB_REPOSITORY_ID': diagnostic.REPOSITORY_ID,
            'GITHUB_EVENT_NAME': 'workflow_dispatch',
            'GITHUB_REF': 'refs/heads/arena/example', 'GITHUB_RUN_ATTEMPT': '1',
            'SCM_BQ_READ_CLIENT_ID': 'synthetic-id',
            'SCM_BQ_READ_CLIENT_SECRET': 'synthetic-client-secret',
            'SCM_BQ_READ_REFRESH_TOKEN': 'synthetic-refresh-secret'}


class Response:
    def __init__(self, value):
        self.value = value
    def __enter__(self):
        return self
    def __exit__(self, *_args):
        pass
    def read(self, _limit):
        return self.value


class KnownDatasetTests(unittest.TestCase):
    def test_fixed_dataset_and_first_page_only(self):
        calls = []
        def request(url, token):
            calls.append((url, token))
            return ('ok', dataset()) if url == diagnostic.DATASET_URL else (
                'ok', tables('events_20260101', 'unrelated'))
        result = diagnostic.inspect(('id', 'secret', 'refresh'), refresh=good_refresh, request=request)
        self.assertEqual(result, {'oauth': 'ok', 'dataset': 'ok', 'event_tables': 'present_first_page'})
        self.assertEqual([url for url, _ in calls], [diagnostic.DATASET_URL, diagnostic.TABLES_URL])
        self.assertNotIn(SYNTHETIC_TOKEN, str(result))

    def test_absence_on_one_page_does_not_claim_complete_inventory(self):
        for table_response in (tables('other'), {}, {'tables': []}):
            with self.subTest(table_response=table_response):
                def request(url, _token):
                    return ('ok', dataset()) if url == diagnostic.DATASET_URL else ('ok', table_response)
                result = diagnostic.inspect((), refresh=good_refresh, request=request)
                self.assertEqual(result['event_tables'], 'not_seen_first_page')

    def test_oauth_failure_stops_before_resource_requests(self):
        request = mock.Mock()
        result = diagnostic.inspect((), refresh=lambda _: ('invalid_grant', None), request=request)
        self.assertEqual(result, {'oauth': 'invalid_grant', 'dataset': 'not_checked',
                                  'event_tables': 'not_checked'})
        request.assert_not_called()
        result = diagnostic.inspect((), refresh=lambda _: ('ok', ''), request=request)
        self.assertEqual(result['oauth'], 'invalid_response')
        request.assert_not_called()

    def test_denied_or_mismatched_dataset_never_lists_tables(self):
        for response, expected in [(( 'denied', None), 'denied'),
                                   (('ok', dataset(project='other-project')), 'invalid_response'),
                                   (('ok', dataset(name='other_dataset')), 'invalid_response')]:
            with self.subTest(expected=expected, response=response):
                request = mock.Mock(return_value=response)
                result = diagnostic.inspect((), refresh=good_refresh, request=request)
                self.assertEqual(result['dataset'], expected)
                self.assertEqual(result['event_tables'], 'not_checked')
                request.assert_called_once_with(diagnostic.DATASET_URL, SYNTHETIC_TOKEN)

    def test_rejects_unrequested_fields_without_outputting_them(self):
        full_response = {**dataset(), 'access': [{'userByEmail': 'private@example.invalid'}]}
        request = mock.Mock(return_value=('ok', full_response))
        result = diagnostic.inspect((), refresh=good_refresh, request=request)
        self.assertEqual(result['dataset'], 'invalid_response')
        self.assertNotIn('private@example.invalid', str(result))
        request.assert_called_once_with(diagnostic.DATASET_URL, SYNTHETIC_TOKEN)
        def list_with_unrequested_fields(url, _token):
            return ('ok', dataset()) if url == diagnostic.DATASET_URL else (
                'ok', tables('events_20260101', next_page='private-page-token'))
        result = diagnostic.inspect((), refresh=good_refresh, request=list_with_unrequested_fields)
        self.assertEqual(result['event_tables'], 'invalid_response')
        self.assertNotIn('private-page-token', str(result))

    def test_malformed_or_other_project_table_metadata_is_not_accepted(self):
        extra_field = tables('events_20260101')
        extra_field['tables'][0]['friendlyName'] = 'not-requested'
        for payload in [tables('events_20260101', project='wrong'), {'tables': [{}]},
                        {'tables': 'not-a-list'}, {'tables': [{}] * 101}, extra_field]:
            with self.subTest(payload=payload):
                def request(url, _token):
                    return ('ok', dataset()) if url == diagnostic.DATASET_URL else ('ok', payload)
                result = diagnostic.inspect((), refresh=good_refresh, request=request)
                self.assertEqual(result['dataset'], 'ok')
                self.assertEqual(result['event_tables'], 'invalid_response')

    def test_errors_are_bounded_and_no_provider_text_is_returned(self):
        def request(url, _token):
            if url == diagnostic.DATASET_URL:
                return 'ok', dataset()
            raise RuntimeError(SYNTHETIC_TOKEN)
        result = diagnostic.inspect((), refresh=good_refresh, request=request)
        self.assertEqual(result['event_tables'], 'unconfirmed')
        self.assertNotIn(SYNTHETIC_TOKEN, str(result))
        result = diagnostic.inspect((), refresh=lambda _: (SYNTHETIC_TOKEN, None))
        self.assertEqual(result['oauth'], 'unconfirmed')

    def test_transport_uses_fixed_get_and_never_places_token_in_url(self):
        calls = []
        def opener(req, timeout):
            calls.append((req, timeout))
            return Response(json.dumps(dataset()).encode())
        status, body = diagnostic._read_json(diagnostic.DATASET_URL, SYNTHETIC_TOKEN, opener=opener)
        self.assertEqual((status, body), ('ok', dataset()))
        req, timeout = calls[0]
        self.assertEqual(req.get_method(), 'GET')
        self.assertEqual(req.full_url, diagnostic.DATASET_URL)
        self.assertTrue(req.full_url.endswith(
            '?datasetView=METADATA&fields=datasetReference%28projectId%2CdatasetId%29'))
        self.assertNotIn(SYNTHETIC_TOKEN, req.full_url)
        self.assertEqual(req.get_header('Authorization'), 'Bearer ' + SYNTHETIC_TOKEN)
        self.assertEqual(timeout, 20)
        self.assertEqual(diagnostic._read_json(diagnostic.TABLES_URL, SYNTHETIC_TOKEN, opener=opener)[0], 'ok')
        self.assertEqual(calls[1][0].full_url, diagnostic.DATASET_BASE +
                         '/tables?maxResults=100&fields=tables%28tableReference%28projectId%2CdatasetId%2CtableId%29%29')
        self.assertEqual(diagnostic._read_json('https://example.invalid/', SYNTHETIC_TOKEN, opener=opener),
                         ('invalid_request', None))
        self.assertEqual(len(calls), 2)

    def test_transport_discards_error_bodies_and_oversized_response(self):
        def deny(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 403, SYNTHETIC_TOKEN, {},
                                         io.BytesIO(SYNTHETIC_TOKEN.encode()))
        self.assertEqual(diagnostic._read_json(diagnostic.DATASET_URL, SYNTHETIC_TOKEN, opener=deny),
                         ('denied', None))
        def oversized(_req, timeout):
            return Response(b'x' * (diagnostic.MAX_RESPONSE + 1))
        self.assertEqual(diagnostic._read_json(diagnostic.DATASET_URL, SYNTHETIC_TOKEN, opener=oversized),
                         ('invalid_response', None))

    def test_manual_dispatch_guard_stops_before_inspecting_credentials(self):
        for key, value in [('GITHUB_REPOSITORY_ID', '0'), ('GITHUB_EVENT_NAME', 'push'),
                           ('GITHUB_REF', 'refs/pull/1/merge'), ('GITHUB_RUN_ATTEMPT', '2')]:
            with self.subTest(key=key), mock.patch.object(diagnostic, 'inspect') as inspect, \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(diagnostic.main({**dispatch_env(), key: value}), 1)
                inspect.assert_not_called()

    def test_output_is_fixed_and_success_requires_both_metadata_requests(self):
        state = {'oauth': 'ok', 'dataset': 'ok', 'event_tables': 'present_first_page'}
        with mock.patch.object(diagnostic, 'inspect', return_value=state) as inspect, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(diagnostic.main(dispatch_env()), 0)
        inspect.assert_called_once_with(('synthetic-id', 'synthetic-client-secret', 'synthetic-refresh-secret'))
        self.assertIn('ga4_link_unverified; no_sql; no_table_rows', output.getvalue())
        self.assertNotIn('synthetic-', output.getvalue())
        with mock.patch.object(diagnostic, 'inspect', return_value={**state, 'event_tables': 'denied'}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(diagnostic.main(dispatch_env()), 1)
        with mock.patch.object(diagnostic, 'inspect', return_value={**state, 'oauth': 'unconfirmed'}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(diagnostic.main(dispatch_env()), 1)
        with mock.patch.object(diagnostic, 'inspect', return_value={**state, 'event_tables': SYNTHETIC_TOKEN}), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(diagnostic.main(dispatch_env()), 1)
        self.assertNotIn(SYNTHETIC_TOKEN, output.getvalue())

    def test_workflow_mode_is_explicit_and_does_not_expose_ga4_credentials(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / '.github/workflows/analytics-bigquery-tables-probe.yml').read_text(encoding='utf-8')
        linked, known = workflow.split('  known-dataset:', 1)
        self.assertIn('known_dataset_only:', linked)
        self.assertIn('default: false', linked)
        self.assertIn('if: inputs.known_dataset_only != true', linked)
        self.assertIn('inputs.known_dataset_only == true', known)
        self.assertIn("github.event_name == 'workflow_dispatch'", known)
        self.assertIn("github.run_attempt == '1'", known)
        self.assertIn('SCM_BQ_READ_REFRESH_TOKEN', known)
        self.assertNotIn('SCM_GA4_', known)
        self.assertNotIn('schedule:', workflow)


if __name__ == '__main__':
    unittest.main()
