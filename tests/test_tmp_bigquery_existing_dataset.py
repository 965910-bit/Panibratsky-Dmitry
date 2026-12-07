"""Synthetic tests; no Google requests or real credentials."""
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tmp_bigquery_existing_dataset as probe

PRIVATE = 'synthetic-token-never-output'


def dataset():
    return {'datasetReference': {'projectId': probe.PROJECT, 'datasetId': probe.DATASET}}


def tables(name='events_20260101'):
    return {'tables': [{'tableReference': {'projectId': probe.PROJECT,
                                           'datasetId': probe.DATASET, 'tableId': name}}]}


def fake_refresh(_):
    return 'ok', PRIVATE


class DatasetTest(unittest.TestCase):
    def test_only_fixed_gets_and_event_existence(self):
        calls = []
        def request(url, token):
            calls.append((url, token))
            return ('ok', dataset()) if url == probe.BASE else ('ok', tables())
        result = probe.probe(('id', 'secret', 'refresh'), refresh=fake_refresh, request=request)
        self.assertEqual(result, {'oauth': 'ok', 'dataset': 'ok', 'event_tables': 'present_first_page'})
        self.assertEqual([call[0] for call in calls], [probe.BASE, probe.TABLES])
        self.assertNotIn(PRIVATE, str(result))

    def test_denial_stops_before_listing_and_invalid_reference_stops(self):
        for status, payload, expected in [('denied', None, 'denied'), ('ok', {}, 'invalid_response')]:
            with self.subTest(status=status), mock.patch.object(probe, 'read') as unused:
                calls = []
                def request(url, token):
                    calls.append(url)
                    return status, payload
                result = probe.probe((), refresh=fake_refresh, request=request)
                self.assertEqual(result['dataset'], expected)
                self.assertEqual(result['event_tables'], 'not_checked')
                self.assertEqual(calls, [probe.BASE])
                unused.assert_not_called()

    def test_first_page_is_not_a_complete_table_inventory(self):
        def request(url, token):
            return ('ok', dataset()) if url == probe.BASE else ('ok', tables('not_events'))
        self.assertEqual(probe.probe((), refresh=fake_refresh, request=request)['event_tables'],
                         'not_seen_first_page')

    def test_arbitrary_error_or_response_is_not_printed(self):
        def request(url, token):
            raise RuntimeError(PRIVATE)
        self.assertNotIn(PRIVATE, str(probe.probe((), refresh=fake_refresh, request=request)))
        def bad_refresh(_):
            return PRIVATE, PRIVATE
        self.assertEqual(probe.probe((), refresh=bad_refresh)['oauth'], 'unconfirmed')

    def test_other_run_blocked_before_google(self):
        values = {'GITHUB_REPOSITORY_ID': probe.REPOSITORY_ID, 'GITHUB_REF': probe.BRANCH,
                  'GITHUB_EVENT_NAME': 'push', 'GITHUB_RUN_ATTEMPT': '1'}
        for key, value in [('GITHUB_REPOSITORY_ID', '0'), ('GITHUB_REF', 'refs/heads/main'),
                           ('GITHUB_EVENT_NAME', 'workflow_dispatch'), ('GITHUB_RUN_ATTEMPT', '2')]:
            with self.subTest(key=key), mock.patch.object(probe, 'probe') as run, \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(probe.main({**values, key: value}), 1)
                run.assert_not_called()

    def test_request_rejects_any_other_url(self):
        opener = mock.Mock()
        self.assertEqual(probe.read('https://example.invalid/', PRIVATE, opener=opener),
                         ('invalid_request', None))
        opener.assert_not_called()


if __name__ == '__main__':
    unittest.main()
