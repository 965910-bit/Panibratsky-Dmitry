"""Read-only Google access diagnostics with no real network or private data."""
import contextlib
import io
import json
import os
import sys
import unittest
import urllib.error
import urllib.parse
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import google_report_readiness as diag
import google_report_credentials as cred
from recipient_fixture import synthetic_policy

TOKEN = '12345:EXAMPLE_token'
CHAT = '123456789'
ACCESS = 'synthetic-access-token'
PRIVATE = 'synthetic-private-query-and-provider-response'
DOMAIN_URL = diag.GOOGLE_API + '/sites/' + urllib.parse.quote(diag.DOMAIN_PROPERTY, safe='')


def env():
    return {'GITHUB_REPOSITORY_ID': diag.REPOSITORY_ID, 'GITHUB_REF': 'refs/heads/main',
            'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_RUN_ATTEMPT': '1',
            'TELEGRAM_REPORT_BOT_TOKEN': TOKEN,
            'TELEGRAM_REPORT_CHAT_ID': CHAT, 'SCM_WM_GOOGLE_CLIENT_ID': 'synthetic-client-id',
            'SCM_WM_GOOGLE_CLIENT_SECRET': 'synthetic-client-secret',
            'SCM_WM_GOOGLE_REFRESH_TOKEN': 'synthetic-refresh-token'}


class Response:
    def __init__(self, payload):
        self.payload = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.requested = None
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self, limit):
        self.requested = limit
        return self.payload[:limit]


def http_error(code, payload):
    return urllib.error.HTTPError(diag.GOOGLE_TOKEN_URL, code, 'sensitive detail', {},
                                  io.BytesIO(json.dumps(payload).encode()))


class RefreshTests(unittest.TestCase):
    def test_refresh_uses_fixed_endpoint_and_never_redirects_or_logs_credentials(self):
        response = Response({'access_token': ACCESS, 'private': PRIVATE})
        opener = mock.Mock(return_value=response)
        creds = tuple(env()[name] for name in diag.CREDENTIAL_NAMES)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status, token = diag.refresh_classified(creds, opener=opener)
        self.assertEqual((status, token), ('ok', ACCESS))
        request = opener.call_args.args[0]
        self.assertEqual(request.full_url, diag.GOOGLE_TOKEN_URL)
        self.assertEqual(request.get_method(), 'POST')
        self.assertEqual(urllib.parse.parse_qs(request.data.decode())['grant_type'], ['refresh_token'])
        self.assertEqual(opener.call_args.kwargs['timeout'], 20)
        self.assertEqual(response.requested, diag.MAX_OAUTH_BODY + 1)
        for value in (*creds, ACCESS, PRIVATE):
            self.assertNotIn(value, out.getvalue() + err.getvalue())
        with mock.patch('urllib.request.build_opener') as builder:
            builder.return_value.open.return_value = Response({'access_token': ACCESS})
            self.assertEqual(diag.refresh_classified(creds), ('ok', ACCESS))
            self.assertIs(builder.call_args.args[0], diag.telegram_report.NoRedirect)

    def test_oauth_errors_use_only_fixed_categories(self):
        creds = tuple(env()[name] for name in diag.CREDENTIAL_NAMES)
        cases = [(http_error(400, {'error': 'invalid_grant', 'error_description': PRIVATE}), 'invalid_grant'),
                 (http_error(400, {'error': [PRIVATE]}), 'http_400'),
                 (http_error(401, {'error': PRIVATE}), 'http_401'),
                 (http_error(403, {}), 'http_403'),
                 (http_error(503, {'error': PRIVATE}), 'http_5xx')]
        for error, expected in cases:
            with self.subTest(expected=expected), contextlib.redirect_stdout(io.StringIO()) as out, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(diag.refresh_classified(creds, opener=mock.Mock(side_effect=error)), (expected, None))
                self.assertNotIn(PRIVATE, out.getvalue() + err.getvalue())
        self.assertEqual(diag.refresh_classified(creds, opener=mock.Mock(side_effect=TimeoutError(PRIVATE))),
                         ('network_or_unconfirmed', None))
        for payload in ({'access_token': 'bad\nheader'}, {'access_token': ''}, {'error': PRIVATE}, b'x' * 20000):
            with self.subTest(payload=payload):
                self.assertEqual(diag.refresh_classified(creds, opener=mock.Mock(return_value=Response(payload))),
                                 ('invalid_response', None))

    def test_missing_credentials_are_rejected_without_network(self):
        opener = mock.Mock()
        for creds in [('', 'secret', 'refresh'), ('id', 'secret\n', 'refresh'), ('id', 'secret')]:
            self.assertEqual(diag.refresh_classified(creds, opener=opener), ('invalid_configuration', None))
        opener.assert_not_called()


class ReadinessTests(unittest.TestCase):
    def test_recipient_preflight_precedes_credential_and_google_access(self):
        refresh, request = mock.Mock(), mock.Mock()
        preflight = mock.Mock(side_effect=RuntimeError(PRIVATE))
        state = diag.diagnose(env(), preflight=preflight, refresh=refresh, request=request)
        self.assertEqual(state['recipient'], 'blocked')
        self.assertEqual(state['client_id'], 'not_checked')
        preflight.assert_called_once_with(TOKEN, CHAT)
        refresh.assert_not_called()
        request.assert_not_called()
        self.assertNotIn(PRIVATE, str(state))

    def test_real_approval_rejects_changed_recipient_or_demand_pause_before_any_read(self):
        base = env()
        for changes in ({'TELEGRAM_REPORT_BOT_TOKEN': '12345:OTHER_token'},
                        {'TELEGRAM_REPORT_CHAT_ID': '123456788'},
                        {'SCM_DEMAND_REPORTS_OWNER_CONFIRMED': 'false'}):
            with self.subTest(changes=changes), mock.patch.dict(os.environ, {**base, **changes}, clear=True), \
                    mock.patch.object(diag.telegram_report.report_recipient, 'POLICY', synthetic_policy(TOKEN, CHAT)), \
                    mock.patch.object(diag.telegram_report, 'verify_private') as private_check:
                refresh, request = mock.Mock(), mock.Mock()
                state = diag.diagnose(os.environ, refresh=refresh, request=request)
                self.assertEqual(state['recipient'], 'blocked')
                private_check.assert_not_called()
                refresh.assert_not_called()
                request.assert_not_called()

    def test_demand_approval_is_independent_and_requires_verified_private_chat(self):
        for private_result, expected in [(None, 'approved_private'),
                                         (diag.telegram_report.TelegramError(PRIVATE), 'blocked')]:
            with self.subTest(expected=expected), \
                    mock.patch.dict(os.environ, {**env(), 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'false'}, clear=True), \
                    mock.patch.object(diag.telegram_report.report_recipient, 'POLICY', synthetic_policy(TOKEN, CHAT)), \
                    mock.patch.object(diag.telegram_report, 'verify_private', side_effect=private_result) as private_check:
                refresh = mock.Mock(return_value=('invalid_grant', None))
                request = mock.Mock()
                state = diag.diagnose(os.environ, refresh=refresh, request=request)
                self.assertEqual(state['recipient'], expected)
                private_check.assert_called_once_with(TOKEN, CHAT, opener=None)
                if expected == 'blocked':
                    refresh.assert_not_called()
                else:
                    refresh.assert_called_once()
                request.assert_not_called()
                self.assertNotIn(PRIVATE, str(state))

    def test_missing_existing_credentials_are_classified_without_refresh(self):
        refresh, request = mock.Mock(), mock.Mock()
        state = diag.diagnose({**env(), 'SCM_WM_GOOGLE_REFRESH_TOKEN': ''}, preflight=mock.Mock(),
                              refresh=refresh, request=request)
        self.assertEqual((state['client_id'], state['client_secret'], state['refresh_token']),
                         ('available', 'available', 'unavailable'))
        self.assertEqual(state['oauth'], 'not_checked')
        refresh.assert_not_called()
        request.assert_not_called()

    def test_staged_credentials_never_mix_with_or_fall_back_to_legacy(self):
        new = ('report-client-id', 'report-client-secret', 'report-refresh')
        both = {**env(), cred.DIAGNOSTIC_SELECTOR: 'true', **dict(zip(cred.REPORT_SECRET_NAMES, new))}
        seen = []
        def refresh(creds):
            seen.append(creds)
            return 'invalid_grant', None
        state = diag.diagnose(both, preflight=mock.Mock(), refresh=refresh, request=mock.Mock())
        self.assertEqual(state['credential_source'], 'report_only')
        self.assertEqual(seen, [new])
        for missing in cred.REPORT_SECRET_NAMES:
            refresh_mock = mock.Mock()
            state = diag.diagnose({**both, missing: ''}, preflight=mock.Mock(), refresh=refresh_mock,
                                  request=mock.Mock())
            self.assertEqual(state['credential_source'], 'report_only')
            self.assertEqual(state['oauth'], 'not_checked')
            refresh_mock.assert_not_called()
        for selection in ('unexpected', 'TRUE'):
            refresh_mock = mock.Mock()
            state = diag.diagnose({**both, cred.DIAGNOSTIC_SELECTOR: selection}, preflight=mock.Mock(),
                                  refresh=refresh_mock, request=mock.Mock())
            self.assertEqual(state['credential_source'], 'invalid_selection')
            refresh_mock.assert_not_called()
        legacy = diag.diagnose({**both, cred.DIAGNOSTIC_SELECTOR: 'false'}, preflight=mock.Mock(),
                               refresh=refresh, request=mock.Mock())
        self.assertEqual(legacy['credential_source'], 'legacy')
        self.assertEqual(seen[-1], tuple(env()[key] for key in cred.LEGACY_SECRET_NAMES))

    def test_google_read_only_pipeline_is_bounded_and_never_returns_private_values(self):
        calls = []
        def request(url, token, scheme, body=None):
            calls.append((url, token, scheme, body))
            self.assertEqual(token, ACCESS)
            self.assertEqual(scheme, 'Bearer')
            if url == diag.GOOGLE_API + '/sites':
                return {'siteEntry': [{'siteUrl': diag.SITE, 'permissionLevel': 'siteFullUser'},
                                      {'siteUrl': diag.DOMAIN_PROPERTY, 'permissionLevel': 'siteOwner'}]}
            if url.endswith('/sitemaps'):
                return {'sitemap': []}
            if url == DOMAIN_URL:
                self.assertIsNone(body)
                return {'siteUrl': diag.DOMAIN_PROPERTY, 'permissionLevel': 'siteOwner'}
            self.assertEqual(url, diag.webmaster_google_queries.query_url(diag.SITE))
            self.assertEqual(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query),
                             {'fields': ['rows(keys,impressions)']})
            self.assertEqual(body['rowLimit'], 1)
            self.assertEqual(body['dimensions'], ['query'])
            return {'rows': [{'keys': [PRIVATE], 'impressions': 10}]}
        state = diag.diagnose(env(), preflight=mock.Mock(), refresh=lambda _: ('ok', ACCESS),
                              request=request, today=date(2026, 12, 4))
        self.assertEqual(state['recipient'], 'approved_private')
        self.assertEqual(state['oauth'], 'ok')
        self.assertEqual(state['sites'], 'ok')
        self.assertEqual(state['domain_property'], 'present')
        self.assertEqual(state['identity'], 'connected_url_prefix')
        self.assertEqual(state['sitemaps'], 'ok')
        self.assertEqual(state['engine_domain_access'], 'ok')
        self.assertEqual(state['query_sample'], 'ok')
        self.assertEqual(len(calls), 4)
        for value in (PRIVATE, ACCESS, TOKEN, CHAT, *[env()[key] for key in diag.CREDENTIAL_NAMES]):
            self.assertNotIn(value, str(state))

    def test_missing_domain_is_classified_without_exposing_other_properties(self):
        def request(url, token, scheme, body=None):
            if url.endswith('/sites'):
                return {'siteEntry': [{'siteUrl': diag.SITE, 'permissionLevel': 'siteFullUser'},
                                      {'siteUrl': PRIVATE, 'permissionLevel': 'siteOwner'}]}
            if url == DOMAIN_URL:
                raise RuntimeError('HTTP 404')
            return {'sitemap': []} if url.endswith('/sitemaps') else {}
        state = diag.diagnose(env(), preflight=mock.Mock(), refresh=lambda _: ('ok', ACCESS),
                              request=request, today=date(2026, 12, 4))
        self.assertEqual(state['domain_property'], 'absent')
        self.assertEqual(state['engine_domain_access'], 'http_404')
        self.assertEqual(state['query_sample'], 'ok')
        self.assertNotIn(PRIVATE, str(state))

    def test_identity_and_query_errors_are_categorized_not_echoed(self):
        for failing_stage, error, expected in [('sites', RuntimeError('HTTP 403'), 'http_403'),
                                               ('sites', RuntimeError(PRIVATE), 'unavailable_or_invalid'),
                                               ('sitemaps', RuntimeError('HTTP 404'), 'http_404'),
                                               ('engine_domain_access', RuntimeError('HTTP 403'), 'http_403'),
                                               ('query_sample', RuntimeError('HTTP 429'), 'http_429'),
                                               ('query_sample', RuntimeError('HTTP 503'), 'http_5xx')]:
            def request(url, token, scheme, body=None):
                stage = ('sites' if url.endswith('/sites') else
                         'sitemaps' if url.endswith('/sitemaps') else
                         'engine_domain_access' if url == DOMAIN_URL else 'query_sample')
                if stage == failing_stage:
                    raise error
                if stage == 'sites':
                    return {'siteEntry': [{'siteUrl': diag.DOMAIN_PROPERTY, 'permissionLevel': 'siteOwner'}]}
                if stage == 'engine_domain_access':
                    return {'siteUrl': diag.DOMAIN_PROPERTY, 'permissionLevel': 'siteOwner'}
                return {'sitemap': []} if stage == 'sitemaps' else {}
            with self.subTest(stage=failing_stage, expected=expected):
                state = diag.diagnose(env(), preflight=mock.Mock(), refresh=lambda _: ('ok', ACCESS),
                                      request=request, today=date(2026, 12, 4))
                self.assertEqual(state[failing_stage], expected)
                self.assertNotIn(PRIVATE, str(state))
                self.assertNotIn(ACCESS, str(state))

    def test_query_sample_refuses_oversized_or_invalid_rows(self):
        for rows in ([{'keys': [PRIVATE], 'impressions': 1}, {'keys': [PRIVATE], 'impressions': 2}],
                     [{'keys': [PRIVATE], 'impressions': -1}],
                     [{'keys': [PRIVATE], 'impressions': 1, 'clicks': 1}], 'not-a-list'):
            def request(url, token, scheme, body=None):
                if url.endswith('/sites'):
                    return {'siteEntry': [{'siteUrl': diag.SITE, 'permissionLevel': 'siteOwner'}]}
                return {'sitemap': []} if url.endswith('/sitemaps') else {'rows': rows}
            state = diag.diagnose(env(), preflight=mock.Mock(), refresh=lambda _: ('ok', ACCESS),
                                  request=request, today=date(2026, 12, 4))
            self.assertEqual(state['query_sample'], 'invalid_response')
            self.assertNotIn(PRIVATE, str(state))

    def test_engine_domain_must_be_verified_but_does_not_hide_query_status(self):
        for response, expected in [({'siteUrl': diag.DOMAIN_PROPERTY, 'permissionLevel': 'siteUnverifiedUser'}, 'unverified'),
                                   ({'siteUrl': PRIVATE, 'permissionLevel': 'siteOwner'}, 'invalid_response'),
                                   ({'siteUrl': diag.DOMAIN_PROPERTY, 'permissionLevel': PRIVATE}, 'invalid_response')]:
            def request(url, token, scheme, body=None):
                if url.endswith('/sites'):
                    return {'siteEntry': [{'siteUrl': diag.SITE, 'permissionLevel': 'siteOwner'}]}
                if url.endswith('/sitemaps'):
                    return {'sitemap': []}
                return response if url == DOMAIN_URL else {}
            with self.subTest(expected=expected):
                state = diag.diagnose(env(), preflight=mock.Mock(), refresh=lambda _: ('ok', ACCESS),
                                      request=request, today=date(2026, 12, 4))
                self.assertEqual(state['engine_domain_access'], expected)
                self.assertEqual(state['query_sample'], 'ok')
                self.assertNotIn(PRIVATE, str(state))

    def test_main_logs_only_fixed_categories_and_is_manual_main_only(self):
        state = {'recipient': 'approved_private', 'oauth': 'invalid_grant',
                 'engine_domain_access': 'not_checked', 'query_sample': 'not_checked'}
        with mock.patch.dict(os.environ, env(), clear=True), mock.patch.object(diag, 'diagnose', return_value=state), \
                mock.patch.object(diag.telegram_report, 'send') as send, \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(diag.main(), 1)
            self.assertIn('oauth=invalid_grant', out.getvalue())
            self.assertIn('no_report_sent; no_google_writes', out.getvalue())
            for value in (TOKEN, CHAT, PRIVATE, *[env()[key] for key in diag.CREDENTIAL_NAMES]):
                self.assertNotIn(value, out.getvalue())
            send.assert_not_called()
        with mock.patch.dict(os.environ, env(), clear=True), \
                mock.patch.object(diag, 'diagnose', return_value={**state, 'query_sample': 'ok',
                                                                 'engine_domain_access': 'ok'}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(diag.main(), 0)
        with mock.patch.dict(os.environ, env(), clear=True), \
                mock.patch.object(diag, 'diagnose', return_value={**state, 'query_sample': 'ok',
                                                                 'engine_domain_access': 'http_403'}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(diag.main(), 1)
        for key, value in [('GITHUB_REPOSITORY_ID', 'wrong'), ('GITHUB_REF', 'refs/heads/other'),
                           ('GITHUB_EVENT_NAME', 'schedule'), ('GITHUB_RUN_ATTEMPT', '2')]:
            with self.subTest(key=key), mock.patch.dict(os.environ, {**env(), key: value}, clear=True), \
                    mock.patch.object(diag, 'diagnose') as diagnose, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(diag.main(), 1)
                diagnose.assert_not_called()

    def test_workflow_is_explicit_and_does_not_allow_delivery_test_at_same_time(self):
        workflow = (ROOT / '.github/workflows/automation-readiness.yml').read_text(encoding='utf-8')
        job = workflow.split('  google-read-only:\n', 1)[1].split('  delivery-test:\n', 1)[0]
        self.assertIn('inputs.diagnose_google == true', job)
        self.assertIn('inputs.send_delivery_test != true', job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        self.assertIn("github.repository_id == '1102759388'", job)
        self.assertIn("github.event_name == 'workflow_dispatch'", job)
        self.assertIn("github.run_attempt == '1'", job)
        self.assertIn('scripts/google_report_readiness.py', job)
        self.assertIn('SCM_DEMAND_REPORTS_OWNER_CONFIRMED', job)
        self.assertIn('inputs.diagnose_google_report_credentials', job)
        for name in cred.REPORT_SECRET_NAMES:
            self.assertIn('secrets.' + name, job)
        self.assertIn('inputs.diagnose_google_report_credentials != true', workflow.split('  delivery-test:\n', 1)[1])
        self.assertNotIn('actions/upload-artifact', job)
        self.assertNotIn('GITHUB_STEP_SUMMARY', job)
        self.assertNotIn('issues: write', workflow)


if __name__ == '__main__':
    unittest.main()
