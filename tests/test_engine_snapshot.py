import contextlib, io, os, sys, tempfile, unittest
from datetime import date
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import engine_snapshot as e


def fake_yandex(url, token, scheme, method='GET', body=None):
    if url.endswith('/user'):
        return {'user_id': 42}
    if url.endswith('/hosts'):
        return {'hosts': [{'ascii_host_url': e.SITE, 'verified': True, 'host_id': 'h1'}]}
    if 'recrawl/quota' in url:
        return {'quota_remainder': 37}
    if 'user-added-sitemaps' in url:
        return {'sitemaps': [], 'count': 0}
    if '/sitemaps' in url:
        return {'sitemaps': [{'sitemap_url': 'https://scm-news.ru/sitemap.xml',
                              'last_access_date': '2026-10-08T06:05:14+03:00',
                              'urls_count': 16, 'errors_count': 1,
                              'sources': ['ROBOTS_TXT']}]}
    if 'diagnostics' in url:
        return {'problems': {'THREATS': {'state': 'ABSENT'},
                             'ERRORS_IN_SITEMAPS': {'state': 'PRESENT'},
                             'DNS_ERROR': {'state': 'WAT'}}}
    raise AssertionError(url)


class YandexTests(unittest.TestCase):
    def test_reads_only_what_the_api_documents(self):
        result = e.yandex_snapshot('token', request=fake_yandex)
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['recrawl_quota_remaining'], 37)
        self.assertEqual(result['diagnostics']['THREATS'], 'ABSENT')
        self.assertEqual(result['diagnostics']['DNS_ERROR'], 'UNKNOWN_STATE')
        self.assertEqual(result['diagnostics']['NO_SITEMAPS'], 'NOT_REPORTED')
        self.assertEqual(result['diagnostics_present'], ['ERRORS_IN_SITEMAPS'])

    def test_provider_exception_text_is_not_retained(self):
        def bad(*args, **kwargs):
            raise RuntimeError('provider-secret-token')
        result = e.yandex_snapshot('token', request=bad)
        self.assertEqual(result['status'], 'error')
        self.assertNotIn('provider-secret-token', str(result))

    def test_unverified_host_is_an_error_not_a_crash(self):
        def bad(url, token, scheme, method='GET', body=None):
            if url.endswith('/user'):
                return {'user_id': 1}
            return {'hosts': [{'ascii_host_url': e.SITE, 'verified': False, 'host_id': 'h'}]}
        result = e.yandex_snapshot('token', request=bad)
        self.assertEqual(result['status'], 'error')

    def test_no_token_is_reported_plainly(self):
        self.assertEqual(e.yandex_snapshot('')['status'], 'error')


class SitemapSourceTests(unittest.TestCase):
    """A live run said 'sitemap: нет' while the crawler had it all along,
    because the empty submitted list was read instead of the crawler's."""

    def test_crawler_list_wins_over_empty_submitted_list(self):
        result = e.yandex_snapshot('token', request=fake_yandex)
        self.assertEqual(result['sitemaps'], ['https://scm-news.ru/sitemap.xml'])
        detail = result['sitemaps_detail'][0]
        self.assertEqual(detail['urls'], 16)
        self.assertEqual(detail['errors'], 1)
        self.assertEqual(detail['sources'], ['ROBOTS_TXT'])

    def test_summary_shows_the_stale_visit(self):
        text = e.summary({'generated_at': 'x',
                          'yandex': {'status': 'ok',
                                     'sitemaps': ['https://scm-news.ru/sitemap.xml'],
                                     'sitemaps_detail': [{'url': 'https://scm-news.ru/sitemap.xml',
                                                          'last_access': '2026-10-08',
                                                          'urls': 16, 'errors': 1}],
                                     'recrawl_quota_remaining': 50,
                                     'diagnostics_present': []},
                          'google': {'status': 'ok'}})
        self.assertIn('2026-10-08', text)
        self.assertIn('16', text)


class ExpiredTokenTests(unittest.TestCase):
    """A Yandex grant cannot be renewed; only the owner can authorise again.
    A silent daily failure would hide that for months."""

    def test_401_says_what_to_do(self):
        from webmaster_actions import ApiError

        def request(url, token, scheme, method='GET', body=None):
            raise ApiError(401, 'TOKEN_EXPIRED')
        result = e.yandex_snapshot('t', request=request)
        self.assertEqual(result['status'], 'error')
        self.assertIn('webmaster_yandex_connect.py', result['action'])

    def test_other_errors_do_not_carry_the_action(self):
        from webmaster_actions import ApiError

        def request(url, token, scheme, method='GET', body=None):
            raise ApiError(403, 'ACCESS_FORBIDDEN')
        self.assertNotIn('action', e.yandex_snapshot('t', request=request))

    def test_summary_shows_the_action(self):
        text = e.summary({'generated_at': 'x',
                          'yandex': {'status': 'error', 'error': '401',
                                     'action': 'нужен новый токен'},
                          'google': {'status': 'ok'}})
        self.assertIn('что нужно сделать', text)


class GoogleTests(unittest.TestCase):
    def test_broken_google_does_not_raise(self):
        def boom(*a, **k):
            raise RuntimeError('secret-token from provider')
        result = e.google_snapshot(('a', 'b', 'c'), request=boom,
                                   refresh=lambda *a: 'token')
        self.assertEqual(result['status'], 'error')
        self.assertEqual(result['error'], 'источник недоступен')
        self.assertNotIn('secret-token', str(result))

    def test_sitemap_errors_are_separated(self):
        def request(url, token, scheme, query=None):
            if url.endswith('/sitemaps'):
                return {'sitemap': [{'path': 'ok.xml', 'errors': 0},
                                    {'path': 'bad.xml', 'errors': 3}]}
            if 'searchAnalytics' in url:
                return {'rows': [{'clicks': 5, 'impressions': 90}]}
            return {'siteUrl': 'sc-domain:scm-news.ru'}
        result = e.google_snapshot(('a', 'b', 'c'), request=request,
                                   refresh=lambda *a: 'token')
        self.assertEqual(result['sitemaps'], ['ok.xml'])
        self.assertEqual(result['sitemaps_with_errors'], ['bad.xml'])
        self.assertEqual(result['clicks_last_month'], 5)

    def test_previous_calendar_month_is_dynamic_and_empty_row_is_unknown(self):
        queries = []
        def request(url, token, scheme, query=None):
            if url.endswith('/sitemaps'):
                return {'sitemap': [{'path': 'unknown.xml'}]}
            if 'searchAnalytics' in url:
                queries.append(query)
                return {}
            return {'siteUrl': e.DOMAIN_PROPERTY}
        result = e.google_snapshot(('a', 'b', 'c'), request=request,
                                   refresh=lambda *a: 'token', today=date(2027, 1, 2))
        self.assertEqual((result['period_start'], result['period_end']), ('2026-12-01', '2026-12-31'))
        self.assertEqual((queries[0]['startDate'], queries[0]['endDate']), ('2026-12-01', '2026-12-31'))
        self.assertIsNone(result['clicks_last_month'])
        self.assertEqual(result['sitemaps_unknown'], ['unknown.xml'])
        text = e.summary(e.build({'status': 'ok'}, result))
        self.assertIn('не доказанный ноль', text)
        self.assertIn('состояние ошибок неизвестно', text)
        self.assertIn('неизвестны', text)

    def test_invalid_rows_do_not_become_an_empty_success(self):
        def request(url, token, scheme, query=None):
            return {'rows': 'bad'} if 'searchAnalytics' in url else {'siteUrl': e.DOMAIN_PROPERTY}
        result = e.google_snapshot(('a', 'b', 'c'), request=request, refresh=lambda *a: 'token')
        self.assertEqual(result['status'], 'error')


class CounterTests(unittest.TestCase):
    """The first live run died on str > int. Counters are strings in the API."""

    def test_string_counters(self):
        self.assertFalse(e._errors({'errors': '0'}))
        self.assertTrue(e._errors({'errors': '3'}))
        self.assertIsNone(e._errors({}))

    def test_unreadable_counter_is_unknown_not_health(self):
        for value in ('n/a', '-1', True, None):
            self.assertIsNone(e._errors({'errors': value}))

    def test_sitemap_lists_from_string_errors(self):
        def request(url, token, scheme, query=None):
            if url.endswith('/sitemaps'):
                return {'sitemap': [{'path': 'a.xml', 'errors': '0'},
                                    {'path': 'b.xml', 'errors': '2'}]}
            if 'searchAnalytics' in url:
                return {'rows': [{'clicks': 1, 'impressions': 2}]}
            return {'siteUrl': 'sc-domain:scm-news.ru'}
        result = e.google_snapshot(('a', 'b', 'c'), request=request,
                                   refresh=lambda *a: 'token')
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['sitemaps'], ['a.xml'])
        self.assertEqual(result['sitemaps_with_errors'], ['b.xml'])


class BuildTests(unittest.TestCase):
    def test_document_is_assembled_in_memory(self):
        loaded = e.build({'status': 'ok'}, {'status': 'ok'})
        self.assertEqual(sorted(loaded), ['generated_at', 'google', 'note', 'site', 'yandex'])
        self.assertIn('read-only', loaded['note'].lower())

    def test_summary_does_not_echo_arbitrary_provider_fields(self):
        canonical = e.SITE + 'sitemap.xml'
        text = e.summary({'generated_at': 'now',
                          'yandex': {'status': 'ok', 'sitemaps': [canonical, 'provider-secret-token'],
                                     'sitemaps_detail': [{'url': canonical, 'last_access': 'provider-secret-token',
                                                          'urls': 'provider-secret-token', 'errors': None}],
                                     'recrawl_quota_remaining': 'provider-secret-token',
                                     'diagnostics_present': ['provider-secret-token']},
                          'google': {'status': 'ok', 'sitemaps_with_errors': ['provider-secret-token'],
                                     'sitemaps_unknown': ['provider-secret-token']}})
        self.assertNotIn('provider-secret-token', text)
        self.assertIn('неизвестно', text)
        self.assertIn('1 карт', text)

    def test_summary_states_errors_instead_of_hiding_them(self):
        text = e.summary({'generated_at': 'now',
                          'yandex': {'status': 'error', 'error': 'no token'},
                          'google': {'status': 'error', 'error': 'quota'}})
        self.assertIn('no token', text)
        self.assertIn('quota', text)


class PrivateDeliveryTests(unittest.TestCase):
    def env(self, tmp):
        return {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
                'GITHUB_REPOSITORY_ID': '1102759388', 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true',
                'SCM_WM_YANDEX_ACCESS_TOKEN': 'ytoken', 'SCM_WM_GOOGLE_CLIENT_ID': 'id',
                'SCM_WM_GOOGLE_CLIENT_SECRET': 'secret', 'SCM_WM_GOOGLE_REFRESH_TOKEN': 'refresh',
                'GITHUB_STEP_SUMMARY': str(Path(tmp) / 'summary'), 'SNAPSHOT_PATH': str(Path(tmp) / 'snap')}

    def test_delivers_privately_without_report_files_or_log_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = io.StringIO()
            yandex = {'status': 'ok', 'recrawl_quota_remaining': 987654, 'diagnostics': {}}
            google = {'status': 'error', 'error': 'private error'}
            with mock.patch.dict(os.environ, self.env(tmp), clear=True), \
                    mock.patch.object(e.telegram_report, 'preflight_sensitive', return_value=('bot', 'chat')), \
                    mock.patch.object(e, 'yandex_snapshot', return_value=yandex), \
                    mock.patch.object(e, 'google_snapshot', return_value=google), \
                    mock.patch.object(e.telegram_report, 'send_sensitive_text', return_value=1) as send, \
                    contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
                self.assertEqual(e.main(), 1)  # Partial report is sent but remains a failed run.
            self.assertIn('987654', send.call_args.args[0])
            self.assertIn('private error', send.call_args.args[0])
            self.assertNotIn('987654', log.getvalue())
            self.assertNotIn('private error', log.getvalue())
            self.assertFalse(Path(tmp, 'summary').exists())
            self.assertFalse(Path(tmp, 'snap').exists())

    def test_legacy_schedule_fails_closed_when_wif_is_selected_or_paused(self):
        with tempfile.TemporaryDirectory() as tmp:
            for switch in ('true', 'false', 'TRUE', 'unexpected'):
                env = {**self.env(tmp), 'SCM_WIF_SCHEDULES_ENABLED': switch}
                with self.subTest(switch=switch), mock.patch.dict(os.environ, env, clear=True), \
                        mock.patch.object(e.telegram_report, 'preflight_sensitive') as preflight, \
                        mock.patch.object(e, 'yandex_snapshot') as yandex, \
                        mock.patch.object(e, 'google_snapshot') as google, \
                        mock.patch.object(e.telegram_report, 'send_sensitive_text') as send, \
                        contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(e.main(), 1)
                preflight.assert_not_called(); yandex.assert_not_called()
                google.assert_not_called(); send.assert_not_called()

    def test_manual_legacy_snapshot_remains_available_with_wif_selected(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**self.env(tmp), 'GITHUB_EVENT_NAME': 'workflow_dispatch',
                   'SCM_WIF_SCHEDULES_ENABLED': 'true'}
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(e.telegram_report, 'preflight_sensitive', return_value=('bot', 'chat')), \
                    mock.patch.object(e, 'yandex_snapshot', return_value={'status': 'ok'}) as yandex, \
                    mock.patch.object(e, 'google_snapshot', return_value={'status': 'ok'}) as google, \
                    mock.patch.object(e.telegram_report, 'send_sensitive_text') as send, \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(e.main(), 0)
            yandex.assert_called_once(); google.assert_called_once(); send.assert_called_once()

    def test_no_collection_without_owner_opt_in_and_preflight(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = self.env(tmp)
            with mock.patch.dict(os.environ, {**env, 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': ''}, clear=True), \
                    mock.patch.object(e, 'yandex_snapshot') as yandex:
                self.assertEqual(e.main(), 1)
                yandex.assert_not_called()
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(e.telegram_report, 'preflight_sensitive', side_effect=ValueError('private')), \
                    mock.patch.object(e, 'yandex_snapshot') as yandex:
                self.assertEqual(e.main(), 1)
                yandex.assert_not_called()


if __name__ == '__main__':
    unittest.main()
