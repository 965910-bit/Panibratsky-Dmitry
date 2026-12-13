"""Offline tests for branch and protected-main Search Console WIF checks."""
import contextlib
import io
import json
import os
import subprocess
import sys
import textwrap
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


def main_env():
    return {
        'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REF': 'refs/heads/main',
        'GITHUB_REF_PROTECTED': 'true',
        'GITHUB_REPOSITORY': REPOSITORY,
        'GITHUB_REPOSITORY_ID': identity.REPOSITORY_ID,
        'GITHUB_REPOSITORY_OWNER_ID': identity.OWNER_ID,
        'GITHUB_WORKFLOW_REF': REPOSITORY + '/' + identity.MAIN_WORKFLOW + '@refs/heads/main',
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
        cases = {'HTTP 401': 'token_rejected', 'HTTP 403': 'http_403',
                 'HTTP 404': 'http_404', 'HTTP 429': 'rate_limited',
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
        self.assertEqual(error.exception.code, 'http_403')
        self.assertEqual([req.get_method() for req in calls], ['GET'])


class DiagnosticTests(unittest.TestCase):
    def test_list_only_classifies_the_two_fixed_properties(self):
        data = {'siteEntry': [
            {'siteUrl': 'https://other-private.example/', 'permissionLevel': TOKEN},
            payload('siteOwner'),
            {'siteUrl': webmaster_readonly.SITE, 'permissionLevel': 'siteFullUser'},
        ]}
        self.assertEqual(probe.listed_permissions(data), ('siteOwner', 'siteFullUser'))
        self.assertEqual(probe.listed_permissions({}), ('absent', 'absent'))

    def test_malformed_lists_and_duplicate_target_fail_closed(self):
        cases = (None, {'siteEntry': None}, {'siteEntry': [None]},
                 {'siteEntry': [{'siteUrl': []}]},
                 {'siteEntry': [payload(), payload()]},
                 {'siteEntry': [payload(TOKEN)]},
                 {'siteEntry': [{}] * (probe.MAX_SITES + 1)})
        for case in cases:
            with self.subTest(case_type=type(case).__name__), self.assertRaises(probe.GscProbeError) as error:
                probe.listed_permissions(case)
            self.assertEqual(error.exception.code, 'invalid_response')
            self.assertNotIn(TOKEN, str(error.exception))

    def test_denied_domain_diagnostic_only_requests_list_and_fixed_prefix(self):
        calls = []
        def request(url, token, scheme):
            calls.append((url, token, scheme))
            if url == probe.LIST_URL:
                return {'siteEntry': [{'siteUrl': webmaster_readonly.SITE, 'permissionLevel': 'siteOwner'}]}
            if url == probe.PREFIX_URL:
                return {'siteUrl': webmaster_readonly.SITE, 'permissionLevel': 'siteOwner'}
            raise AssertionError('unexpected request')
        self.assertEqual(probe.diagnose(TOKEN, request=request),
                         ('ok', 'absent', 'siteOwner', 'siteOwner'))
        self.assertEqual([call[0] for call in calls], [probe.LIST_URL, probe.PREFIX_URL])
        self.assertTrue(all(call[1:] == (TOKEN, 'Bearer') for call in calls))
        self.assertNotIn(TOKEN, probe.LIST_URL + probe.PREFIX_URL)
        parsed = urllib.parse.urlsplit(probe.LIST_URL)
        self.assertEqual((parsed.scheme, parsed.hostname, parsed.path),
                         ('https', 'www.googleapis.com', '/webmasters/v3/sites'))
        self.assertEqual(urllib.parse.parse_qs(parsed.query),
                         {'fields': ['siteEntry(siteUrl,permissionLevel)']})

    def test_http_errors_are_distinct_and_never_expose_provider_data(self):
        def request(url, *_args):
            if url == probe.LIST_URL:
                return {'siteEntry': []}
            raise webmaster_readonly.SnapshotError('HTTP 403')
        self.assertEqual(probe.diagnose(TOKEN, request=request), ('ok', 'absent', 'absent', 'http_403'))
        def invalid(url, *_args):
            if url == probe.LIST_URL:
                raise webmaster_readonly.SnapshotError('HTTP 404')
            raise webmaster_readonly.SnapshotError(TOKEN)
        result = probe.diagnose(TOKEN, request=invalid)
        self.assertEqual(result, ('http_404', 'not_checked', 'not_checked', 'source_unavailable_or_invalid'))
        self.assertNotIn(TOKEN, repr(result))

    def test_rate_limit_stops_before_prefix_and_invalid_token_stops_all(self):
        request = mock.Mock(side_effect=webmaster_readonly.SnapshotError('HTTP 429'))
        self.assertEqual(probe.diagnose(TOKEN, request=request),
                         ('rate_limited', 'not_checked', 'not_checked', 'not_checked'))
        request.assert_called_once()
        request.reset_mock()
        with self.assertRaises(probe.GscProbeError):
            probe.diagnose('bad', request=request)
        request.assert_not_called()

    def test_malformed_list_is_classified_without_returning_private_data(self):
        def request(url, *_args):
            if url == probe.LIST_URL:
                return {'siteEntry': [payload(TOKEN)]}
            return {'siteUrl': webmaster_readonly.SITE, 'permissionLevel': 'siteRestrictedUser'}
        self.assertEqual(probe.diagnose(TOKEN, request=request),
                         ('invalid_response', 'not_checked', 'not_checked', 'siteRestrictedUser'))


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

    def test_protected_main_reads_the_fixed_property_with_one_get(self):
        calls = []
        def open_request(req, timeout):
            calls.append(req)
            return Response(json.dumps(payload()).encode())
        env, output = main_env(), io.StringIO()
        with contextlib.redirect_stdout(output), \
                mock.patch.object(webmaster_readonly.urllib.request, 'build_opener',
                                  return_value=mock.Mock(open=open_request)):
            self.assertEqual(probe.main(['--main-check'], env), 0)
        self.assertEqual([req.get_method() for req in calls], ['GET'])
        self.assertEqual(calls[0].full_url, probe.URL)
        self.assertIsNone(calls[0].data)
        self.assertNotIn('GSC_WIF_ACCESS_TOKEN', env)
        self.assertIn('permission=siteOwner; google_writes=0', output.getvalue())
        self.assertNotIn(TOKEN, output.getvalue())

    def test_main_rejects_unprotected_or_wrong_context_before_reading(self):
        cases = [('GITHUB_EVENT_NAME', 'pull_request'), ('GITHUB_REF', BRANCH_REF),
                 ('GITHUB_REF_PROTECTED', 'false'), ('GITHUB_REPOSITORY_ID', '1'),
                 ('GITHUB_REPOSITORY_OWNER_ID', '2'), ('GITHUB_WORKFLOW_REF', 'other')]
        for key, value in cases:
            env, errors = main_env(), io.StringIO()
            env[key] = value
            with self.subTest(key=key), contextlib.redirect_stderr(errors), \
                    mock.patch.object(probe, 'verify') as verify:
                self.assertEqual(probe.main(['--main-check'], env), 1)
            verify.assert_not_called()
            self.assertNotIn('GSC_WIF_ACCESS_TOKEN', env)
            self.assertIn('context_rejected', errors.getvalue())
            self.assertNotIn(TOKEN, errors.getvalue())
        for args, env in ((['--main-check'], branch_env()), (['--branch-check'], main_env()),
                          (['--main-check', '--branch-check'], main_env())):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()), \
                    mock.patch.object(probe, 'verify') as verify:
                self.assertEqual(probe.main(args, env), 1)
                verify.assert_not_called()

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
                      probe.GscProbeError('http_403')):
            env, output, errors = branch_env(), io.StringIO(), io.StringIO()
            with self.subTest(error=type(error).__name__), contextlib.redirect_stdout(output), \
                    contextlib.redirect_stderr(errors), mock.patch.object(probe, 'verify', side_effect=error), \
                    mock.patch.object(probe, 'diagnose', return_value=('ok', 'absent', 'absent', 'http_404')):
                self.assertEqual(probe.main(['--branch-check'], env), 1)
            self.assertNotIn(TOKEN, output.getvalue() + errors.getvalue())
            self.assertIn('google_writes=0', errors.getvalue())

    def test_denied_domain_emits_only_bounded_diagnostic_classes(self):
        env, output, errors = branch_env(), io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors), \
                mock.patch.object(probe, 'verify', side_effect=probe.GscProbeError('http_403')), \
                mock.patch.object(probe, 'diagnose', return_value=('ok', 'absent', 'siteOwner', 'siteOwner')) as diag:
            self.assertEqual(probe.main(['--branch-check'], env), 1)
        diag.assert_called_once_with(TOKEN)
        self.assertIn('domain_get=http_403; sites_list=ok; domain_list=absent; '
                      'prefix_list=siteOwner; prefix_get=siteOwner; google_writes=0', output.getvalue())
        self.assertIn('status=http_403; google_writes=0', errors.getvalue())
        self.assertNotIn(TOKEN, output.getvalue() + errors.getvalue())

    def test_untrusted_diagnostic_results_or_exceptions_are_never_logged(self):
        for result in ((TOKEN, 'absent', 'absent', 'http_404'),
                       ('ok', ['private'], 'absent', 'http_404'), None):
            env, output, errors = branch_env(), io.StringIO(), io.StringIO()
            with self.subTest(result_type=type(result).__name__), contextlib.redirect_stdout(output), \
                    contextlib.redirect_stderr(errors), \
                    mock.patch.object(probe, 'verify', side_effect=probe.GscProbeError('http_404')), \
                    mock.patch.object(probe, 'diagnose', return_value=result):
                self.assertEqual(probe.main(['--branch-check'], env), 1)
            self.assertIn('status=unconfirmed; google_writes=0', errors.getvalue())
            self.assertNotIn(TOKEN, output.getvalue() + errors.getvalue())

    def test_production_gsc_job_is_manual_isolated_and_read_only(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-wif.yml').read_text(encoding='utf-8')
        ga4, tail = workflow.split('\n  gsc:\n', 1)
        gsc = tail.split('\n  # Manual sitemap', 1)[0]
        self.assertIn('  workflow_dispatch:', workflow)
        self.assertIn('  schedule:', workflow)
        self.assertNotIn('  push:', workflow)
        self.assertIn("inputs.operation == 'check'", ga4)
        self.assertIn("github.event_name == 'workflow_dispatch'", ga4)
        self.assertIn("github.event_name == 'workflow_dispatch'", gsc)
        self.assertIn("inputs.operation == 'gsc_check'", gsc)
        self.assertIn("github.ref == 'refs/heads/main'", gsc)
        self.assertIn("github.repository_id == '1102759388'", gsc)
        self.assertIn("github.repository_owner_id == '243865161'", gsc)
        self.assertIn('workload_identity_provider: ' + identity.PROVIDER, gsc)
        self.assertIn('service_account: ' + identity.SERVICE_ACCOUNT, gsc)
        self.assertEqual([line.strip() for line in gsc.splitlines() if 'access_token_scopes:' in line],
                         ['access_token_scopes: https://www.googleapis.com/auth/webmasters.readonly'])
        self.assertNotIn('https://www.googleapis.com/auth/analytics', gsc)
        self.assertNotIn('https://www.googleapis.com/auth/webmasters', ga4)
        self.assertIn('access_token_lifetime: 300s', gsc)
        self.assertIn('ref: ${{ github.workflow_sha }}', gsc)
        self.assertIn('persist-credentials: false', gsc)
        self.assertIn('create_credentials_file: false', gsc)
        self.assertIn('export_environment_variables: false', gsc)
        self.assertIn('python3 scripts/webmaster_google_wif_read.py --main-check', gsc)
        self.assertIn('GSC_WIF_ACCESS_TOKEN: ${{ steps.gsc_auth.outputs.access_token }}', gsc)
        self.assertLess(gsc.index('--check-config'), gsc.index('id: gsc_auth'))
        self.assertLess(gsc.index('invalid_inputs; google_requests=0'), gsc.index('id: gsc_auth'))
        self.assertNotIn('${{ secrets.', ga4 + gsc)
        self.assertNotIn('register_gsc_domain:', workflow)
        self.assertNotIn('gsc_register_branch:', workflow)
        self.assertNotIn('webmaster_google_wif_register.py', workflow)
        self.assertNotIn('https://www.googleapis.com/auth/siteverification', workflow)
        self.assertNotIn('https://www.googleapis.com/auth/webmasters\n', gsc)

    def test_main_gsc_guard_fails_closed_before_token_for_unrelated_inputs(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-wif.yml').read_text(encoding='utf-8')
        guard = workflow.split('      - name: Validate the run context and reject unrelated inputs\n', 1)[1]
        guard = guard.split('      - name: Obtain a short-lived Search Console read-only token\n', 1)[0]
        guard = textwrap.dedent(guard.split('        run: |\n', 1)[1])
        cases = (('false', '', 'true', 0), ('true', '', 'true', 1),
                 ('false', 'unrelated-event', 'true', 1), ('false', '', 'false', 1),
                 ('false', '$(echo unexpected)', 'true', 1))
        for apply, event, protected, expected in cases:
            env = {**os.environ, **main_env(), 'GSC_CHECK_APPLY': apply,
                   'GSC_CHECK_EVENT_NAME': event, 'GITHUB_REF_PROTECTED': protected}
            env.pop('GSC_WIF_ACCESS_TOKEN')
            with self.subTest(apply=apply, event=event, protected=protected):
                result = subprocess.run(['bash', '-e', '-c', guard], cwd=ROOT, env=env,
                                        capture_output=True, text=True, timeout=10, check=False)
                self.assertEqual(result.returncode, expected)
                self.assertNotIn('unexpected', result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
