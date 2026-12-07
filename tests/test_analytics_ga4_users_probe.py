"""Synthetic tests for the GA4 binding count; no network or real credentials."""
import io
import json
import sys
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import analytics_ga4_users_probe as probe

PROPERTY = 'properties/123'
TOKEN = 'synthetic-token-never-log'


class Response:
    def __init__(self, data):
        self.data = data
    def __enter__(self):
        return self
    def __exit__(self, *_args):
        pass
    def read(self, _limit):
        return self.data


def info(*_args, **_kwargs):
    return {'property': PROPERTY, 'domain_matches': True}


def call(opener, *, find=info):
    return probe.probe(['admin'] * 3, ['users'] * 3, find=find,
                       refresh=lambda *_args: TOKEN, opener=opener)


def binding(suffix='42', prop=PROPERTY):
    return {'name': prop + '/accessBindings/' + suffix}


class TestUsersProbe(unittest.TestCase):
    def test_no_user_credentials_no_request(self):
        self.assertEqual(probe.probe(['a'] * 3, [''] * 3), ('not_configured', None))

    def test_read_only_count_requests_only_names_and_pagination(self):
        calls = []
        def opener(req, timeout):
            calls.append((req, timeout))
            return Response(json.dumps({'accessBindings': [binding()]}).encode())
        result = call(opener)
        self.assertEqual(result, ('property_list_accessible', 1))
        req, timeout = calls[0]
        url = urllib.parse.urlparse(req.full_url)
        self.assertEqual((url.scheme, url.netloc, url.path),
                         ('https', 'analyticsadmin.googleapis.com',
                          '/v1alpha/properties/123/accessBindings'))
        self.assertEqual(urllib.parse.parse_qs(url.query),
                         {'pageSize': ['100'], 'fields': ['accessBindings(name),nextPageToken']})
        self.assertEqual(req.get_method(), 'GET')
        self.assertEqual(req.get_header('Authorization'), 'Bearer ' + TOKEN)
        self.assertEqual(timeout, 20)
        self.assertNotIn(TOKEN, req.full_url)
        self.assertNotIn('42', str(result))
        self.assertNotIn(TOKEN, str(result))

    def test_pagination_uses_same_field_mask_and_returns_only_total(self):
        calls = []
        responses = iter(({'accessBindings': [binding('first')], 'nextPageToken': 'opaque-private'},
                          {'accessBindings': [binding('second'), binding('third')]}))
        def opener(req, timeout):
            calls.append(req.full_url)
            return Response(json.dumps(next(responses)).encode())
        result = call(opener)
        self.assertEqual(result, ('property_list_accessible', 3))
        first = urllib.parse.parse_qs(urllib.parse.urlparse(calls[0]).query)
        second = urllib.parse.parse_qs(urllib.parse.urlparse(calls[1]).query)
        self.assertNotIn('pageToken', first)
        self.assertEqual(second['pageToken'], ['opaque-private'])
        self.assertEqual(first['fields'], second['fields'])
        self.assertNotIn('opaque-private', str(result))
        self.assertNotIn('first', str(result))

    def test_empty_success_is_a_zero_count(self):
        for value in ({}, {'accessBindings': []}):
            with self.subTest(value=value):
                self.assertEqual(call(lambda *_a, **_k: Response(json.dumps(value).encode())),
                                 ('property_list_accessible', 0))

    def test_unrequested_fields_are_rejected_without_exposing_values(self):
        bad_payloads = (
            {'accessBindings': [{'name': binding()['name'], 'user': 'private@example.invalid'}]},
            {'accessBindings': [{'name': binding()['name'], 'roles': ['predefinedRoles/admin']}]},
            {'accessBindings': [binding()], 'unexpected': 'private-value'},
            {'accessBindings': [binding(prop='properties/999')]},
            {'accessBindings': [{}]},
            {'accessBindings': [{'name': PROPERTY + '/accessBindings/'}]},
            {'accessBindings': [{'name': PROPERTY + '/accessBindings/a/b'}]},
            {'accessBindings': [binding('x' * probe.MAX_BINDING_NAME)]},
            {'accessBindings': [binding()] * 101},
            {'accessBindings': 'not-a-list'},
            {'nextPageToken': None},
        )
        for payload in bad_payloads:
            with self.subTest(payload=str(payload)[:70]):
                with self.assertRaises(ValueError) as error:
                    call(lambda *_a, **_k: Response(json.dumps(payload).encode()))
                self.assertNotIn('private@example.invalid', str(error.exception))
                self.assertNotIn('private-value', str(error.exception))

    def test_duplicate_keys_and_oversized_response_are_rejected(self):
        for raw in (b'{"accessBindings":[],"accessBindings":[]}',
                    b'{"accessBindings":[{"name":"one","name":"two"}]}',
                    b'x' * (probe.MAX_RESPONSE + 1)):
            with self.subTest(raw=raw[:80]), self.assertRaises(ValueError):
                call(lambda *_a, **_k: Response(raw))

    def test_repeated_page_token_and_page_limit_fail_closed(self):
        same = json.dumps({'accessBindings': [binding()], 'nextPageToken': 'same'}).encode()
        with self.assertRaisesRegex(ValueError, 'pagination'):
            call(lambda *_a, **_k: Response(same))
        pages = iter(range(11))
        def opener(_req, timeout):
            return Response(json.dumps({'nextPageToken': str(next(pages))}).encode())
        with self.assertRaisesRegex(ValueError, 'pagination limit'):
            call(opener)

    def test_403_classified_without_provider_body(self):
        def deny(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 403, TOKEN, {}, io.BytesIO(TOKEN.encode()))
        self.assertEqual(call(deny), ('denied_scope_or_role', None))

    def test_identity_mismatch_blocks_users_refresh(self):
        refresh = mock.Mock()
        with self.assertRaisesRegex(ValueError, 'identity'):
            probe.probe(['a'] * 3, ['b'] * 3, find=lambda *_a, **_k: {
                'property': PROPERTY, 'domain_matches': False}, refresh=refresh)
        refresh.assert_not_called()

    def test_workflow_guard(self):
        for env in ({'GITHUB_EVENT_NAME': 'schedule'},
                    {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/other',
                     'GITHUB_REPOSITORY_ID': '1102759388'},
                    {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/main',
                     'GITHUB_REPOSITORY_ID': '0'}):
            with self.subTest(env=env), mock.patch.dict('os.environ', env, clear=True), \
                    mock.patch.object(probe, 'probe') as check:
                self.assertEqual(probe.main(), 1)
                check.assert_not_called()


if __name__ == '__main__':
    unittest.main()
