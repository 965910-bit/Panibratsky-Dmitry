"""Offline tests for the branch-only Search Console WIF readiness check."""
import contextlib
import io
import json
import sys
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import analytics_ga4_wif_read as identity
import webmaster_google_wif_read as probe
import webmaster_readonly

TOKEN = 'synthetic-short-lived-token-never-log'
REPOSITORY = '965910-bit/' + 'Pani' + 'bratsky-Dmitry'
BRANCH_REF = 'refs/heads/arena/7898143a-' + 'pani' + 'bratsky-dmitry'
SHA = 'a' * 40


def branch_env():
    return {
        'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REF': BRANCH_REF,
        'GITHUB_REPOSITORY': REPOSITORY,
        'GITHUB_REPOSITORY_ID': identity.REPOSITORY_ID,
        'GITHUB_REPOSITORY_OWNER_ID': identity.OWNER_ID,
        'GITHUB_WORKFLOW_REF': REPOSITORY + '/' + identity.BRANCH_WORKFLOW + '@' + BRANCH_REF,
        'GITHUB_WORKFLOW_SHA': SHA,
        'GITHUB_SHA': SHA,
        'GSC_WIF_ACCESS_TOKEN': TOKEN,
    }


def payload(permission='siteOwner'):
    return {'siteUrl': webmaster_readonly.DOMAIN_PROPERTY, 'permissionLevel': permission}


class Response:
    def __init__(self, raw):
        self.raw = raw

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, limit):
        return self.raw[:limit]


class VerifyTests(unittest.TestCase):
    def test_one_fixed_domain_read_and_owner_result(self):
        request = mock.Mock(return_value=payload())
        self.assertEqual(probe.verify(TOKEN, request=request), 'siteOwner')
        request.assert_called_once_with(probe.URL, TOKEN, 'Bearer')
        parsed = urllib.parse.urlsplit(probe.URL)
        self.assertEqual((parsed.scheme, parsed.hostname, parsed.path, parsed.query),
                         ('https', 'www.googleapis.com',
                          '/webmasters/v3/sites/sc-domain%3Ascm-news.ru', ''))
        self.assertNotIn(TOKEN, probe.URL)

    def test_invalid_tokens_stop_before_request(self):
        request = mock.Mock()
        for value in ('', 'short', 'a' * 8193, 'a' * 8 + '\n', None):
            with self.subTest(value=value), self.assertRaises(probe.GscProbeError):
                probe.verify(value, request=request)
        request.assert_not_called()

    def test_only_exact_property_and_known_permissions_are_accepted(self):
        invalid = (None, [], {}, {'siteUrl': 'https://scm-news.ru/', 'permissionLevel': 'siteOwner'},
                   {'siteUrl': webmaster_readonly.DOMAIN_PROPERTY, 'permissionLevel': 'owner'},
                   {'siteUrl': webmaster_readonly.DOMAIN_PROPERTY, 'permissionLevel': [TOKEN]})
        for data in invalid:
            with self.subTest(data=data), self.assertRaises(probe.GscProbeError):
                probe.verify(TOKEN, request=mock.Mock(return_value=data))
        for permission in probe.PERMISSIONS:
            self.assertEqual(probe.verify(TOKEN, request=mock.Mock(return_value=payload(permission))), permission)

    def test_provider_errors_are_classified_without_exposing_data(self):
        cases = {'HTTP 401': 'token_rejected', 'HTTP 403': 'property_or_api_unavailable',
                 'HTTP 404': 'property_or_api_unavailable', 'HTTP 429': 'rate_limited',
                 'HTTP 503': 'upstream_error', 'message ' + TOKEN: 'source_unavailable_or_invalid'}
        for message, category in cases.items():
            with self.subTest(message=message):
                request = mock.Mock(side_effect=webmaster_readonly.SnapshotError(message))
                with self.assertRaises(probe.GscProbeError) as error:
                    probe.verify(TOKEN, request=request)
                self.assertEqual(error.exception.code, category)
                self.assertNotIn(TOKEN, str(error.exception))
                request.assert_called_once()

    def test_real_http_helper_uses_get_no_redirect_and_no_token_in_url(self):
        calls = []
        def open_request(req, timeout):
            calls.append((req, timeout))
            return Response(json.dumps(payload()).encode())
        opener = mock.Mock(open=open_request)
        with mock.patch.object(webmaster_readonly.urllib.request, 'build_opener', return_value=opener) as build:
            self.assertEqual(probe.verify(TOKEN), 'siteOwner')
        self.assertIs(build.call_args.args[0], webmaster_readonly.NoRedirect)
        self.assertEqual(len(calls), 1)
        req, timeout = calls[0]
        self.assertEqual(req.get_method(), 'GET')
        self.assertEqual(req.full_url, probe.URL)
        self.assertIsNone(req.data)
        self.assertEqual(req.get_header('Authorization'), 'Bearer ' + TOKEN)
        self.assertEqual(timeout, 20)
        self.assertNotIn(TOKEN, req.full_url)

    def test_duplicate_response_keys_are_rejected(self):
        raw = (b'{"siteUrl":"sc-domain:scm-news.ru","siteUrl":"private",'
               b'"permissionLevel":"siteOwner"}')
        with mock.patch.object(webmaster_readonly.urllib.request, 'build_opener',
                               return_value=mock.Mock(open=mock.Mock(return_value=Response(raw)))):
            with self.assertRaises(probe.GscProbeError) as error:
                probe.verify(TOKEN)
        self.assertEqual(error.exception.code, 'source_unavailable_or_invalid')

    def test_http_403_does_not_fallback_to_a_write(self):
        calls = []
        def open_request(req, timeout):
            calls.append(req)
            raise urllib.error.HTTPError(req.full_url, 403, 'forbidden', {}, io.BytesIO(b'private data'))
        with mock.patch.object(webmaster_readonly.urllib.request, 'build_opener', return_value=mock.Mock(open=open_request)):
            with self.assertRaises(probe.GscProbeError) as error:
                probe.verify(TOKEN)
        self.assertEqual(error.exception.code, 'property_or_api_unavailable')
        self.assertEqual([req.get_method() for req in calls], ['GET'])


class MainTests(unittest.TestCase):
    def test_owner_success_is_a_fixed_log_and_token_is_removed(self):
        env, output, errors = branch_env(), io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors), \
                mock.patch.object(probe, 'verify', return_value='siteOwner') as verify:
            self.assertEqual(probe.main(['--branch-check'], env), 0)
        verify.assert_called_once_with(TOKEN)
        self.assertNotIn('GSC_WIF_ACCESS_TOKEN', env)
        self.assertEqual(output.getvalue().strip(), '::notice title=Search Console WIF readiness::'
                         'property_confirmed=true; permission=siteOwner; google_writes=0')
        self.assertEqual(errors.getvalue(), '')
        self.assertNotIn(TOKEN, output.getvalue())

    def test_other_known_roles_do_not_confirm_owner(self):
        for permission in probe.PERMISSIONS - {'siteOwner'}:
            env, errors = branch_env(), io.StringIO()
            with self.subTest(permission=permission), contextlib.redirect_stderr(errors), \
                    mock.patch.object(probe, 'verify', return_value=permission):
                self.assertEqual(probe.main(['--branch-check'], env), 1)
            self.assertIn('permission=' + permission, errors.getvalue())
            self.assertIn('google_writes=0', errors.getvalue())
            self.assertNotIn(TOKEN, errors.getvalue())

    def test_context_and_arguments_fail_closed_before_google_call(self):
        cases = [('GITHUB_EVENT_NAME', 'schedule'), ('GITHUB_REF', 'refs/heads/main'),
                 ('GITHUB_REPOSITORY_ID', '1'), ('GITHUB_REPOSITORY_OWNER_ID', '2'),
                 ('GITHUB_WORKFLOW_REF', 'other'), ('GITHUB_SHA', 'b' * 40),
                 ('GITHUB_WORKFLOW_SHA', 'c' * 40)]
        for key, value in cases:
            env = branch_env()
            env[key] = value
            errors = io.StringIO()
            with self.subTest(key=key), contextlib.redirect_stderr(errors), \
                    mock.patch.object(probe, 'verify') as verify:
                self.assertEqual(probe.main(['--branch-check'], env), 1)
            verify.assert_not_called()
            self.assertNotIn('GSC_WIF_ACCESS_TOKEN', env)
            self.assertIn('context_rejected', errors.getvalue())
            self.assertNotIn(TOKEN, errors.getvalue())
        env, errors = branch_env(), io.StringIO()
        with contextlib.redirect_stderr(errors), mock.patch.object(probe, 'verify') as verify:
            self.assertEqual(probe.main([], env), 1)
        verify.assert_not_called()
        self.assertNotIn(TOKEN, errors.getvalue())

    def test_unexpected_verifier_result_is_never_logged(self):
        env, errors = branch_env(), io.StringIO()
        with contextlib.redirect_stderr(errors), mock.patch.object(probe, 'verify', return_value=TOKEN):
            self.assertEqual(probe.main(['--branch-check'], env), 1)
        self.assertIn('invalid_permission', errors.getvalue())
        self.assertNotIn(TOKEN, errors.getvalue())

    def test_all_exception_text_is_suppressed(self):
        for error in (Exception(TOKEN), probe.GscProbeError(TOKEN),
                      probe.GscProbeError('property_or_api_unavailable')):
            env, output, errors = branch_env(), io.StringIO(), io.StringIO()
            with self.subTest(error=type(error).__name__), contextlib.redirect_stdout(output), \
                    contextlib.redirect_stderr(errors), mock.patch.object(probe, 'verify', side_effect=error):
                self.assertEqual(probe.main(['--branch-check'], env), 1)
            self.assertNotIn(TOKEN, output.getvalue() + errors.getvalue())
            self.assertIn('google_writes=0', errors.getvalue())

    def test_workflow_is_opt_in_branch_only_and_uses_readonly_scope(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-users-probe.yml').read_text(encoding='utf-8')
        self.assertIn('test_gsc:', workflow)
        self.assertEqual(workflow.count('if: inputs.test_gsc == true'), 2)
        self.assertIn('access_token_scopes: https://www.googleapis.com/auth/webmasters.readonly', workflow)
        self.assertIn('workload_identity_provider: ' + identity.PROVIDER, workflow)
        self.assertIn('service_account: ' + identity.SERVICE_ACCOUNT, workflow)
        self.assertIn('token_format: access_token', workflow)
        self.assertIn('python3 scripts/webmaster_google_wif_read.py --branch-check', workflow)
        self.assertIn('GSC_WIF_ACCESS_TOKEN: ${{ steps.gsc_auth.outputs.access_token }}', workflow)
        self.assertIn('ref: ${{ github.workflow_sha }}', workflow)
        self.assertIn('create_credentials_file: false', workflow)
        self.assertIn('export_environment_variables: false', workflow)
        self.assertNotIn('https://www.googleapis.com/auth/siteverification', workflow)
        self.assertNotIn('https://www.googleapis.com/auth/webmasters\n', workflow)


if __name__ == '__main__':
    unittest.main()
