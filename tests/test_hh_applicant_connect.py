import importlib.util
import json
from pathlib import Path
import sys
import types
import unittest
import zipfile
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
import hh_applicant_connect as c
import hh_applicant_probe as p

class ApplicantTests(unittest.TestCase):
    def test_pkce_and_callback_state(self):
        verifier, challenge = c.pkce()
        self.assertGreaterEqual(len(verifier), 43)
        self.assertEqual(len(challenge), 43)
        redirect = c.redirect_for_repo('owner/repo')
        url = c.authorization_url('id', 'state', challenge, redirect)
        self.assertEqual(parse_qs(urlsplit(url).query)['redirect_uri'], [redirect])
        self.assertEqual(c.parse_callback(c.CALLBACK + '?code=abc&state=state', 'state'), 'abc')
        for value in [c.CALLBACK+'?code=abc&state=wrong', c.CALLBACK+'?code=abc&state=state&state=state', 'https://evil.invalid/hh-oauth-callback.html?code=abc&state=state', c.CALLBACK+'?error=access_denied&state=state']:
            with self.assertRaises(c.SetupError): c.parse_callback(value, 'state')
    def test_exchange_only_fixed_endpoint_and_no_redirect(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, limit): return json.dumps({'access_token':'access', 'refresh_token':'refresh'}).encode()
        class Opener:
            def open(self, req, timeout):
                self.assertions = (req.full_url, req.method, parse_qs(req.data.decode()))
                return Response()
        opener = Opener()
        self.assertEqual(c.exchange('id','secret','code','verifier','https://owner.github.io/repo/hh-oauth-callback.html',opener), ('access','refresh'))
        self.assertEqual(opener.assertions[0], c.TOKEN_URL)
        self.assertEqual(opener.assertions[2]['code_verifier'], ['verifier'])
        self.assertIsNone(c.NoRedirect().redirect_request(None,None,302,'',{},'https://evil.invalid'))
    def test_redirect_preflight_requires_https_and_preserved_query(self):
        class Response:
            status = 301
            headers = {'Location': c.CALLBACK + '?code=TESTVALUE&state=TESTSTATE'}
            def __enter__(self): return self
            def __exit__(self, *args): pass
        class Opener:
            def open(self, req, timeout): return Response()
        c.verify_callback_redirect('https://owner.github.io/repo/hh-oauth-callback.html', Opener())
        Response.headers = {'Location': c.CALLBACK.replace('https:', 'http:') + '?code=TESTVALUE&state=TESTSTATE'}
        with self.assertRaises(c.SetupError): c.verify_callback_redirect('https://owner.github.io/repo/hh-oauth-callback.html', Opener())
        Response.headers = {'Location': c.CALLBACK}
        with self.assertRaises(c.SetupError): c.verify_callback_redirect('https://owner.github.io/repo/hh-oauth-callback.html', Opener())

    def test_https_setting_checks_certificate_and_changes_only_https(self):
        before = {'cname':'scm-news.ru','https_certificate':{'state':'approved'}, 'https_enforced':False}
        after = dict(before, https_enforced=True)
        replies = [types.SimpleNamespace(stdout=json.dumps(before)), types.SimpleNamespace(), types.SimpleNamespace(stdout=json.dumps(after))]
        with patch.object(c.subprocess, 'run', side_effect=replies) as run, patch('builtins.input', return_value='ДА'):
            c.ensure_pages_https('owner/repo')
            self.assertEqual(run.call_args_list[1].args[0], ['gh','api','--method','PUT','repos/owner/repo/pages','-F','https_enforced=true'])
        with patch.object(c.subprocess, 'run', return_value=types.SimpleNamespace(stdout=json.dumps({'cname':'other'}))):
            with self.assertRaises(c.SetupError): c.ensure_pages_https('owner/repo')

    def test_no_overwrite_if_any_token_already_exists(self):
        responses = [types.SimpleNamespace(stdout='owner/repo\n'), types.SimpleNamespace(stdout='HH_APPLICANT_REFRESH_TOKEN\tdate\n')]
        with patch.object(c.subprocess, 'run', side_effect=responses):
            with self.assertRaises(c.SetupError): c.github_preflight()
    def test_windows_read_copied_value_without_echo(self):
        with patch.object(c.sys, 'platform', 'win32'), patch('builtins.input', return_value=''), \
             patch.object(c.subprocess, 'run', return_value=types.SimpleNamespace(stdout=b'copied-secret\r\n')) as run:
            self.assertEqual(c.read_copied_value('Copy'), 'copied-secret')
            self.assertNotIn('copied-secret', str(run.call_args.args))
        with patch.object(c.sys, 'platform', 'win32'), patch('builtins.input', return_value=''), \
             patch.object(c.subprocess, 'run', side_effect=OSError()):
            with self.assertRaises(c.SetupError): c.read_copied_value('Copy')

    def test_store_refresh_before_access_and_never_print_values(self):
        calls = []
        def fake_run(args, **kwargs): calls.append((args, kwargs)); return types.SimpleNamespace()
        with patch.object(c.subprocess, 'run', side_effect=fake_run): c.save_tokens('owner/repo', ('secret-access', 'secret-refresh'))
        self.assertEqual([call[0][3] for call in calls], ['HH_APPLICANT_REFRESH_TOKEN', 'HH_APPLICANT_ACCESS_TOKEN'])
        self.assertNotIn('secret-refresh', str(calls[0][0]))
        self.assertEqual(calls[0][1]['input'], b'secret-refresh')

    def test_package_contains_current_script(self):
        with zipfile.ZipFile(ROOT/'downloads/SCM-HH-applicant-connect.zip') as archive:
            self.assertEqual(archive.read('hh_applicant_connect.py'), (ROOT/'scripts/hh_applicant_connect.py').read_bytes())

    def test_callback_page_has_no_external_resources(self):
        html = (ROOT / 'hh-oauth-callback.html').read_text(encoding='utf-8')
        self.assertNotIn('<script src=', html)
        self.assertNotIn('<link ', html)
        self.assertIn("default-src 'none'", html)
        self.assertIn('history.replaceState', html)
        self.assertNotIn('fetch(', html)

    def test_applicant_probe_is_readonly_and_emits_no_personal_data(self):
        calls = []
        class Conn:
            def __init__(self, host, timeout): calls.append(host)
            def request(self, method, path, headers): calls.append((method,path,headers))
            def getresponse(self): return types.SimpleNamespace(status=200, read=lambda n: json.dumps({'auth_type':'applicant', 'first_name':'PRIVATE'}).encode())
            def close(self): pass
        self.assertEqual(p.probe('token', Conn), 'applicant_confirmed')
        self.assertEqual(calls[0], 'api.hh.ru')
        self.assertEqual(calls[1][:2], ('GET','/me'))
        self.assertNotIn('token', calls[1][1])
        self.assertEqual(p.probe(''), 'not_configured')
        self.assertEqual(p.probe('bad\n', Conn), 'invalid_token_format')
    def test_redirect_and_application_token_do_not_pass(self):
        class Conn:
            def __init__(self, *args, **kwargs): pass
            def request(self, *args, **kwargs): pass
            def close(self): pass
            def getresponse(self): return types.SimpleNamespace(status=302, read=lambda n: b'')
        self.assertEqual(p.probe('abc', Conn), 'http_302')
        Conn.getresponse = lambda self: types.SimpleNamespace(status=200, read=lambda n: b'{"auth_type":"application","is_application":true}')
        self.assertEqual(p.probe('abc', Conn), 'different_or_unknown_auth_type')

if __name__ == '__main__': unittest.main()
