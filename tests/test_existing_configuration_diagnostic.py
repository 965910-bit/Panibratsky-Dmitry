"""Read-only configuration diagnostics: no real credentials or provider requests."""
import base64
import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import existing_configuration_diagnostic as diagnostic
from recipient_fixture import synthetic_policy

TOKEN = '12345:EXAMPLE_report_token'
CHAT = '123456789'
APP_ID = '1098765'
KEY = 'synthetic-app-private-key'
REPOSITORY = '965910-bit/example-repo'


def env():
    return {'GITHUB_REPOSITORY_ID': diagnostic.REPOSITORY_ID, 'GITHUB_REPOSITORY': REPOSITORY,
            'GITHUB_REF': 'refs/heads/main', 'GITHUB_EVENT_NAME': 'workflow_dispatch',
            'TELEGRAM_REPORT_BOT_TOKEN': TOKEN, 'TELEGRAM_REPORT_CHAT_ID': CHAT,
            'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true', 'SCM_DEMAND_REPORTS_OWNER_CONFIRMED': 'true',
            'SCM_WEBMASTER_AUTOMATION': '1', 'SCM_PUBLICATION_APP_ID': APP_ID,
            'SCM_PUBLICATION_APP_PRIVATE_KEY': KEY}


def installation(permissions):
    return {'app_id': int(APP_ID), 'account': {'login': '965910-bit'}, 'permissions': permissions}


class ExistingConfigurationTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(diagnostic.telegram_report.report_recipient, 'POLICY', synthetic_policy(TOKEN, CHAT))
        patch.start()
        self.addCleanup(patch.stop)

    def test_config_classifies_approval_and_flag_separately_without_network(self):
        with mock.patch.object(diagnostic.telegram_report, 'verify_private') as verify, \
                mock.patch.object(diagnostic.telegram_report, 'send') as send:
            state = diagnostic.report_configuration(env())
        self.assertEqual(state, {'report_pair': 'configured', 'private_approval': 'matches',
                                 'private_pause': 'not_paused', 'demand_approval': 'matches',
                                 'demand_pause': 'not_paused', 'webmaster_automation': 'enabled'})
        verify.assert_not_called()
        send.assert_not_called()
        self.assertNotIn(TOKEN, str(state))
        self.assertNotIn(CHAT, str(state))

    def test_binding_and_independent_pauses_are_classified_separately(self):
        state = diagnostic.report_configuration({**env(), 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'false'})
        self.assertEqual(state['private_approval'], 'matches')
        self.assertEqual(state['private_pause'], 'paused')
        self.assertEqual(state['demand_approval'], 'matches')
        self.assertEqual(state['demand_pause'], 'not_paused')
        for changes in ({'TELEGRAM_REPORT_CHAT_ID': '123456788'},
                        {'TELEGRAM_REPORT_BOT_TOKEN': '12345:OTHER_token'}):
            with self.subTest(changes=changes):
                state = diagnostic.report_configuration({**env(), **changes})
                self.assertEqual(state['report_pair'], 'configured')
                self.assertEqual(state['private_approval'], 'blocked')
                self.assertEqual(state['demand_approval'], 'blocked')
        state = diagnostic.report_configuration({**env(), 'TELEGRAM_REPORT_CHAT_ID': '@not-private'})
        self.assertEqual(state['report_pair'], 'missing_or_invalid')
        self.assertEqual(state['private_approval'], 'blocked')

    def test_actual_installation_grants_are_classified_not_modified(self):
        sign = mock.Mock(return_value='signed-jwt')
        fetch = mock.Mock(return_value=installation({'secrets': 'write', 'actions_variables': 'read',
                                                     'pages': 'write', 'administration': 'read'}))
        self.assertEqual(diagnostic.app_permissions(env(), sign=sign, fetch=fetch),
                         {'app': 'confirmed', 'secrets_permission': 'write', 'variables_permission': 'read',
                          'pages_permission': 'write', 'administration_permission': 'read'})
        sign.assert_called_once_with(APP_ID, KEY)
        fetch.assert_called_once_with('signed-jwt', REPOSITORY)
        result = diagnostic.app_permissions(env(), sign=sign, fetch=lambda *_: installation({}))
        self.assertEqual(result['secrets_permission'], 'not_listed')
        self.assertEqual(result['variables_permission'], 'not_listed')
        self.assertEqual(result['pages_permission'], 'not_listed')
        self.assertEqual(result['administration_permission'], 'not_listed')

    def test_app_errors_and_mismatched_identities_fail_closed_without_details(self):
        for response in [installation({'secrets': 'admin'}),
                         {'app_id': 123, 'account': {'login': '965910-bit'}, 'permissions': {}},
                         {'app_id': int(APP_ID), 'account': {'login': 'other'}, 'permissions': {}},
                         {'message': 'synthetic-sensitive-response'}]:
            with self.subTest(response=response):
                result = diagnostic.app_permissions(env(), sign=lambda *_: 'jwt', fetch=lambda *_: response)
                if response.get('permissions') == {'secrets': 'admin'}:
                    self.assertEqual(result['secrets_permission'], 'unrecognized')
                else:
                    self.assertEqual(result['app'], 'unconfirmed')
                self.assertNotIn('synthetic-sensitive-response', str(result))
        result = diagnostic.app_permissions(env(), sign=mock.Mock(side_effect=RuntimeError(KEY)))
        self.assertEqual(result['app'], 'unconfirmed')
        self.assertNotIn(KEY, str(result))
        fetch = mock.Mock()
        result = diagnostic.app_permissions({**env(), 'SCM_PUBLICATION_APP_PRIVATE_KEY': ''}, fetch=fetch)
        self.assertEqual(result['app'], 'not_available')
        fetch.assert_not_called()

    def test_http_request_is_fixed_get_with_no_query_and_bounded_response(self):
        class FakeResponse:
            def __enter__(self):
                return self
            def __exit__(self, *_):
                pass
            def read(self, size):
                self.size = size
                return json.dumps(installation({})).encode()

        response = FakeResponse()
        opener = mock.Mock(return_value=response)
        result = diagnostic._installation('synthetic-jwt', REPOSITORY, opener=opener)
        request = opener.call_args.args[0]
        self.assertEqual(request.full_url, 'https://api.github.com/repos/' + REPOSITORY + '/installation')
        self.assertEqual(request.get_method(), 'GET')
        self.assertEqual(request.get_header('Authorization'), 'Bearer synthetic-jwt')
        self.assertEqual(opener.call_args.kwargs['timeout'], 15)
        self.assertEqual(response.size, diagnostic.MAX_RESPONSE + 1)
        self.assertEqual(result['app_id'], int(APP_ID))
        for bad in ('other/repo', '965910-bit/..', '965910-bit/repo?x=1',
                    '965910-bit/repo/extra', '965910-bit/repo#fragment'):
            with self.subTest(repository=bad), self.assertRaises(ValueError):
                diagnostic._installation('synthetic-jwt', bad, opener=opener)
        self.assertEqual(opener.call_count, 1)

    def test_main_logs_only_fixed_categories_and_never_sends(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {**env(), 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'false'}, clear=True), \
                mock.patch.object(diagnostic, '_installation') as unused, \
                mock.patch.object(diagnostic, 'app_permissions', return_value={
                    'app': 'confirmed', 'secrets_permission': 'not_listed', 'variables_permission': 'not_listed'}), \
                mock.patch.object(diagnostic.telegram_report, 'send') as send, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(diagnostic.main(), 0)
        self.assertIn('private_approval=matches', out.getvalue())
        self.assertIn('private_pause=paused', out.getvalue())
        self.assertIn('ownership_and_delivery_not_tested', out.getvalue())
        for value in (TOKEN, CHAT, KEY, APP_ID):
            self.assertNotIn(value, out.getvalue() + err.getvalue())
        unused.assert_not_called()
        send.assert_not_called()

    def test_only_manual_main_with_verified_repository_identity_can_run(self):
        for key, value in [('GITHUB_REF', 'refs/heads/feature'), ('GITHUB_EVENT_NAME', 'schedule'),
                           ('GITHUB_REPOSITORY_ID', 'other'), ('GITHUB_REPOSITORY', 'other/repo')]:
            with self.subTest(key=key), mock.patch.dict(os.environ, {**env(), key: value}, clear=True), \
                    mock.patch.object(diagnostic, 'app_permissions') as app, \
                    mock.patch.object(diagnostic, 'report_configuration') as report, \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(diagnostic.main(), 1)
                app.assert_not_called()
                report.assert_not_called()

    def test_workflow_limits_detailed_check_to_manual_main_and_never_publishes(self):
        text = (ROOT / '.github/workflows/automation-readiness.yml').read_text(encoding='utf-8')
        self.assertIn('diagnose_existing:', text)
        self.assertIn("github.event_name == 'workflow_dispatch'", text)
        self.assertIn("github.ref == 'refs/heads/main'", text)
        self.assertIn('scripts/existing_configuration_diagnostic.py', text)
        self.assertIn('persist-credentials: false', text)
        self.assertNotIn('actions/upload-artifact', text)
        self.assertNotIn('issues: write', text)

    def test_jwt_signature_and_lifetime_with_temporary_key(self):
        try:
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import padding, rsa
        except ImportError:
            self.skipTest('cryptography is only required for the detailed workflow')
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
        jwt = diagnostic.app_jwt(APP_ID, pem, now=1000)
        header, payload, signature = jwt.split('.')
        def decode(part):
            return base64.urlsafe_b64decode(part + '=' * (-len(part) % 4))
        self.assertEqual(json.loads(decode(header)), {'alg': 'RS256', 'typ': 'JWT'})
        self.assertEqual(json.loads(decode(payload)), {'iat': 940, 'exp': 1480, 'iss': APP_ID})
        key.public_key().verify(decode(signature), (header + '.' + payload).encode(),
                                padding.PKCS1v15(), hashes.SHA256())
        with self.assertRaises(ValueError):
            diagnostic.app_jwt('non-numeric-id', pem)


if __name__ == '__main__':
    unittest.main()
