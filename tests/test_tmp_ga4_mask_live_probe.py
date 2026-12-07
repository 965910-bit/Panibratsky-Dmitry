"""Synthetic tests for the one-off GA4 field-mask check; no live network."""
import contextlib
import io
import json
import sys
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tmp_ga4_mask_live_probe as temporary

TOKEN = 'fake-token-not-for-output'
CREDS = ('fake-id', 'fake-secret', 'fake-refresh')


class Response:
    def __init__(self, data):
        self.data = data
    def __enter__(self):
        return self
    def __exit__(self, *_args):
        pass
    def read(self, _limit):
        return self.data


def env():
    return {'GITHUB_REPOSITORY_ID': temporary.REPOSITORY_ID,
            'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': temporary.REF,
            'GITHUB_RUN_ATTEMPT': '1', 'SCM_GA4_USERS_CLIENT_ID': CREDS[0],
            'SCM_GA4_USERS_CLIENT_SECRET': CREDS[1], 'SCM_GA4_USERS_REFRESH_TOKEN': CREDS[2]}


def test_call(open_request, refresh=lambda _creds: ('ok', TOKEN)):
    return temporary.check(CREDS, refresh=refresh, api_open=open_request)


class TemporaryMaskTests(unittest.TestCase):
    def test_real_probe_first_page_mask_and_name_validation(self):
        requests = []
        def open_request(request, timeout):
            requests.append((request, timeout))
            return Response(json.dumps({'accessBindings': [
                {'name': temporary.PROPERTY + '/accessBindings/private-id'}]}).encode())
        result = test_call(open_request)
        self.assertEqual(result, ('ok', 'complete_first_page', 'present'))
        self.assertEqual(len(requests), 1)
        req, timeout = requests[0]
        url = urllib.parse.urlsplit(req.full_url)
        self.assertEqual((req.get_method(), url.scheme, url.netloc, url.path),
                         ('GET', 'https', 'analyticsadmin.googleapis.com', temporary.PATH))
        self.assertEqual(urllib.parse.parse_qs(url.query),
                         {'pageSize': ['100'], 'fields': ['accessBindings(name),nextPageToken']})
        self.assertEqual(req.get_header('Authorization'), 'Bearer ' + TOKEN)
        self.assertEqual(timeout, 20)
        self.assertNotIn(TOKEN, req.full_url)
        self.assertNotIn('private-id', str(result))

    def test_empty_page_is_not_misrepresented(self):
        self.assertEqual(test_call(lambda *_a, **_k: Response(b'{}')),
                         ('ok', 'complete_first_page', 'none_on_page'))

    def test_continuation_never_requests_a_second_page(self):
        calls = []
        def open_request(req, timeout):
            calls.append(req)
            return Response(b'{"nextPageToken":"private-pagination-marker"}')
        self.assertEqual(test_call(open_request), ('ok', 'continuation_blocked', 'unconfirmed'))
        self.assertEqual(len(calls), 1)

    def test_rejects_unrequested_data_duplicate_fields_and_bad_names(self):
        for raw in (b'{"accessBindings":[{"name":"bad","user":"fake@example.invalid"}]}',
                    b'{"accessBindings":[],"accessBindings":[]}',
                    b'{"accessBindings":[{"name":"properties/999/accessBindings/1"}]}',
                    b'x' * (temporary.analytics_ga4_users_probe.MAX_RESPONSE + 1)):
            with self.subTest(raw=raw[:70]):
                result = test_call(lambda *_a, **_k: Response(raw))
                self.assertEqual(result, ('ok', 'invalid_or_unconfirmed', 'unconfirmed'))
                self.assertNotIn('fake@example.invalid', str(result))

    def test_http_error_is_fixed_and_never_reads_provider_body(self):
        def deny(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 403, TOKEN, {}, io.BytesIO(TOKEN.encode()))
        self.assertEqual(test_call(deny), ('ok', 'denied_scope_or_role', 'unconfirmed'))

    def test_refresh_failure_does_not_contact_the_resource(self):
        open_request = mock.Mock()
        self.assertEqual(test_call(open_request, lambda _c: ('invalid_grant', None)),
                         ('invalid_grant', 'not_checked', 'unconfirmed'))
        self.assertEqual(test_call(open_request, lambda _c: ('ok', '')),
                         ('invalid_response', 'not_checked', 'unconfirmed'))
        open_request.assert_not_called()

    def test_unexpected_request_never_reaches_the_network(self):
        open_request = mock.Mock()
        def changed_probe(*_args, opener, **_kwargs):
            request = urllib.request.Request('https://unexpected.invalid/path')
            return opener(request, timeout=20)
        with mock.patch.object(temporary.analytics_ga4_users_probe, 'probe', side_effect=changed_probe):
            self.assertEqual(test_call(open_request), ('ok', 'invalid_or_unconfirmed', 'unconfirmed'))
        open_request.assert_not_called()

    def test_guard_blocks_unintended_event_repository_ref_and_rerun(self):
        for key, value in (('GITHUB_REPOSITORY_ID', '0'), ('GITHUB_EVENT_NAME', 'push'),
                           ('GITHUB_REF', 'refs/heads/main'), ('GITHUB_RUN_ATTEMPT', '2')):
            with self.subTest(key=key), mock.patch.object(temporary, 'check') as check, \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(temporary.main({**env(), key: value}), 1)
                check.assert_not_called()

    def test_fixed_output_has_no_token_or_binding_name(self):
        with mock.patch.object(temporary, 'check', return_value=(TOKEN, TOKEN, TOKEN)), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(temporary.main(env()), 1)
        self.assertNotIn(TOKEN, out.getvalue())
        with mock.patch.object(temporary, 'check', return_value=('ok', 'complete_first_page', 'present')) as check, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(temporary.main(env()), 0)
        check.assert_called_once_with(CREDS)
        self.assertIn('site_link_unverified', out.getvalue())
        self.assertIn('no_emails_or_roles_requested', out.getvalue())
        self.assertNotIn('fake-', out.getvalue())

    def test_workflow_is_explicit_and_uses_only_existing_user_credentials(self):
        path = Path(__file__).resolve().parents[1] / '.github/workflows/analytics-ga4-users-probe.yml'
        workflow = path.read_text()
        ordinary, oneoff = workflow.split('  temporary-mask-check:', 1)
        self.assertIn('temporary_mask_probe:', ordinary)
        self.assertIn('default: false', ordinary)
        self.assertIn('inputs.temporary_mask_probe != true', ordinary)
        self.assertIn('inputs.temporary_mask_probe == true', oneoff)
        self.assertIn('SCM_GA4_USERS_REFRESH_TOKEN', oneoff)
        self.assertNotIn('SCM_GA4_CLIENT_', oneoff)
        self.assertNotIn('upload-artifact', workflow)
        self.assertNotIn('schedule:', workflow)


if __name__ == '__main__':
    unittest.main()
