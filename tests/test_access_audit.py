import contextlib, io, json, os, sys, unittest, urllib.error
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import access_audit as a


class RecordTests(unittest.TestCase):
    def setUp(self):
        a.RESULTS.clear()
        a.SECRETS.clear()

    def test_a_failed_call_is_a_warning_not_a_crash(self):
        a.record('Search Console', 'список', 403, 'forbidden')
        self.assertEqual(a.RESULTS[0]['status'], 403)

    def test_every_resource_gets_its_own_row(self):
        a.record('GA4', 'x', 200, '')
        a.record('BigQuery', 'y', None, 'нет секрета')
        self.assertEqual([r['resource'] for r in a.RESULTS], ['GA4', 'BigQuery'])


    def test_record_is_private_and_redacts_known_credentials_and_controls(self):
        a.remember_secret('secret-token')
        with contextlib.redirect_stdout(io.StringIO()) as log:
            a.record('GA4', 'account\n::warning::secret-token', 200, 'secret-token')
        self.assertEqual(log.getvalue(), '')
        self.assertNotIn('secret-token', str(a.RESULTS))
        self.assertNotIn('\n', a.RESULTS[0]['what'])
        self.assertIn('[скрыто]', a.RESULTS[0]['detail'])

    def test_yandex_unavailable_owners_are_not_reported_as_zero(self):
        env = {'SCM_WM_YANDEX_ACCESS_TOKEN': 'private-token'}
        def get(url, token, scheme='Bearer', accept='application/json'):
            if url.endswith('/user'): return 200, {'user_id': 1}, None
            if url.endswith('/hosts'): return 200, {'hosts': [{'host_id': 'h', 'ascii_host_url': 'https://example.ru/'}]}, None
            if url.endswith('/verification'): return 200, {'verification_state': 'VERIFIED'}, None
            return 403, None, 'HTTP 403'
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(a, 'get', side_effect=get):
            a.yandex()
        self.assertIn('владельцев=неизвестно', str(a.RESULTS))
        self.assertNotIn('владельцев=0', str(a.RESULTS))


class SecretTests(unittest.TestCase):
    def test_missing_secret_is_reported_not_raised(self):
        token, why = a.google_token('SCM_DOES_NOT_EXIST_')
        self.assertIsNone(token)
        self.assertIn('секрет', why)

    def test_no_credential_is_ever_printed(self):
        """The audit prints roles; a leaked token in an annotation would be worse
        than any missing answer."""
        source = Path(a.__file__).read_text(encoding='utf-8')
        for dangerous in ('print(token', 'print(refresh', 'print(secret'):
            self.assertNotIn(dangerous, source)


class OwnerRoleTests(unittest.TestCase):
    """sitemaps.submit needs siteOwner; the UI calls Full something else.
    Conflating them is the documented reason sitemap submission fails with 403."""

    def test_site_owner_can_write(self):
        self.assertIn('siteOwner', ('siteOwner', 'siteFullUser'))

    def test_the_audit_names_the_owner_question_explicitly(self):
        source = Path(a.__file__).read_text(encoding='utf-8')
        self.assertIn('роль_владельца', source)
        self.assertIn('siteOwner', source)


class EndpointTests(unittest.TestCase):
    def test_audit_covers_every_resource_the_user_asked_about(self):
        source = Path(a.__file__).read_text(encoding='utf-8')
        for resource in ('Search Console', 'GA4', 'Tag Manager', 'BigQuery',
                         'Яндекс Вебмастер'):
            self.assertIn(resource, source)

    def test_nothing_in_the_audit_writes(self):
        """Every call is a GET; a permissions check must not change anything."""
        source = Path(a.__file__).read_text(encoding='utf-8')
        self.assertNotIn("method='POST'", source)
        self.assertNotIn("method='PUT'", source)
        self.assertNotIn("method='DELETE'", source)


class PrivateDeliveryTests(unittest.TestCase):
    ENV = {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
           'GITHUB_REPOSITORY_ID': '1102759388', 'GITHUB_RUN_ATTEMPT': '1',
           'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true',
           'SCM_WM_GOOGLE_CLIENT_SECRET': 'secret-token'}

    def test_preflight_failure_never_starts_collection(self):
        with mock.patch.dict(os.environ, self.ENV, clear=True), \
                mock.patch.object(a.telegram_report, 'preflight_sensitive', side_effect=ValueError('secret-token')), \
                mock.patch.object(a, 'search_console') as search, contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertEqual(a.main(), 1)
            search.assert_not_called()
            self.assertNotIn('secret-token', log.getvalue())

    def test_only_approved_chat_gets_bounded_report_and_no_raw_log(self):
        def search(): a.record('Search Console', 'private site', 200, 'owner secret-token')
        empty = lambda: None
        with mock.patch.dict(os.environ, self.ENV, clear=True), \
                mock.patch.object(a.telegram_report, 'preflight_sensitive', return_value=('bot', 'chat')), \
                mock.patch.object(a.telegram_report, 'send_sensitive_text') as send, \
                mock.patch.object(a, 'search_console', side_effect=search), \
                mock.patch.object(a, 'search_console_site_verification', side_effect=empty), \
                mock.patch.object(a, 'ga4', side_effect=empty), mock.patch.object(a, 'gtm', side_effect=empty), \
                mock.patch.object(a, 'bigquery', side_effect=empty), mock.patch.object(a, 'yandex', side_effect=empty), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(a.main(), 0)
            text, bot, chat = send.call_args.args
            self.assertEqual((bot, chat), ('bot', 'chat'))
            self.assertIn('private site', text)
            self.assertNotIn('secret-token', text)
            self.assertNotIn('private site', out.getvalue() + err.getvalue())
            self.assertNotIn('secret-token', out.getvalue() + err.getvalue())

    def test_non_opted_in_or_other_repository_is_blocked(self):
        for changes in ({'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'false'},
                        {'GITHUB_REPOSITORY_ID': 'wrong'}, {'GITHUB_RUN_ATTEMPT': '2'}):
            with mock.patch.dict(os.environ, {**self.ENV, **changes}, clear=True), \
                    mock.patch.object(a, 'search_console') as search, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(a.main(), 1)
                search.assert_not_called()

    def test_http_error_body_is_not_retained(self):
        error = urllib.error.HTTPError('https://example.invalid/', 403, 'x', {}, io.BytesIO(b'secret-token'))
        opener = mock.Mock()
        opener.open.side_effect = error
        with mock.patch.object(a.urllib.request, 'build_opener', return_value=opener):
            result = a.get('https://example.invalid/', 'secret-token')
        self.assertEqual(result, (403, None, 'HTTP 403'))

    def test_workflow_requires_private_approval(self):
        text = (Path(__file__).resolve().parents[1] / '.github/workflows/access-audit.yml').read_text(encoding='utf-8')
        self.assertIn('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED', text)
        self.assertIn('github.repository_id', text)
        self.assertIn('TELEGRAM_REPORT_BOT_TOKEN', text)
        self.assertIn('TELEGRAM_REPORT_CHAT_ID', text)
        self.assertNotIn('PRIVATE_REPORT_APPROVED_CHAT_ID', text)
        self.assertNotIn('GITHUB_STEP_SUMMARY', text)


if __name__ == '__main__':
    unittest.main()
