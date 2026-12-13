"""Offline tests for staged, read-only Search Console reconnection."""
import contextlib
import io
import json
import os
import sys
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import webmaster_google_reports_connect as c

CLIENT = 'synthetic-client-id'
SECRET = 'synthetic-client-secret'
ACCESS = 'synthetic-access-token'
REFRESH = 'synthetic-refresh-token'
CODE = 'synthetic-private-code'
UNRELATED = 'synthetic-unrelated-site'
DOMAIN_URL = c.GOOGLE_API + '/sites/' + urllib.parse.quote(c.DOMAIN_PROPERTY, safe='')


class Response:
    def __init__(self, payload):
        self.data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.limit = None
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self, limit):
        self.limit = limit
        return self.data[:limit]


def response(**changes):
    return {'scope': c.READONLY_SCOPE, 'token_type': 'Bearer', 'access_token': ACCESS,
            'refresh_token': REFRESH, **changes}


class ExchangeTests(unittest.TestCase):
    def test_exact_readonly_scope_fixed_endpoint_and_no_secrets_logged(self):
        result = Response(response())
        opener = mock.Mock(return_value=result)
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(c.exchange_readonly(CODE, 'http://127.0.0.1:123/callback', CLIENT, SECRET,
                                                 'verifier', opener=opener), (ACCESS, REFRESH))
        request = opener.call_args.args[0]
        self.assertEqual(request.full_url, c.google.TOKEN)
        self.assertEqual(request.get_method(), 'POST')
        body = urllib.parse.parse_qs(request.data.decode())
        self.assertEqual(body['grant_type'], ['authorization_code'])
        self.assertEqual(body['code_verifier'], ['verifier'])
        self.assertEqual(opener.call_args.kwargs['timeout'], 20)
        self.assertEqual(result.limit, c.MAX_RESPONSE + 1)
        for value in (CLIENT, SECRET, ACCESS, REFRESH, CODE):
            self.assertNotIn(value, out.getvalue() + err.getvalue())
        with mock.patch('urllib.request.build_opener') as builder:
            builder.return_value.open.return_value = Response(response())
            c.exchange_readonly(CODE, 'http://127.0.0.1:123/callback', CLIENT, SECRET, 'verifier')
            self.assertIs(builder.call_args.args[0], c.google.NoRedirect)

    def test_rejects_broader_missing_or_invalid_scope_and_bad_tokens(self):
        invalid = [response(scope=c.READONLY_SCOPE + ' https://www.googleapis.com/auth/webmasters'),
                   response(scope=''), response(scope=None), response(access_token=''),
                   response(refresh_token='bad\nheader'), response(token_type='invalid'),
                   b'not-json', b'x' * 20000]
        for payload in invalid:
            with self.subTest(payload=type(payload).__name__), self.assertRaises(c.google.SetupError):
                c.exchange_readonly(CODE, 'http://127.0.0.1:123/callback', CLIENT, SECRET,
                                    'verifier', opener=mock.Mock(return_value=Response(payload)))
        with self.assertRaises(c.google.SetupError):
            c.exchange_readonly(CODE, 'http://127.0.0.1:123/callback', CLIENT, SECRET, 'verifier',
                                opener=mock.Mock(side_effect=TimeoutError(SECRET)))

    def test_auth_url_requests_exact_readonly_scope(self):
        with mock.patch.object(c.google, 'SCOPE', c.READONLY_SCOPE):
            url = c.google.auth_url(CLIENT, 'http://127.0.0.1:123/callback', 'state', 'challenge')
        parsed = urllib.parse.urlsplit(url)
        query = urllib.parse.parse_qs(parsed.query)
        self.assertEqual(parsed.scheme + '://' + parsed.netloc + parsed.path, c.google.AUTH)
        self.assertEqual(query['scope'], [c.READONLY_SCOPE])
        self.assertEqual(query['code_challenge_method'], ['S256'])
        self.assertEqual(query['access_type'], ['offline'])


class SiteTests(unittest.TestCase):
    def test_only_fixed_gets_and_no_private_site_list_output(self):
        calls = []
        def request(url, token, scheme, body=None):
            calls.append((url, token, scheme, body))
            self.assertIsNone(body)
            if url.endswith('/sites'):
                return {'siteEntry': [{'siteUrl': UNRELATED, 'permissionLevel': 'siteOwner'},
                                      {'siteUrl': c.SITE, 'permissionLevel': 'siteFullUser'},
                                      {'siteUrl': c.DOMAIN_PROPERTY, 'permissionLevel': 'siteOwner'}]}
            self.assertEqual(url, DOMAIN_URL)
            return {'siteUrl': c.DOMAIN_PROPERTY, 'permissionLevel': 'siteOwner'}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertTrue(c.verify_site(ACCESS, request=request))
        self.assertEqual([call[0] for call in calls], [c.GOOGLE_API + '/sites', DOMAIN_URL])
        self.assertEqual(out.getvalue(), '')
        self.assertNotIn(UNRELATED, out.getvalue())

    def test_prefix_only_or_inaccessible_domain_is_distinguished(self):
        prefix = {'siteEntry': [{'siteUrl': c.SITE, 'permissionLevel': 'siteFullUser'}]}
        self.assertFalse(c.verify_site(ACCESS, request=lambda *_: prefix))
        def request(url, *_):
            if url.endswith('/sites'):
                return {'siteEntry': [{'siteUrl': c.DOMAIN_PROPERTY, 'permissionLevel': 'siteOwner'}]}
            raise RuntimeError('private provider response')
        self.assertFalse(c.verify_site(ACCESS, request=request))

    def test_wrong_unverified_ambiguous_or_invalid_properties_block_storage(self):
        invalid = [None, {'siteEntry': []}, {'siteEntry': 'bad'},
                   {'siteEntry': [{'siteUrl': UNRELATED, 'permissionLevel': 'siteOwner'}]},
                   {'siteEntry': [{'siteUrl': c.SITE, 'permissionLevel': 'siteUnverifiedUser'}]},
                   {'siteEntry': [{'siteUrl': c.SITE, 'permissionLevel': 'siteOwner'},
                                  {'siteUrl': c.SITE, 'permissionLevel': 'siteOwner'}]}]
        for payload in invalid:
            with self.subTest(payload=payload), self.assertRaises(c.google.SetupError):
                c.verify_site(ACCESS, request=lambda *_: payload)
        with self.assertRaises(c.google.SetupError):
            c.verify_site(ACCESS, request=mock.Mock(side_effect=RuntimeError(SECRET)))


class OwnerFlowTests(unittest.TestCase):
    def test_owner_confirmations_stage_new_secrets_without_enabling_reports(self):
        old_scope, old_names = c.google.SCOPE, c.google.SECRET_NAMES
        def receive(*args):
            self.assertEqual(c.google.SCOPE, c.READONLY_SCOPE)
            self.assertEqual(c.google.SECRET_NAMES, c.REPORT_SECRET_NAMES)
            return CODE, 'http://127.0.0.1:123/callback'
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch('builtins.input', side_effect=['ДА', 'СОХРАНИТЬ']), \
                mock.patch.object(c.google, 'load_desktop_client', return_value=(CLIENT, SECRET)), \
                mock.patch.object(c, 'check_destination', return_value='owner/repo') as check, \
                mock.patch.object(c.google, 'pkce', return_value=('verifier', 'challenge')), \
                mock.patch.object(c.google, 'receive_code', side_effect=receive), \
                mock.patch.object(c, 'exchange_readonly', return_value=(ACCESS, REFRESH)), \
                mock.patch.object(c, 'verify_site', return_value=True), \
                mock.patch.object(c.google, 'gh_store') as store, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(c.main(['local-client.json']), 0)
            self.assertEqual(check.call_count, 2)
            store.assert_called_once_with('owner/repo', CLIENT, SECRET, REFRESH)
            for value in (CLIENT, SECRET, ACCESS, REFRESH, CODE):
                self.assertNotIn(value, out.getvalue())
            self.assertIn('пока не переключались', out.getvalue())
        self.assertEqual((c.google.SCOPE, c.google.SECRET_NAMES), (old_scope, old_names))

    def test_denied_initial_consent_and_ci_context_do_nothing(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch('builtins.input', return_value='нет'), \
                mock.patch.object(c.google, 'gh_check') as check, \
                mock.patch.object(c.google, 'receive_code') as browser, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(c.main(['client.json']), 0)
            check.assert_not_called()
            browser.assert_not_called()
        with mock.patch.dict(os.environ, {'GITHUB_ACTIONS': 'true'}, clear=True), \
                mock.patch.object(c.google, 'gh_check') as check, \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(c.main(['client.json']), 1)
            check.assert_not_called()

    def test_existing_secret_or_declining_final_confirmation_never_stores(self):
        for existing, answers in [(True, ['ДА']), (False, ['ДА', 'нет'])]:
            with self.subTest(existing=existing), mock.patch.dict(os.environ, {}, clear=True), \
                    mock.patch('builtins.input', side_effect=answers), \
                    mock.patch.object(c.google, 'load_desktop_client', return_value=(CLIENT, SECRET)), \
                    mock.patch.object(c, 'check_destination', side_effect=(c.google.SetupError('existing')
                                                                         if existing else None),
                                      return_value='owner/repo'), \
                    mock.patch.object(c.google, 'receive_code', return_value=(CODE, 'http://127.0.0.1:123/callback')) as browser, \
                    mock.patch.object(c, 'exchange_readonly', return_value=(ACCESS, REFRESH)), \
                    mock.patch.object(c, 'verify_site', return_value=True), \
                    mock.patch.object(c.google, 'gh_store') as store, \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(c.main(['client.json']), 1 if existing else 0)
                store.assert_not_called()
                if existing:
                    browser.assert_not_called()

    def test_recheck_and_partial_write_fail_closed_without_leaking(self):
        for recheck_fails in (True, False):
            checks = ['owner/repo', c.google.SetupError('private recheck error')] if recheck_fails else ['owner/repo'] * 2
            with self.subTest(recheck_fails=recheck_fails), mock.patch.dict(os.environ, {}, clear=True), \
                    mock.patch('builtins.input', side_effect=['ДА', 'СОХРАНИТЬ']), \
                    mock.patch.object(c.google, 'load_desktop_client', return_value=(CLIENT, SECRET)), \
                    mock.patch.object(c, 'check_destination', side_effect=checks), \
                    mock.patch.object(c.google, 'receive_code', return_value=(CODE, 'http://127.0.0.1:123/callback')), \
                    mock.patch.object(c, 'exchange_readonly', return_value=(ACCESS, REFRESH)), \
                    mock.patch.object(c, 'verify_site', return_value=False), \
                    mock.patch.object(c.google, 'gh_store', side_effect=c.google.SetupError(SECRET)) as store, \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(c.main(['client.json']), 1)
                self.assertNotIn(SECRET, out.getvalue())
                self.assertIn('доменный ресурс не подтверждён', out.getvalue())
                if recheck_fails:
                    store.assert_not_called()
                    self.assertIn('не начинала запись', out.getvalue())
                else:
                    store.assert_called_once()
                    self.assertIn('Часть новых секретов могла сохраниться', out.getvalue())

    def test_destination_rejects_shared_org_secrets_and_unverified_owner(self):
        for owner, shared, expected in [('User', '', True), ('Organization', '', True),
                                        ('Organization', c.REPORT_SECRET_NAMES[0] + '\n', False),
                                        ('Unknown', '', False)]:
            calls = [mock.Mock(stdout='OTHER_SECRET\n'), mock.Mock(stdout=owner + '\n')]
            if owner == 'Organization':
                calls.append(mock.Mock(stdout=shared))
            with self.subTest(owner=owner, expected=expected), \
                    mock.patch.object(c.google, 'gh_check', return_value='owner/repository'), \
                    mock.patch.object(c.subprocess, 'run', side_effect=calls) as run:
                if expected:
                    self.assertEqual(c.check_destination(), 'owner/repository')
                else:
                    with self.assertRaises(c.google.SetupError):
                        c.check_destination()
                for call in run.call_args_list:
                    self.assertNotIn('shell', call.kwargs)
                    self.assertTrue(call.kwargs['capture_output'])
        with mock.patch.object(c.google, 'gh_check', return_value='owner/repository'), \
                mock.patch.object(c.subprocess, 'run', return_value=mock.Mock(stdout=c.REPORT_SECRET_NAMES[0].lower() + '\n')):
            with self.assertRaises(c.google.SetupError):
                c.check_destination()
        with mock.patch.object(c.google, 'gh_check', return_value='owner/repository'), \
                mock.patch.object(c.subprocess, 'run', side_effect=OSError('private detail')):
            with self.assertRaises(c.google.SetupError):
                c.check_destination()

    def test_separate_names_are_checked_and_sent_only_as_stdin(self):
        repo = mock.Mock(stdout='owner/repository\n')
        legacy_list = mock.Mock(stdout='SCM_WM_GOOGLE_CLIENT_ID\tdate\n')
        with mock.patch.object(c.google, 'SECRET_NAMES', c.REPORT_SECRET_NAMES), \
                mock.patch.object(c.google.subprocess, 'run', side_effect=[repo, legacy_list]):
            self.assertEqual(c.google.gh_check(), 'owner/repository')
        report_list = mock.Mock(stdout=c.REPORT_SECRET_NAMES[0] + '\tdate\n')
        with mock.patch.object(c.google, 'SECRET_NAMES', c.REPORT_SECRET_NAMES), \
                mock.patch.object(c.google.subprocess, 'run', side_effect=[repo, report_list]):
            with self.assertRaises(c.google.SetupError):
                c.google.gh_check()
        with mock.patch.object(c.google, 'SECRET_NAMES', c.REPORT_SECRET_NAMES), \
                mock.patch.object(c.google.subprocess, 'run') as run:
            c.google.gh_store('owner/repository', CLIENT, SECRET, REFRESH)
        self.assertEqual(len(run.call_args_list), 3)
        for call, name, value in zip(run.call_args_list, c.REPORT_SECRET_NAMES, (CLIENT, SECRET, REFRESH)):
            self.assertIn(name, call.args[0])
            self.assertNotIn(value, call.args[0])
            self.assertEqual(call.kwargs['input'], value.encode())
            self.assertNotIn('shell', call.kwargs)

    def test_report_credentials_remain_isolated_and_provider_uses_wif(self):
        workflows = ROOT / '.github/workflows'
        for path in workflows.glob('*.yml'):
            if path.name == 'automation-readiness.yml':
                continue
            with self.subTest(workflow=path.name):
                text = path.read_text(encoding='utf-8')
                for name in c.REPORT_SECRET_NAMES:
                    self.assertNotIn(name, text)
        provider = (workflows / 'webmaster-after-pages.yml').read_text(encoding='utf-8')
        self.assertNotIn('secrets.SCM_WM_GOOGLE_REFRESH_TOKEN', provider)
        self.assertIn("inputs[operation]=gsc_sitemap", provider)
        self.assertNotIn('secrets.SCM_WM_YANDEX_ACCESS_TOKEN', provider)
        durable = (workflows / 'recrawl-json-queue-auto.yml').read_text(encoding='utf-8')
        self.assertIn('secrets.SCM_WM_YANDEX_ACCESS_TOKEN', durable)


if __name__ == '__main__':
    unittest.main()
