"""Offline privacy and safety tests for the opt-in existing OAuth diagnostic."""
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
import google_oauth_capability_probe as probe

TOKEN = 'synthetic-token-never-log'
SECRET = 'synthetic-client-secret-never-log'
PRIVATE_EMAIL = 'other-person-private@example.invalid'
ACCOUNT = 'accounts/123456789'


class Response:
    def __init__(self, obj):
        self.raw = obj if isinstance(obj, bytes) else json.dumps(obj).encode('utf-8')

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, limit):
        return self.raw[:limit]


def context():
    repo = '965910-bit/' + 'Pani' + 'bratsky-Dmitry'
    ref = 'refs/heads/arena/7898143a-' + 'pani' + 'bratsky-dmitry'
    return {
        'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REF': ref,
        'GITHUB_REPOSITORY': repo,
        'GITHUB_REPOSITORY_ID': '1102759388',
        'GITHUB_REPOSITORY_OWNER_ID': '243865161',
        'GITHUB_WORKFLOW_REF': repo + '/.github/workflows/analytics-ga4-users-probe.yml@' + ref,
        'GITHUB_SHA': 'a' * 40,
        'GITHUB_WORKFLOW_SHA': 'a' * 40,
        'GITHUB_RUN_ATTEMPT': '1',
        'GOOGLE_EXISTING_CREDENTIALS_PROBE': 'true',
    }


def page(bindings=None, next_page=''):
    out = {'accessBindings': bindings or []}
    if next_page:
        out['nextPageToken'] = next_page
    return out


def binding(user, *roles):
    return {'user': user, 'roles': list(roles)}


class OAuthTests(unittest.TestCase):
    def test_missing_and_partial_secrets_do_not_call_network(self):
        opener = mock.Mock(side_effect=AssertionError('network called'))
        for values in [('', '', ''), ('id', SECRET, ''), ('id\n', SECRET, 'refresh')]:
            self.assertEqual(probe.refresh(values, opener=opener), ('not_configured', None, None))
        opener.assert_not_called()

    def test_refresh_only_posts_credentials_to_google_with_no_requested_scope(self):
        requests = []
        def opener(req, timeout):
            requests.append((req, timeout))
            return Response({'access_token': TOKEN, 'scope': 'https://www.googleapis.com/auth/cloud-platform https://www.googleapis.com/auth/analytics.readonly'})
        status, token, scopes = probe.refresh(('id', SECRET, 'refresh-token'), opener=opener)
        self.assertEqual((status, token), ('ok', TOKEN))
        self.assertTrue(probe.has_scope(scopes, 'cloud-platform'))
        self.assertEqual(len(requests), 1)
        req, timeout = requests[0]
        self.assertEqual(req.full_url, probe.TOKEN_URL)
        self.assertEqual(req.get_method(), 'POST')
        self.assertEqual(timeout, 20)
        self.assertEqual(urllib.parse.parse_qs(req.data.decode()), {
            'client_id': ['id'], 'client_secret': [SECRET], 'refresh_token': ['refresh-token'],
            'grant_type': ['refresh_token'],
        })

    def test_missing_scope_is_unknown_not_denial(self):
        status, token, scopes = probe.refresh(('id', SECRET, 'refresh'), opener=lambda *_a, **_k: Response({'access_token': TOKEN}))
        self.assertEqual((status, token, scopes), ('ok', TOKEN, None))
        self.assertEqual(probe.scope_flag(scopes, 'cloud-platform'), 'unknown')

    def test_invalid_success_never_returns_an_untrusted_token(self):
        values = [b'{"access_token":"one","access_token":"two"}', b'not-json',
                  {'access_token': 'x\nsecret'}, {'access_token': TOKEN, 'scope': 'x\nsecret'},
                  b'{' + b'x' * (probe.MAX_OAUTH_BODY + 1)]
        for value in values:
            with self.subTest(value=str(value)[:40]):
                self.assertEqual(probe.refresh(('id', SECRET, 'refresh'), opener=lambda *_a, **_k: Response(value)),
                                 ('invalid_response', None, None))

    def test_oauth_error_is_allowlisted_not_raw_provider_text(self):
        def failure(code, body):
            def opener(req, timeout):
                raise urllib.error.HTTPError(req.full_url, code, 'secret: ' + SECRET, {}, io.BytesIO(body))
            return opener
        self.assertEqual(probe.refresh(('id', SECRET, 'refresh'), opener=failure(400, b'{"error":"invalid_grant","error_description":"private"}')),
                         ('invalid_grant', None, None))
        self.assertEqual(probe.refresh(('id', SECRET, 'refresh'), opener=failure(400, ('{"error":"' + SECRET + '"}').encode())),
                         ('http_400', None, None))
        self.assertEqual(probe.refresh(('id', SECRET, 'refresh'), opener=failure(302, b'{}')),
                         ('http_other', None, None))
        self.assertEqual(probe.refresh(('id', SECRET, 'refresh'), opener=failure(503, b'not-json')),
                         ('http_5xx', None, None))

    def test_transport_failure_is_classified(self):
        def opener(*_a, **_k):
            raise urllib.error.URLError(SECRET)
        self.assertEqual(probe.refresh(('id', SECRET, 'refresh'), opener=opener),
                         ('network_or_unconfirmed', None, None))

    def test_redirect_handler_does_not_follow_redirects(self):
        self.assertIsNone(probe.NoRedirect().redirect_request(None, None, 302, 'Found', {}, 'https://example.invalid'))


class ReadChecks(unittest.TestCase):
    def test_get_uses_bearer_header_get_and_bounded_read(self):
        calls = []
        def opener(req, timeout):
            calls.append((req, timeout))
            return Response({'name': 'test'})
        url = 'https://iam.googleapis.com/v1/projects/test'
        self.assertEqual(probe._get(url, TOKEN, opener=opener), {'name': 'test'})
        req, timeout = calls[0]
        self.assertEqual((req.full_url, req.get_method(), req.data, timeout), (url, 'GET', None, 20))
        self.assertEqual(req.get_header('Authorization'), 'Bearer ' + TOKEN)
        self.assertNotIn(TOKEN, req.full_url)

    def test_get_rejects_bad_token_and_duplicate_json_fields(self):
        opener = mock.Mock(side_effect=AssertionError('unexpected network'))
        with self.assertRaises(probe.ProbeFailure):
            probe._get('https://iam.googleapis.com/v1/', 'bad\ntoken', opener=opener)
        opener.assert_not_called()
        with self.assertRaises(probe.ProbeFailure) as result:
            probe._get('https://iam.googleapis.com/v1/', TOKEN,
                       opener=lambda *_a, **_k: Response(b'{"a":1,"a":2}'))
        self.assertEqual(result.exception.code, 'invalid_response')

    def test_get_classifies_http_without_reading_error_body(self):
        class NoRead(io.BytesIO):
            def read(self, *_args):
                raise AssertionError('error body read')
        def opener(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 403, PRIVATE_EMAIL, {}, NoRead(b'private'))
        with self.assertRaises(probe.ProbeFailure) as result:
            probe._get('https://iam.googleapis.com/v1/', TOKEN, opener=opener)
        self.assertEqual(result.exception.code, 'http_403')
        self.assertNotIn(PRIVATE_EMAIL, str(result.exception))

    def test_exact_property_and_account_parent(self):
        calls = []
        def fetch(url, token):
            calls.append(url)
            return {'name': probe.PROPERTY, 'parent': ACCOUNT, 'account': ACCOUNT}
        self.assertEqual(probe.property_parent(TOKEN, fetch=fetch), ('account_parent_confirmed', ACCOUNT))
        self.assertIn('fields=name,parent,account', calls[0])
        self.assertEqual(probe.property_parent(TOKEN, fetch=lambda *_: {'name': probe.PROPERTY, 'parent': 'properties/111', 'account': ACCOUNT}),
                         ('account_confirmed_for_subproperty', ACCOUNT))
        self.assertEqual(probe.property_parent(TOKEN, fetch=lambda *_: {'name': probe.PROPERTY, 'parent': 'properties/111'}),
                         ('property_parent_only', None))
        self.assertEqual(probe.property_parent(TOKEN, fetch=lambda *_: {'name': probe.PROPERTY, 'parent': ACCOUNT, 'account': 'accounts/987'}),
                         ('invalid_response', None))
        self.assertEqual(probe.property_parent(TOKEN, fetch=lambda *_: {'name': 'properties/999', 'parent': ACCOUNT}),
                         ('invalid_response', None))

    def test_private_access_bindings_are_compared_in_memory_only(self):
        calls = []
        pages = iter([page([binding(PRIVATE_EMAIL, 'predefinedRoles/admin')], 'next'),
                      page([binding(probe.SERVICE_ACCOUNT.upper(), 'predefinedRoles/admin')])])
        def fetch(url, token):
            calls.append(url)
            return next(pages)
        self.assertEqual(probe.access_bindings(TOKEN, ACCOUNT, fetch=fetch), 'direct_admin')
        self.assertEqual(len(calls), 2)
        for url in calls:
            self.assertNotIn(PRIVATE_EMAIL, url)
            self.assertEqual(urllib.parse.urlsplit(url).hostname, 'analyticsadmin.googleapis.com')
            self.assertIn('fields=accessBindings%28user%2Croles%29%2CnextPageToken', url)
        self.assertEqual(probe.access_bindings(TOKEN, probe.PROPERTY, fetch=lambda *_: page([binding(probe.SERVICE_ACCOUNT, 'predefinedRoles/editor')])),
                         'direct_other_role')
        self.assertEqual(probe.access_bindings(TOKEN, ACCOUNT, fetch=lambda *_: page([binding(PRIVATE_EMAIL, 'predefinedRoles/admin')])),
                         'target_not_directly_listed')

    def test_direct_admin_data_restrictions_and_unknown_roles_are_not_hidden(self):
        admin = 'predefinedRoles/admin'
        for role in ('predefinedRoles/no-cost-data', 'predefinedRoles/no-revenue-data'):
            with self.subTest(role=role):
                rows = page([binding(probe.SERVICE_ACCOUNT, admin, role)])
                self.assertEqual(probe.access_bindings(TOKEN, ACCOUNT, fetch=lambda *_: rows),
                                 'direct_admin_restricted')
        unknown = page([binding(probe.SERVICE_ACCOUNT, admin, 'newRole/synthetic')])
        self.assertEqual(probe.access_bindings(TOKEN, ACCOUNT, fetch=lambda *_: unknown),
                         'direct_admin_unknown_roles')
        documented = page([binding(probe.SERVICE_ACCOUNT, admin, 'predefinedRoles/viewer')])
        self.assertEqual(probe.access_bindings(TOKEN, ACCOUNT, fetch=lambda *_: documented),
                         'direct_admin')

    def test_access_bindings_fail_closed_on_duplicates_and_pagination(self):
        duplicate = page([binding(probe.SERVICE_ACCOUNT, 'predefinedRoles/admin'),
                          binding(probe.SERVICE_ACCOUNT, 'predefinedRoles/admin')])
        self.assertEqual(probe.access_bindings(TOKEN, ACCOUNT, fetch=lambda *_: duplicate), 'duplicate_target')
        self.assertEqual(probe.access_bindings(TOKEN, ACCOUNT, fetch=lambda *_: page([], 'same')), 'pagination_error')
        self.assertEqual(probe.access_bindings(TOKEN, ACCOUNT, fetch=lambda *_: {'accessBindings': [], 'unrequested': PRIVATE_EMAIL}), 'invalid_response')
        self.assertEqual(probe.access_bindings(TOKEN, ACCOUNT, fetch=lambda *_: page([], 'bad\nvalue')), 'invalid_response')
        self.assertEqual(probe.access_bindings(TOKEN, 'accounts/1/../../other', fetch=lambda *_: {}), 'invalid_parent')

    def test_search_console_role_requires_matching_site(self):
        self.assertEqual(probe.gsc_role(TOKEN, fetch=lambda *_: {'siteUrl': probe.SITE, 'permissionLevel': 'siteOwner'}), 'owner')
        self.assertEqual(probe.gsc_role(TOKEN, fetch=lambda *_: {'siteUrl': 'different-site', 'permissionLevel': 'siteOwner'}), 'invalid_response')
        self.assertEqual(probe.gsc_role(TOKEN, fetch=lambda *_: {'siteUrl': probe.SITE, 'permissionLevel': PRIVATE_EMAIL}), 'invalid_response')

    def test_cloud_identity_and_wif_resource_are_exact(self):
        project = {'projectId': probe.PROJECT, 'projectNumber': probe.PROJECT_NUMBER, 'lifecycleState': 'ACTIVE'}
        self.assertEqual(probe.cloud_project(TOKEN, fetch=lambda *_: project), 'confirmed')
        self.assertEqual(probe.cloud_project(TOKEN, fetch=lambda *_: {**project, 'projectNumber': '42'}), 'invalid_or_inactive')
        self.assertEqual(probe.cloud_resource(TOKEN, probe.POOL, fetch=lambda *_: {'name': probe.POOL, 'state': 'ACTIVE'}), 'active')
        self.assertEqual(probe.cloud_resource(TOKEN, probe.POOL, fetch=lambda *_: {'name': probe.POOL, 'state': 'ACTIVE', 'disabled': True}), 'inactive')
        self.assertEqual(probe.cloud_resource(TOKEN, 'projects/other', fetch=lambda *_: {}), 'invalid_target')


class FullDiagnostic(unittest.TestCase):
    def test_multiple_scopes_read_only_known_endpoints_and_no_users_returned(self):
        env = {}
        for label, prefix in probe.SETS:
            env.update({prefix + 'CLIENT_ID': label, prefix + 'CLIENT_SECRET': SECRET, prefix + 'REFRESH_TOKEN': 'refresh'})
        def refresh(values):
            if values[0] == 'ga4':
                return 'ok', TOKEN, frozenset({probe.SCOPES_PREFIX + 'analytics.edit', probe.SCOPES_PREFIX + 'cloud-platform'})
            if values[0] == 'ga4_users':
                return 'ok', TOKEN, frozenset({probe.SCOPES_PREFIX + 'analytics.manage.users'})
            if values[0] == 'ga4_reports':
                return 'ok', TOKEN, frozenset({probe.SCOPES_PREFIX + 'webmasters.readonly'})
            return 'not_configured', None, None
        requests = []
        def fetch(url, token):
            requests.append(url)
            self.assertEqual(token, TOKEN)
            if url.startswith('https://analyticsadmin.googleapis.com/v1beta/'):
                return {'name': probe.PROPERTY, 'parent': ACCOUNT}
            if '/accessBindings?' in url:
                return page([binding(PRIVATE_EMAIL, 'predefinedRoles/admin'), binding(probe.SERVICE_ACCOUNT, 'predefinedRoles/admin')])
            if url.startswith('https://cloudresourcemanager.googleapis.com/'):
                return {'projectId': probe.PROJECT, 'projectNumber': probe.PROJECT_NUMBER, 'lifecycleState': 'ACTIVE'}
            if url.startswith('https://iam.googleapis.com/'):
                name = urllib.parse.urlsplit(url).path[len('/v1/'):]
                return {'name': name, 'state': 'ACTIVE'}
            if url.startswith('https://www.googleapis.com/webmasters/'):
                return {'siteUrl': probe.SITE, 'permissionLevel': 'siteOwner'}
            raise AssertionError('unexpected URL')
        results = probe.diagnose(env, refresh_grant=refresh, fetch=fetch)
        probe._validate_results(results)
        rows = dict(results)
        self.assertEqual(rows['ga4']['cloud_project'], 'confirmed')
        self.assertEqual(rows['ga4']['wif_provider'], 'active')
        self.assertEqual(rows['ga4']['ga4_property'], 'account_parent_confirmed')
        self.assertEqual(rows['ga4_users']['ga4_account_binding'], 'direct_admin')
        self.assertEqual(rows['ga4_users']['ga4_property_binding'], 'direct_admin')
        self.assertEqual(rows['ga4_reports']['gsc'], 'owner')
        self.assertNotIn(PRIVATE_EMAIL, str(results))
        self.assertNotIn(ACCOUNT, str(results))
        self.assertNotIn(TOKEN, str(results))
        self.assertTrue(all(not key.startswith(('SCM_GA4_', 'SCM_GSC_', 'SCM_GTM_', 'SCM_BQ_')) for key in env))
        self.assertTrue(all(urllib.parse.urlsplit(url).scheme == 'https' and not urllib.parse.urlsplit(url).username for url in requests))
        self.assertFalse(any(TOKEN in url or PRIVATE_EMAIL in url or SECRET in url for url in requests))

    def test_scope_absent_causes_bounded_checks_not_false_denial(self):
        results = probe.diagnose({}, refresh_grant=lambda values: ('ok', TOKEN, None),
                                 fetch=lambda *_: (_ for _ in ()).throw(probe.ProbeFailure('http_403')))
        probe._validate_results(results)
        for _, row in results:
            self.assertEqual(row['cloud_scope'], 'unknown')
            self.assertEqual(row['ga4_property'], 'http_403')
            self.assertEqual(row['wif_pool'], 'http_403')
            self.assertEqual(row['gsc'], 'http_403')
            self.assertEqual(row['ga4_account_binding'], 'account_parent_unconfirmed')

    def test_no_provider_values_can_reach_public_output(self):
        env = context()
        clean = [(label, {'oauth': 'not_configured'}) for label, _ in probe.SETS]
        bad = [(label, {'oauth': PRIVATE_EMAIL}) for label, _ in probe.SETS]
        for result, expected in [(clean, 0), (bad, 1)]:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch.object(probe, 'diagnose', return_value=result):
                self.assertEqual(probe.main(env.copy()), expected)
            self.assertNotIn(PRIVATE_EMAIL, out.getvalue() + err.getvalue())
            self.assertNotIn(TOKEN, out.getvalue() + err.getvalue())
            self.assertNotIn(SECRET, out.getvalue() + err.getvalue())
            self.assertIn('settings_writes=0', out.getvalue() + err.getvalue())
        for key in ('GITHUB_EVENT_NAME', 'GITHUB_REF', 'GITHUB_REPOSITORY_ID', 'GITHUB_REPOSITORY_OWNER_ID',
                    'GITHUB_WORKFLOW_SHA', 'GITHUB_RUN_ATTEMPT', 'GOOGLE_EXISTING_CREDENTIALS_PROBE'):
            bad_env = env.copy(); bad_env[key] = 'wrong'
            with self.subTest(key=key), contextlib.redirect_stderr(io.StringIO()), mock.patch.object(probe, 'diagnose') as call:
                self.assertEqual(probe.main(bad_env), 1)
                call.assert_not_called()

    def test_workflow_has_explicit_opt_in_no_old_gsc_or_oidc_privilege(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-users-probe.yml').read_text(encoding='utf-8')
        job = workflow.split('  existing_oauth_branch_probe:', 1)[1]
        self.assertIn('inputs.test_existing_google_oauth == true', job)
        self.assertIn("github.run_attempt == '1'", job)
        self.assertIn('ref: ${{ github.workflow_sha }}', job)
        self.assertIn('persist-credentials: false', job)
        self.assertNotIn('id-token: write', job)
        self.assertNotIn('SCM_WM_GOOGLE_REFRESH_TOKEN', job)
        self.assertNotIn('SCM_GSC_REPORT_', job)
        self.assertNotIn('upload-artifact', job)
        self.assertNotIn('TELEGRAM', job)


if __name__ == '__main__':
    unittest.main()
