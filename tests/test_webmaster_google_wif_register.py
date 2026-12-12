"""Offline safety and privacy tests for the opt-in, fixed-domain WIF repair."""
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
import webmaster_google_wif_read as read
import webmaster_google_wif_register as repair

TOKEN = 'synthetic-short-lived-token-never-log'
VERIFY_TOKEN = 'separate-site-verification-token-never-log'
PRIVATE_EMAIL = 'private-person@example.invalid'
REPOSITORY = '965910-bit/' + 'Pani' + 'bratsky-Dmitry'
BRANCH_REF = 'refs/heads/arena/7898143a-' + 'pani' + 'bratsky-dmitry'
SHA = 'b' * 40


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
        'GITHUB_RUN_ATTEMPT': '1',
        'SCM_GSC_REGISTER_DOMAIN': 'true',
        'SCM_GSC_REGISTER_CONFIRM': read.DOMAIN_PROPERTY,
        'GSC_REGISTER_WIF_ACCESS_TOKEN': TOKEN,
        'SITE_VERIFICATION_WIF_ACCESS_TOKEN': VERIFY_TOKEN,
    }


def verified_item(owners=None, *, kind='INET_DOMAIN', domain=repair.DOMAIN):
    return {'site': {'type': kind, 'identifier': domain},
            'owners': [identity.SERVICE_ACCOUNT, PRIVATE_EMAIL] if owners is None else owners}


def site(permission='siteOwner'):
    return {'siteUrl': read.DOMAIN_PROPERTY, 'permissionLevel': permission}


class Response:
    def __init__(self, value):
        self.raw = value if isinstance(value, bytes) else json.dumps(value).encode('utf-8')

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, limit):
        return self.raw[:limit]


class RequestTests(unittest.TestCase):
    def test_only_fixed_urls_and_methods_are_used_with_no_body(self):
        calls = []
        def opener(req, timeout):
            calls.append((req, timeout))
            return Response(b'' if req.get_method() == 'PUT' else b'{}')
        self.assertEqual(repair.request('sites_list', TOKEN, opener=opener), {})
        self.assertEqual(repair.request('verification_list', TOKEN, opener=opener), {})
        self.assertIsNone(repair.request('add_domain', TOKEN, opener=opener))
        self.assertEqual(repair.request('get_domain', TOKEN, opener=opener), {})
        self.assertEqual([req.get_method() for req, _timeout in calls], ['GET', 'GET', 'PUT', 'GET'])
        self.assertEqual([req.full_url for req, _timeout in calls],
                         [read.LIST_URL, repair.VERIFY_URL, read.URL, read.URL])
        for req, timeout in calls:
            self.assertIsNone(req.data)
            self.assertEqual(req.get_header('Authorization'), 'Bearer ' + TOKEN)
            self.assertNotIn(TOKEN, req.full_url)
            self.assertEqual(timeout, 20)
        parsed = urllib.parse.urlsplit(repair.VERIFY_URL)
        self.assertEqual((parsed.scheme, parsed.hostname, parsed.path),
                         ('https', 'www.googleapis.com', '/siteVerification/v1/webResource'))
        self.assertEqual(urllib.parse.parse_qs(parsed.query),
                         {'fields': ['items(site(type,identifier),owners)']})

    def test_invalid_route_or_token_never_calls_network(self):
        opener = mock.Mock(side_effect=AssertionError('network called'))
        for stage, token in (('https://other.invalid/', TOKEN), ('add_domain', ''),
                             ('sites_list', TOKEN + '\n'), ('delete_domain', TOKEN)):
            with self.subTest(stage=stage), self.assertRaises(repair.RegisterError):
                repair.request(stage, token, opener=opener)
        opener.assert_not_called()

    def test_http_error_status_only_and_no_error_body_read(self):
        class NoRead(io.BytesIO):
            def read(self, *_args):
                raise AssertionError('error body read')
        def opener(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 403, TOKEN, {}, NoRead(PRIVATE_EMAIL.encode()))
        with self.assertRaises(repair.RegisterError) as error:
            repair.request('add_domain', TOKEN, opener=opener)
        self.assertEqual(error.exception.code, 'http_403')
        self.assertNotIn(TOKEN, str(error.exception))
        self.assertNotIn(PRIVATE_EMAIL, str(error.exception))

    def test_duplicate_json_and_nonempty_put_response_are_unconfirmed(self):
        for stage, raw in (('sites_list', b'{"siteEntry":[],"siteEntry":[]}'),
                           ('verification_list', b'[]'), ('add_domain', b'{"secret":"private"}'),
                           ('sites_list', b'x' * (repair.MAX_BODY + 1))):
            with self.subTest(stage=stage), self.assertRaises(repair.RegisterError) as error:
                repair.request(stage, TOKEN, opener=lambda *_a, **_k: Response(raw))
            self.assertEqual(error.exception.code, 'invalid_response')

    def test_default_opener_blocks_redirects(self):
        opener = mock.Mock(open=mock.Mock(return_value=Response({})))
        with mock.patch.object(repair.urllib.request, 'build_opener', return_value=opener) as build:
            self.assertEqual(repair.request('sites_list', TOKEN), {})
        self.assertIs(build.call_args.args[0], repair.NoRedirect)
        self.assertIsNone(repair.NoRedirect().redirect_request(None, None, 302, 'Found', {}, 'https://other.invalid'))


class OwnershipTests(unittest.TestCase):
    def test_only_exact_domain_and_service_account_proves_owner(self):
        self.assertTrue(repair.verified_owner({'items': [verified_item()]}))
        self.assertTrue(repair.verified_owner({'items': [verified_item([identity.SERVICE_ACCOUNT.upper()])]}))
        for data in ({}, {'items': [verified_item([PRIVATE_EMAIL])]},
                     {'items': [verified_item(kind='SITE')]},
                     {'items': [verified_item(domain='other.example')]}):
            with self.subTest(data_type=type(data).__name__):
                self.assertFalse(repair.verified_owner(data))

    def test_bad_or_duplicate_responses_do_not_prove_ownership(self):
        cases = (None, {'items': None}, {'items': [{}]},
                 {'items': [verified_item(), verified_item()]},
                 {'items': [verified_item(owners=TOKEN)]},
                 {'items': [verified_item(owners=[None])]},
                 {'items': [verified_item(owners=['x' * 321])]},
                 {'items': [{}] * (read.MAX_SITES + 1)})
        for data in cases:
            with self.subTest(data_type=type(data).__name__), self.assertRaises(repair.RegisterError) as error:
                repair.verified_owner(data)
            self.assertEqual(error.exception.code, 'invalid_response')
            self.assertNotIn(PRIVATE_EMAIL, str(error.exception))


class RegistrationTests(unittest.TestCase):
    def test_exact_owned_missing_domain_is_added_once_and_read_back(self):
        calls = []
        def send(stage, token):
            calls.append((stage, token))
            if stage == 'sites_list':
                return {'siteEntry': [{'siteUrl': 'https://other.example/', 'permissionLevel': PRIVATE_EMAIL}]}
            if stage == 'verification_list':
                return {'items': [verified_item()]}
            if stage == 'add_domain':
                return None
            if stage == 'get_domain':
                return site()
            raise AssertionError('unexpected route')
        self.assertEqual(repair.register(TOKEN, VERIFY_TOKEN, send=send),
                         ('owner_confirmed_after_attempt', 'siteOwner', 'owner_confirmed', 'accepted', 1))
        self.assertEqual([stage for stage, _ in calls],
                         ['sites_list', 'verification_list', 'sites_list', 'add_domain', 'get_domain'])
        self.assertEqual([token for _, token in calls],
                         [TOKEN, VERIFY_TOKEN, TOKEN, TOKEN, TOKEN])

    def test_existing_domain_never_written_or_reverified(self):
        for permission in read.PERMISSIONS:
            calls = []
            def send(stage, token):
                calls.append(stage)
                return {'siteEntry': [site(permission)]}
            result = repair.register(TOKEN, VERIFY_TOKEN, send=send)
            self.assertEqual(result[0], 'already_owner' if permission == 'siteOwner' else 'already_listed')
            self.assertEqual(result[1:], (permission, 'not_checked', 'not_attempted', 0))
            self.assertEqual(calls, ['sites_list'])

    def test_missing_or_unavailable_owner_proof_never_writes(self):
        for owner_response, expected in (({'items': [verified_item([PRIVATE_EMAIL])]}, 'not_confirmed'),
                                         (repair.RegisterError('http_403'), 'http_403'),
                                         ({'items': [verified_item(), verified_item()]}, 'invalid_response')):
            calls = []
            def send(stage, token):
                calls.append(stage)
                if stage == 'sites_list':
                    return {}
                if isinstance(owner_response, Exception):
                    raise owner_response
                return owner_response
            with self.subTest(expected=expected):
                self.assertEqual(repair.register(TOKEN, VERIFY_TOKEN, send=send),
                                 ('ownership_unconfirmed', 'absent', expected, 'not_attempted', 0))
                self.assertEqual(calls, ['sites_list', 'verification_list'])

    def test_list_failure_and_invalid_list_never_write(self):
        for response, expected in ((repair.RegisterError('http_403'), 'http_403'),
                                   ({'siteEntry': [site(), site()]}, 'invalid_response')):
            calls = []
            def send(stage, token):
                calls.append(stage)
                if isinstance(response, Exception):
                    raise response
                return response
            with self.subTest(expected=expected):
                self.assertEqual(repair.register(TOKEN, VERIFY_TOKEN, send=send),
                                 ('site_list_unavailable', expected, 'not_checked', 'not_attempted', 0))
                self.assertEqual(calls, ['sites_list'])

    def test_race_detected_before_put(self):
        calls = []
        def send(stage, token):
            calls.append(stage)
            if stage == 'verification_list':
                return {'items': [verified_item()]}
            if calls.count('sites_list') == 1:
                return {}
            return {'siteEntry': [site()]}
        self.assertEqual(repair.register(TOKEN, VERIFY_TOKEN, send=send),
                         ('already_owner', 'siteOwner', 'owner_confirmed', 'not_attempted', 0))
        self.assertEqual(calls, ['sites_list', 'verification_list', 'sites_list'])

    def test_second_list_failure_after_owner_check_never_writes(self):
        calls = []
        def send(stage, token):
            calls.append(stage)
            if stage == 'verification_list':
                return {'items': [verified_item()]}
            if stage == 'sites_list' and calls.count('sites_list') == 1:
                return {}
            raise repair.RegisterError('http_403')
        self.assertEqual(repair.register(TOKEN, VERIFY_TOKEN, send=send),
                         ('site_list_unavailable', 'http_403', 'owner_confirmed', 'not_attempted', 0))
        self.assertEqual(calls, ['sites_list', 'verification_list', 'sites_list'])

    def test_uncertain_put_is_never_retried_and_is_read_back(self):
        calls = []
        def send(stage, token):
            calls.append(stage)
            if stage == 'sites_list':
                return {}
            if stage == 'verification_list':
                return {'items': [verified_item()]}
            if stage == 'add_domain':
                raise repair.RegisterError('network_unconfirmed')
            if stage == 'get_domain':
                raise repair.RegisterError('http_403')
            raise AssertionError('unexpected')
        self.assertEqual(repair.register(TOKEN, VERIFY_TOKEN, send=send),
                         ('owner_unconfirmed_after_attempt', 'http_403', 'owner_confirmed', 'network_unconfirmed', 1))
        self.assertEqual(calls.count('add_domain'), 1)
        self.assertEqual(calls[-1], 'get_domain')

    def test_uncertain_put_can_be_reconciled_as_owner_without_claiming_it_succeeded(self):
        def send(stage, token):
            if stage == 'sites_list': return {}
            if stage == 'verification_list': return {'items': [verified_item()]}
            if stage == 'add_domain': raise repair.RegisterError('upstream_error')
            return site()
        self.assertEqual(repair.register(TOKEN, VERIFY_TOKEN, send=send),
                         ('owner_confirmed_after_attempt', 'siteOwner', 'owner_confirmed', 'upstream_error', 1))

    def test_explicit_rate_limit_does_not_retry_or_issue_confirmation_get(self):
        calls = []
        def send(stage, token):
            calls.append(stage)
            if stage == 'sites_list': return {}
            if stage == 'verification_list': return {'items': [verified_item()]}
            if stage == 'add_domain': raise repair.RegisterError('rate_limited')
            raise AssertionError('unexpected')
        self.assertEqual(repair.register(TOKEN, VERIFY_TOKEN, send=send),
                         ('owner_unconfirmed_after_attempt', 'not_checked', 'owner_confirmed', 'rate_limited', 1))
        self.assertEqual(calls, ['sites_list', 'verification_list', 'sites_list', 'add_domain'])

    def test_invalid_token_stops_before_any_network(self):
        send = mock.Mock()
        for gsc_token, verification_token in (('bad', VERIFY_TOKEN), (TOKEN, 'bad')):
            with self.subTest(token_type=('gsc' if gsc_token == 'bad' else 'verification')):
                with self.assertRaises(repair.RegisterError):
                    repair.register(gsc_token, verification_token, send=send)
        send.assert_not_called()


class MainTests(unittest.TestCase):
    def test_end_to_end_uses_separate_tokens_and_only_one_fixed_put(self):
        env, output, errors, calls = branch_env(), io.StringIO(), io.StringIO(), []
        def open_request(req, timeout):
            calls.append((req.get_method(), req.full_url, req.get_header('Authorization')))
            self.assertIsNone(req.data)
            self.assertEqual(timeout, 20)
            if req.full_url == repair.LIST_URL:
                return Response({})
            if req.full_url == repair.VERIFY_URL:
                return Response({'items': [verified_item()]})
            if req.full_url == repair.URL and req.get_method() == 'PUT':
                return Response(b'')
            if req.full_url == repair.URL and req.get_method() == 'GET':
                return Response(site())
            raise AssertionError('unexpected request')
        opener = mock.Mock(open=mock.Mock(side_effect=open_request))
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors), \
                mock.patch.object(repair.urllib.request, 'build_opener', return_value=opener):
            self.assertEqual(repair.main(['--branch-register'], env), 0)
        self.assertEqual(calls, [
            ('GET', repair.LIST_URL, 'Bearer ' + TOKEN),
            ('GET', repair.VERIFY_URL, 'Bearer ' + VERIFY_TOKEN),
            ('GET', repair.LIST_URL, 'Bearer ' + TOKEN),
            ('PUT', repair.URL, 'Bearer ' + TOKEN),
            ('GET', repair.URL, 'Bearer ' + TOKEN),
        ])
        text = output.getvalue() + errors.getvalue()
        self.assertIn('owner_confirmed_after_attempt', text)
        self.assertIn('gsc_write_attempts=1', text)
        for private in (TOKEN, VERIFY_TOKEN, PRIVATE_EMAIL):
            self.assertNotIn(private, text)
        self.assertNotIn('GSC_REGISTER_WIF_ACCESS_TOKEN', env)
        self.assertNotIn('SITE_VERIFICATION_WIF_ACCESS_TOKEN', env)

    def test_context_rejected_before_network_and_token_removed(self):
        cases = [('GITHUB_EVENT_NAME', 'schedule'), ('GITHUB_REF', 'refs/heads/main'),
                 ('GITHUB_REPOSITORY_ID', '1'), ('GITHUB_REPOSITORY_OWNER_ID', '2'),
                 ('GITHUB_WORKFLOW_REF', 'other'), ('GITHUB_SHA', 'a' * 40),
                 ('GITHUB_RUN_ATTEMPT', '2'), ('SCM_GSC_REGISTER_DOMAIN', 'false'),
                 ('SCM_GSC_REGISTER_CONFIRM', 'sc-domain:other.invalid')]
        for key, value in cases:
            env, errors = branch_env(), io.StringIO()
            env[key] = value
            with self.subTest(key=key), contextlib.redirect_stderr(errors), \
                    mock.patch.object(repair, 'register') as register:
                self.assertEqual(repair.main(['--branch-register'], env), 1)
            register.assert_not_called()
            self.assertNotIn('GSC_REGISTER_WIF_ACCESS_TOKEN', env)
            self.assertNotIn('SITE_VERIFICATION_WIF_ACCESS_TOKEN', env)
            self.assertNotIn('SCM_GSC_REGISTER_DOMAIN', env)
            self.assertNotIn('SCM_GSC_REGISTER_CONFIRM', env)
            self.assertIn('gsc_write_attempts=0', errors.getvalue())
            self.assertNotIn(TOKEN, errors.getvalue())
            self.assertNotIn(VERIFY_TOKEN, errors.getvalue())

    def test_output_is_fixed_and_only_owner_counts_as_success(self):
        cases = [(('owner_confirmed_after_attempt', 'siteOwner', 'owner_confirmed', 'accepted', 1), 0),
                 (('already_owner', 'siteOwner', 'not_checked', 'not_attempted', 0), 0),
                 (('already_listed', 'siteFullUser', 'not_checked', 'not_attempted', 0), 1),
                 (('owner_unconfirmed_after_attempt', 'http_403', 'owner_confirmed', 'accepted', 1), 1)]
        for result, exit_code in cases:
            env, output, errors = branch_env(), io.StringIO(), io.StringIO()
            with self.subTest(result=result), contextlib.redirect_stdout(output), \
                    contextlib.redirect_stderr(errors), mock.patch.object(repair, 'register', return_value=result):
                self.assertEqual(repair.main(['--branch-register'], env), exit_code)
            text = output.getvalue() + errors.getvalue()
            self.assertIn('gsc_write_attempts=' + str(result[4]), text)
            self.assertIn('owner_update_requests=0', text)
            self.assertNotIn(TOKEN, text)
            self.assertNotIn(VERIFY_TOKEN, text)
            self.assertNotIn(PRIVATE_EMAIL, text)

    def test_unexpected_or_malicious_results_never_leak_or_claim_zero_writes(self):
        for result in ((TOKEN, 'siteOwner', 'owner_confirmed', 'accepted', 1),
                       ('already_owner', 'siteOwner', 'owner_confirmed', 'accepted', 1),
                       ('already_owner', 'siteOwner', 'not_confirmed', 'not_attempted', 0),
                       ('owner_unconfirmed_after_attempt', 'absent', 'owner_confirmed', 'accepted', 1),
                       ('owner_confirmed_after_attempt', 'siteOwner', 'owner_confirmed', 'accepted', True),
                       None):
            env, output, errors = branch_env(), io.StringIO(), io.StringIO()
            with self.subTest(result_type=type(result).__name__), contextlib.redirect_stdout(output), \
                    contextlib.redirect_stderr(errors), mock.patch.object(repair, 'register', return_value=result):
                self.assertEqual(repair.main(['--branch-register'], env), 1)
            text = output.getvalue() + errors.getvalue()
            self.assertIn('write_outcome=unknown', text)
            self.assertNotIn('gsc_write_attempts=0', text)
            self.assertNotIn(TOKEN, text)

    def test_unexpected_exception_after_put_reports_unknown_and_never_retries(self):
        calls = []
        def send(stage, token):
            calls.append(stage)
            if stage == 'sites_list': return {}
            if stage == 'verification_list': return {'items': [verified_item()]}
            if stage == 'add_domain': raise RuntimeError(TOKEN + PRIVATE_EMAIL)
            raise AssertionError('unexpected')
        env, output, errors = branch_env(), io.StringIO(), io.StringIO()
        real_register = repair.register
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors), \
                mock.patch.object(repair, 'register', side_effect=lambda token, verification_token: real_register(token, verification_token, send=send)):
            self.assertEqual(repair.main(['--branch-register'], env), 1)
        self.assertEqual(calls, ['sites_list', 'verification_list', 'sites_list', 'add_domain'])
        text = output.getvalue() + errors.getvalue()
        self.assertIn('write_outcome=unknown', text)
        self.assertNotIn('gsc_write_attempts=0', text)
        self.assertNotIn(TOKEN, text)
        self.assertNotIn(PRIVATE_EMAIL, text)

    def test_registration_workflow_is_isolated_explicit_and_pinned(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-users-probe.yml').read_text(encoding='utf-8')
        self.assertIn('register_gsc_domain:', workflow)
        self.assertIn('inputs.register_gsc_domain != true', workflow)
        block = workflow.split('  gsc_register_branch:', 1)[1].split('  # One-off diagnostic', 1)[0]
        for text in ("github.event_name == 'workflow_dispatch'", "github.run_attempt == '1'",
                     "github.repository_id == '1102759388'", "github.repository_owner_id == '243865161'",
                     'inputs.register_gsc_domain == true', "inputs.confirm_gsc_domain == 'sc-domain:scm-news.ru'",
                     'inputs.test_gsc != true', 'inputs.test_google != true', 'inputs.test_ga4_account != true',
                     'inputs.test_existing_google_oauth != true',
                     'ref: ${{ github.workflow_sha }}', 'id-token: write',
                     'group: gsc-register-domain-1102759388', 'cancel-in-progress: false',
                     'SCM_GSC_REGISTER_CONFIRM: ${{ inputs.confirm_gsc_domain }}',
                     'GSC_REGISTER_WIF_ACCESS_TOKEN: ${{ steps.registration_auth.outputs.access_token }}',
                     'SITE_VERIFICATION_WIF_ACCESS_TOKEN: ${{ steps.verification_auth.outputs.access_token }}',
                     'python3 scripts/webmaster_google_wif_register.py --branch-register'):
            self.assertIn(text, block)
        verify_step = block.split('- name: Obtain a short-lived token for the ownership check', 1)[1] \
                           .split('- name: Obtain a short-lived token for the single-domain registration', 1)[0]
        register_step = block.split('- name: Obtain a short-lived token for the single-domain registration', 1)[1] \
                             .split('- name: Register only the fixed already-owned missing domain', 1)[0]
        self.assertIn('access_token_scopes: https://www.googleapis.com/auth/siteverification', verify_step)
        self.assertNotIn('auth/webmasters', verify_step)
        self.assertIn('access_token_scopes: https://www.googleapis.com/auth/webmasters\n', register_step)
        self.assertNotIn('auth/siteverification', register_step)
        for step in (verify_step, register_step):
            self.assertIn('access_token_lifetime: 300s', step)
            self.assertIn('create_credentials_file: false', step)
            self.assertIn('export_environment_variables: false', step)
        self.assertNotIn('schedule:', block)
        self.assertNotIn('pull_request', block)
        self.assertNotIn('secrets.', block)


if __name__ == '__main__':
    unittest.main()
