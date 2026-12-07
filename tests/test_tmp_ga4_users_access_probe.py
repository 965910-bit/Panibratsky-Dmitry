"""One-off synthetic tests; never calls Google or uses real credentials."""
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
import tmp_ga4_users_access_probe as probe

TOKEN = 'synthetic-token-never-log'


class Response:
    def __init__(self, body):
        self.body = body
    def __enter__(self):
        return self
    def __exit__(self, *_args):
        pass
    def read(self, _limit):
        return self.body


def dispatch_env():
    return {'GITHUB_REPOSITORY_ID': probe.REPOSITORY_ID,
            'GITHUB_EVENT_NAME': 'workflow_dispatch',
            'GITHUB_REF': 'refs/heads/arena/example', 'GITHUB_RUN_ATTEMPT': '1',
            'SCM_GA4_USERS_CLIENT_ID': 'synthetic-id',
            'SCM_GA4_USERS_CLIENT_SECRET': 'synthetic-client-secret',
            'SCM_GA4_USERS_REFRESH_TOKEN': 'synthetic-refresh-secret'}


class UsersAccessProbeTests(unittest.TestCase):
    def test_one_fixed_get_requests_only_pagination_field(self):
        requests = []
        def opener(req, timeout):
            requests.append((req, timeout))
            return Response(json.dumps({'nextPageToken': 'private-marker'}).encode())
        self.assertEqual(probe.read_one_page(TOKEN, opener=opener), 'ok')
        req, timeout = requests[0]
        url = urllib.parse.urlparse(req.full_url)
        self.assertEqual((url.scheme, url.netloc, url.path),
                         ('https', 'analyticsadmin.googleapis.com',
                          '/v1alpha/properties/531336422/accessBindings'))
        self.assertEqual(urllib.parse.parse_qs(url.query),
                         {'pageSize': ['1'], 'fields': ['nextPageToken']})
        self.assertEqual(req.get_method(), 'GET')
        self.assertNotIn(TOKEN, req.full_url)
        self.assertEqual(req.get_header('Authorization'), 'Bearer ' + TOKEN)
        self.assertEqual(timeout, 20)
        self.assertEqual(len(requests), 1)

    def test_empty_valid_response_is_not_a_binding_count(self):
        self.assertEqual(probe.read_one_page(TOKEN, opener=lambda *_a, **_k: Response(b'{}')), 'ok')
        self.assertEqual(probe.read_one_page(TOKEN, opener=lambda *_a, **_k:
                         Response(b'{"nextPageToken":""}')), 'ok')

    def test_unrequested_personal_data_and_invalid_payloads_are_rejected(self):
        for raw in (b'{"accessBindings":[{"user":"synthetic@example.invalid"}]}',
                    b'{"nextPageToken":123}', b'{"nextPageToken":"one","nextPageToken":"two"}',
                    b'[]', b'invalid', b'x' * (probe.MAX_RESPONSE + 1),
                    json.dumps({'nextPageToken': 'x' * (probe.MAX_PAGE_TOKEN + 1)}).encode()):
            with self.subTest(raw=raw[:30]):
                status = probe.read_one_page(TOKEN, opener=lambda *_a, **_k: Response(raw))
                self.assertEqual(status, 'invalid_response')
                self.assertNotIn('synthetic', status)

    def test_http_errors_do_not_read_or_return_provider_body(self):
        for code, expected in ((401, 'unauthorized'), (403, 'denied_scope_or_role'),
                               (404, 'not_found_or_hidden'), (429, 'rate_limited'),
                               (500, 'http_other')):
            with self.subTest(code=code):
                def opener(req, timeout):
                    raise urllib.error.HTTPError(req.full_url, code, TOKEN, {}, io.BytesIO(TOKEN.encode()))
                self.assertEqual(probe.read_one_page(TOKEN, opener=opener), expected)

    def test_refresh_failure_never_calls_resource(self):
        read = mock.Mock()
        self.assertEqual(probe.inspect((), refresh=lambda _: ('invalid_grant', None), read=read),
                         {'oauth': 'invalid_grant', 'list_access': 'not_checked'})
        read.assert_not_called()
        self.assertEqual(probe.inspect((), refresh=lambda _: ('ok', ''), read=read)['oauth'],
                         'invalid_response')
        read.assert_not_called()

    def test_untrusted_values_are_not_returned(self):
        self.assertEqual(probe.inspect((), refresh=lambda _: (TOKEN, None))['oauth'], 'unconfirmed')
        state = probe.inspect((), refresh=lambda _: ('ok', TOKEN), read=lambda _: TOKEN)
        self.assertEqual(state, {'oauth': 'ok', 'list_access': 'unconfirmed'})
        self.assertNotIn(TOKEN, str(state))
        def broken(_token):
            raise RuntimeError(TOKEN)
        state = probe.inspect((), refresh=lambda _: ('ok', TOKEN), read=broken)
        self.assertNotIn(TOKEN, str(state))

    def test_guard_blocks_nonmanual_wrong_repo_ref_or_attempt(self):
        for key, value in (('GITHUB_REPOSITORY_ID', '0'), ('GITHUB_EVENT_NAME', 'push'),
                           ('GITHUB_REF', 'refs/pull/1/merge'), ('GITHUB_RUN_ATTEMPT', '2')):
            with self.subTest(key=key), mock.patch.object(probe, 'inspect') as inspect, \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(probe.main({**dispatch_env(), key: value}), 1)
                inspect.assert_not_called()

    def test_fixed_output_and_existing_users_credentials_only(self):
        with mock.patch.object(probe, 'inspect', return_value={'oauth': 'ok', 'list_access': 'ok'}) as inspect, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(probe.main(dispatch_env()), 0)
        inspect.assert_called_once_with(('synthetic-id', 'synthetic-client-secret', 'synthetic-refresh-secret'))
        self.assertIn('no_binding_fields_requested; site_link_unverified', output.getvalue())
        self.assertNotIn('synthetic-', output.getvalue())
        with mock.patch.object(probe, 'inspect', return_value={'oauth': 'ok', 'list_access': TOKEN}), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(probe.main(dispatch_env()), 1)
        self.assertNotIn(TOKEN, output.getvalue())

    def test_workflow_has_no_other_secrets_or_schedule(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / '.github/workflows/analytics-ga4-users-probe.yml').read_text()
        ordinary, temporary = workflow.split('  temporary-known-property:', 1)
        self.assertIn('workflow_dispatch:', workflow)
        self.assertIn('temporary_known_property_only:', ordinary)
        self.assertIn('default: false', ordinary)
        self.assertIn('inputs.temporary_known_property_only != true', ordinary)
        self.assertIn('inputs.temporary_known_property_only == true', temporary)
        self.assertIn('SCM_GA4_USERS_REFRESH_TOKEN', temporary)
        self.assertNotIn('SCM_GA4_REPORT_', temporary)
        self.assertNotIn('SCM_GA4_CLIENT_', temporary)
        self.assertNotIn('schedule:', workflow)
        self.assertNotIn('upload-artifact', workflow)


if __name__ == '__main__':
    unittest.main()
