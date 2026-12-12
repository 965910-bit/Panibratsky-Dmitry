"""Offline tests for the opt-in, account-level GA4 WIF check."""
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
import analytics_ga4_account_wif_read as probe
import analytics_ga4_wif_read as identity
import google_oauth_capability_probe as read

TOKEN = 'synthetic-short-lived-token-never-log'
PRIVATE_EMAIL = 'other-private-user@example.invalid'
ACCOUNT = 'accounts/123456789'
REPOSITORY = '965910-bit/' + 'Pani' + 'bratsky-Dmitry'
BRANCH_REF = 'refs/heads/arena/7898143a-' + 'pani' + 'bratsky-dmitry'


def context():
    return {
        'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REF': BRANCH_REF,
        'GITHUB_REPOSITORY': REPOSITORY,
        'GITHUB_REPOSITORY_ID': identity.REPOSITORY_ID,
        'GITHUB_REPOSITORY_OWNER_ID': identity.OWNER_ID,
        'GITHUB_WORKFLOW_REF': REPOSITORY + '/' + identity.BRANCH_WORKFLOW + '@' + BRANCH_REF,
        'GITHUB_WORKFLOW_SHA': 'a' * 40,
        'GITHUB_SHA': 'a' * 40,
        'GITHUB_RUN_ATTEMPT': '1',
        'GA4_ACCOUNT_WIF_ACCESS_TOKEN': TOKEN,
    }


def target_binding(*roles):
    return {'user': identity.SERVICE_ACCOUNT, 'roles': list(roles)}


def example_responses(*roles):
    return [
        {'name': identity.PROPERTY, 'parent': ACCOUNT, 'account': ACCOUNT},
        {'name': ACCOUNT},
        {'properties': [{'name': identity.PROPERTY}]},
        {'accessBindings': [
            {'user': PRIVATE_EMAIL, 'roles': ['predefinedRoles/admin']},
            target_binding(*(roles or ('predefinedRoles/admin',))),
        ]},
    ]


class Response:
    def __init__(self, body):
        self.raw = body if isinstance(body, bytes) else json.dumps(body).encode('utf-8')

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, limit):
        return self.raw[:limit]


def queued_fetch(payloads, calls):
    queue = iter(payloads)
    def fetch(url, token):
        calls.append((url, token))
        item = next(queue)
        if isinstance(item, Exception):
            raise item
        return item
    return fetch


class VerifyTests(unittest.TestCase):
    def test_property_account_and_direct_binding_are_read_without_returning_user_data(self):
        calls = []
        result = probe.verify(TOKEN, fetch=queued_fetch(example_responses(), calls))
        self.assertEqual(result, ('account_parent_confirmed', 'confirmed', 'target_listed', 'direct_admin'))
        self.assertEqual(len(calls), 4)
        paths = [urllib.parse.urlsplit(url).path for url, _ in calls]
        self.assertEqual(paths, ['/v1beta/' + identity.PROPERTY, '/v1beta/' + ACCOUNT,
                                 '/v1beta/properties', '/v1alpha/' + ACCOUNT + '/accessBindings'])
        queries = [urllib.parse.parse_qs(urllib.parse.urlsplit(url).query) for url, _ in calls]
        self.assertEqual(queries[0], {'fields': ['name,parent,account']})
        self.assertEqual(queries[1], {'fields': ['name,deleted']})
        self.assertEqual(queries[2], {'filter': ['ancestor:' + ACCOUNT], 'pageSize': ['100'],
                                      'fields': ['properties(name),nextPageToken']})
        self.assertEqual(queries[3], {'pageSize': ['100'],
                                      'fields': ['accessBindings(user,roles),nextPageToken']})
        self.assertTrue(all(token == TOKEN for _, token in calls))
        self.assertTrue(all(urllib.parse.urlsplit(url).hostname == 'analyticsadmin.googleapis.com'
                            and TOKEN not in url and PRIVATE_EMAIL not in url for url, _ in calls))
        self.assertNotIn(PRIVATE_EMAIL, str(result))
        self.assertNotIn(ACCOUNT, str(result))

    def test_subproperty_may_reveal_root_account_but_unknown_root_is_not_guessed(self):
        responses = example_responses()
        responses[0] = {'name': identity.PROPERTY, 'parent': 'properties/987654', 'account': ACCOUNT}
        self.assertEqual(probe.verify(TOKEN, fetch=queued_fetch(responses, [])),
                         ('account_confirmed_for_subproperty', 'confirmed', 'target_listed', 'direct_admin'))
        calls = []
        prop_only = {'name': identity.PROPERTY, 'parent': 'properties/987654'}
        self.assertEqual(probe.verify(TOKEN, fetch=queued_fetch([prop_only], calls)),
                         ('property_parent_only', 'not_checked', 'not_checked', 'not_checked'))
        self.assertEqual(len(calls), 1)

    def test_wrong_property_or_account_never_reaches_access_bindings(self):
        invalid_first = {'name': 'properties/999', 'parent': ACCOUNT}
        calls = []
        self.assertEqual(probe.verify(TOKEN, fetch=queued_fetch([invalid_first], calls)),
                         ('invalid_response', 'not_checked', 'not_checked', 'not_checked'))
        self.assertEqual(len(calls), 1)
        for account_response, expected in [({'name': 'accounts/999'}, 'invalid_response'),
                                           ({'name': ACCOUNT, 'deleted': True}, 'deleted'),
                                           ({'name': ACCOUNT, 'deleted': 'false'}, 'invalid_response'),
                                           ({'name': ACCOUNT, 'unexpected': PRIVATE_EMAIL}, 'invalid_response')]:
            with self.subTest(account_response=account_response):
                calls = []
                prop = example_responses()[0]
                self.assertEqual(probe.verify(TOKEN, fetch=queued_fetch([prop, account_response], calls)),
                                 ('account_parent_confirmed', expected, 'not_checked', 'not_checked'))
                self.assertEqual(len(calls), 2)

    def test_invalid_tokens_and_account_names_cannot_trigger_fetch(self):
        fetch = mock.Mock(side_effect=AssertionError('network must not run'))
        for token in ('', 'short', TOKEN + '\n', 'a' * 8193, None):
            self.assertEqual(probe.verify(token, fetch=fetch),
                             ('invalid_token', 'not_checked', 'not_checked', 'not_checked'))
        for account in ('accounts/../../bad', 'accounts/0', 'accounts/123?x=y', None, ACCOUNT + '\n'):
            self.assertEqual(probe.account_read(TOKEN, account, fetch=fetch), 'invalid_parent')
            self.assertEqual(probe.properties_read(TOKEN, account, fetch=fetch), 'invalid_parent')
        self.assertEqual(probe.properties_read('bad', ACCOUNT, fetch=fetch), 'invalid_token')
        fetch.assert_not_called()

    def test_fixed_error_stops_further_requests(self):
        calls = []
        prop = example_responses()[0]
        result = probe.verify(TOKEN, fetch=queued_fetch([prop, read.ProbeFailure('http_403')], calls))
        self.assertEqual(result, ('account_parent_confirmed', 'http_403', 'not_checked', 'not_checked'))
        self.assertEqual(len(calls), 2)
        calls = []
        result = probe.verify(TOKEN, fetch=queued_fetch([read.ProbeFailure('http_401')], calls))
        self.assertEqual(result, ('http_401', 'not_checked', 'not_checked', 'not_checked'))
        self.assertEqual(len(calls), 1)

    def test_accessible_properties_are_paginated_and_never_claim_a_complete_inventory(self):
        responses = example_responses()
        responses[2] = {'properties': [{'name': 'properties/999'}], 'nextPageToken': 'next-property'}
        responses.insert(3, {'properties': [{'name': identity.PROPERTY}]})
        calls = []
        result = probe.verify(TOKEN, fetch=queued_fetch(responses, calls))
        self.assertEqual(result, ('account_parent_confirmed', 'confirmed', 'target_listed', 'direct_admin'))
        self.assertEqual(len(calls), 5)
        second = urllib.parse.parse_qs(urllib.parse.urlsplit(calls[3][0]).query)
        self.assertEqual(second['filter'], ['ancestor:' + ACCOUNT])
        self.assertEqual(second['pageToken'], ['next-property'])
        self.assertEqual(probe.properties_read(TOKEN, ACCOUNT, fetch=queued_fetch([{}], [])),
                         'target_not_listed')

    def test_property_pagination_malformed_responses_cycles_and_limits_fail_closed(self):
        for body in ({'properties': 'wrong'}, {'properties': [{}]}, {'properties': [{'name': 'bad'}]},
                     {'properties': [{'name': identity.PROPERTY, 'private': PRIVATE_EMAIL}]},
                     {'properties': [{'name': identity.PROPERTY}] * 101},
                     {'nextPageToken': 'bad\npage'}, {'extra': PRIVATE_EMAIL}):
            with self.subTest(body=body):
                self.assertEqual(probe.properties_read(TOKEN, ACCOUNT, fetch=queued_fetch([body], [])),
                                 'invalid_response')
        repeated = [{'nextPageToken': 'same'}, {'nextPageToken': 'same'}]
        self.assertEqual(probe.properties_read(TOKEN, ACCOUNT, fetch=queued_fetch(repeated, [])),
                         'pagination_error')
        duplicated = [{'properties': [{'name': identity.PROPERTY}], 'nextPageToken': 'next'},
                      {'properties': [{'name': identity.PROPERTY}]}]
        self.assertEqual(probe.properties_read(TOKEN, ACCOUNT, fetch=queued_fetch(duplicated, [])),
                         'invalid_response')
        over_limit = [{'nextPageToken': str(i)} for i in range(read.MAX_PAGES)]
        self.assertEqual(probe.properties_read(TOKEN, ACCOUNT, fetch=queued_fetch(over_limit, [])),
                         'pagination_limit')

    def test_property_list_failure_does_not_imply_missing_role_or_trigger_a_write(self):
        responses = example_responses()
        responses[2] = read.ProbeFailure('http_403')
        calls = []
        result = probe.verify(TOKEN, fetch=queued_fetch(responses, calls))
        self.assertEqual(result, ('account_parent_confirmed', 'confirmed', 'http_403', 'direct_admin'))
        self.assertEqual(len(calls), 4)

    def test_missing_direct_role_is_not_interpreted_as_no_effective_role(self):
        responses = example_responses()
        responses[-1] = {'accessBindings': [{'user': PRIVATE_EMAIL, 'roles': ['predefinedRoles/admin']}]}
        self.assertEqual(probe.verify(TOKEN, fetch=queued_fetch(responses, [])),
                         ('account_parent_confirmed', 'confirmed', 'target_listed', 'target_not_directly_listed'))

    def test_direct_admin_with_data_restrictions_or_unknown_role_is_distinguished(self):
        for role, expected in [('predefinedRoles/no-cost-data', 'direct_admin_restricted'),
                               ('predefinedRoles/no-revenue-data', 'direct_admin_restricted'),
                               ('unexpected-role', 'direct_admin_unknown_roles')]:
            with self.subTest(role=role):
                self.assertEqual(probe.verify(TOKEN, fetch=queued_fetch(
                    example_responses('predefinedRoles/admin', role), [])),
                    ('account_parent_confirmed', 'confirmed', 'target_listed', expected))

    def test_pagination_is_fully_scanned_without_exposing_other_users(self):
        responses = example_responses()
        responses[-1] = {'accessBindings': [{'user': PRIVATE_EMAIL, 'roles': ['predefinedRoles/admin']}],
                         'nextPageToken': 'private-page-token'}
        responses.append({'accessBindings': [target_binding('predefinedRoles/admin')]})
        calls = []
        self.assertEqual(probe.verify(TOKEN, fetch=queued_fetch(responses, calls)),
                         ('account_parent_confirmed', 'confirmed', 'target_listed', 'direct_admin'))
        self.assertEqual(len(calls), 5)
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(calls[-1][0]).query)
        self.assertEqual(query['pageToken'], ['private-page-token'])

    def test_actual_http_helper_uses_only_get_without_redirects_or_token_urls(self):
        calls = []
        items = iter(example_responses())
        def open_request(req, timeout):
            calls.append((req, timeout))
            return Response(next(items))
        opener = mock.Mock(open=open_request)
        with mock.patch.object(read.urllib.request, 'build_opener', return_value=opener) as build:
            result = probe.verify(TOKEN)
        self.assertEqual(result, ('account_parent_confirmed', 'confirmed', 'target_listed', 'direct_admin'))
        self.assertEqual(len(calls), 4)
        self.assertEqual(build.call_count, 4)
        self.assertTrue(all(c.args[0] is identity.NoRedirect for c in build.call_args_list))
        for req, timeout in calls:
            self.assertEqual(req.get_method(), 'GET')
            self.assertIsNone(req.data)
            self.assertEqual(req.get_header('Authorization'), 'Bearer ' + TOKEN)
            self.assertNotIn(TOKEN, req.full_url)
            self.assertEqual(timeout, 20)

    def test_http_error_and_duplicate_json_never_dump_response(self):
        def fail(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 403, PRIVATE_EMAIL, {}, io.BytesIO(b'private'))
        with mock.patch.object(read.urllib.request, 'build_opener',
                               return_value=mock.Mock(open=fail)):
            self.assertEqual(probe.verify(TOKEN), ('http_403', 'not_checked', 'not_checked', 'not_checked'))
        duplicate = Response(b'{"name":"x","name":"y"}')
        with mock.patch.object(read.urllib.request, 'build_opener',
                               return_value=mock.Mock(open=mock.Mock(return_value=duplicate))):
            self.assertEqual(probe.verify(TOKEN), ('invalid_response', 'not_checked', 'not_checked', 'not_checked'))


class MainTests(unittest.TestCase):
    def test_success_is_account_level_and_logs_only_allowlisted_states(self):
        env, out, err = context(), io.StringIO(), io.StringIO()
        result = ('account_parent_confirmed', 'confirmed', 'target_listed', 'direct_admin')
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(probe, 'verify', return_value=result) as verify:
            self.assertEqual(probe.main(['--branch-check'], env), 0)
        verify.assert_called_once_with(TOKEN)
        self.assertNotIn('GA4_ACCOUNT_WIF_ACCESS_TOKEN', env)
        self.assertIn('account_read=confirmed; accessible_properties=target_listed; '
                      'account_direct_binding=direct_admin', out.getvalue())
        self.assertIn('effective_restrictions_not_fully_verified=true; ga4_writes=0', out.getvalue())
        self.assertEqual(err.getvalue(), '')
        for private in (TOKEN, PRIVATE_EMAIL, ACCOUNT, identity.SERVICE_ACCOUNT):
            self.assertNotIn(private, out.getvalue())

    def test_restrictions_and_missing_direct_binding_do_not_report_success(self):
        for binding in ('direct_admin_restricted', 'direct_admin_unknown_roles',
                        'target_not_directly_listed', 'direct_other_role', 'http_403'):
            out, err = io.StringIO(), io.StringIO()
            with self.subTest(binding=binding), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                    mock.patch.object(probe, 'verify', return_value=('account_parent_confirmed', 'confirmed', 'target_listed', binding)):
                self.assertEqual(probe.main(['--branch-check'], context()), 1)
            self.assertIn('account_direct_binding=' + binding, err.getvalue())
            self.assertIn('effective_restrictions_not_fully_verified=true', err.getvalue())
            self.assertEqual(out.getvalue(), '')

    def test_unconfirmed_accessible_property_list_is_not_success(self):
        for status in ('target_not_listed', 'http_403', 'pagination_limit', 'invalid_response'):
            out, err = io.StringIO(), io.StringIO()
            result = ('account_parent_confirmed', 'confirmed', status, 'direct_admin')
            with self.subTest(status=status), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                    mock.patch.object(probe, 'verify', return_value=result):
                self.assertEqual(probe.main(['--branch-check'], context()), 1)
            self.assertEqual(out.getvalue(), '')
            self.assertIn('accessible_properties=' + status, err.getvalue())

    def test_context_or_rerun_rejected_before_any_read_and_token_removed(self):
        cases = [('GITHUB_REF', 'refs/heads/main'), ('GITHUB_WORKFLOW_SHA', 'b' * 40),
                 ('GITHUB_REPOSITORY_ID', '1'), ('GITHUB_RUN_ATTEMPT', '2')]
        for key, value in cases:
            env = context()
            env[key] = value
            with self.subTest(key=key), contextlib.redirect_stderr(io.StringIO()), \
                    mock.patch.object(probe, 'verify') as verify:
                self.assertEqual(probe.main(['--branch-check'], env), 1)
                verify.assert_not_called()
            self.assertNotIn('GA4_ACCOUNT_WIF_ACCESS_TOKEN', env)
        env = context()
        with contextlib.redirect_stderr(io.StringIO()), mock.patch.object(probe, 'verify') as verify:
            self.assertEqual(probe.main([], env), 1)
            verify.assert_not_called()
        self.assertNotIn('GA4_ACCOUNT_WIF_ACCESS_TOKEN', env)

    def test_untrusted_result_or_exception_never_reaches_logs(self):
        cases = [mock.Mock(return_value=('account_parent_confirmed', 'confirmed', 'target_listed', PRIVATE_EMAIL)),
                 mock.Mock(return_value=('account_parent_confirmed', 'confirmed', 'target_listed', TOKEN)),
                 mock.Mock(side_effect=RuntimeError(PRIVATE_EMAIL + TOKEN))]
        for fake in cases:
            out, err = io.StringIO(), io.StringIO()
            with self.subTest(fake=fake), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                    mock.patch.object(probe, 'verify', fake):
                self.assertEqual(probe.main(['--branch-check'], context()), 1)
            self.assertNotIn(PRIVATE_EMAIL, out.getvalue() + err.getvalue())
            self.assertNotIn(TOKEN, out.getvalue() + err.getvalue())
            self.assertIn('status=unconfirmed; ga4_writes=0', err.getvalue())

    def test_workflow_is_separate_opt_in_readonly_and_rejects_rerun(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-users-probe.yml').read_text(encoding='utf-8')
        input_block = workflow.split('      test_ga4_account:', 1)[1].split('      test_gsc:', 1)[0]
        self.assertIn('default: false', input_block)
        self.assertIn("inputs.test_ga4_account == true && github.run_attempt != '1'", workflow)
        start = workflow.index('      - name: Obtain a short-lived token for GA4 account verification')
        end = workflow.index('  # One-off diagnostic', start)
        block = workflow[start:end]
        self.assertIn("inputs.test_ga4_account == true && github.run_attempt == '1'", block)
        self.assertIn('https://www.googleapis.com/auth/analytics.readonly', block)
        self.assertIn('https://www.googleapis.com/auth/analytics.manage.users.readonly', block)
        self.assertNotIn('https://www.googleapis.com/auth/analytics.edit', block)
        self.assertNotIn('https://www.googleapis.com/auth/analytics.manage.users\n', block)
        self.assertIn('create_credentials_file: false', block)
        self.assertIn('export_environment_variables: false', block)
        self.assertIn('analytics_ga4_account_wif_read.py --branch-check', block)
        self.assertNotIn('upload-artifact', block)
        self.assertNotIn('TELEGRAM', block)
        oauth_job = workflow.split('  existing_oauth_branch_probe:', 1)[1]
        self.assertIn('inputs.test_ga4_account != true', oauth_job)


if __name__ == '__main__':
    unittest.main()
