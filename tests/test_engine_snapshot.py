import json, sys, tempfile, unittest
from pathlib import Path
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
                                     'sitemaps_detail': [{'last_access': '2026-10-08',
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
            raise RuntimeError('quota')
        result = e.google_snapshot(('a', 'b', 'c'), request=boom,
                                   refresh=lambda *a: 'token')
        self.assertEqual(result['status'], 'error')
        self.assertIn('quota', result['error'])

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


class CounterTests(unittest.TestCase):
    """The first live run died on str > int. Counters are strings in the API."""

    def test_string_counters(self):
        self.assertFalse(e._errors({'errors': '0'}))
        self.assertTrue(e._errors({'errors': '3'}))
        self.assertFalse(e._errors({}))

    def test_unreadable_counter_is_an_error_not_health(self):
        self.assertTrue(e._errors({'errors': 'n/a'}))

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
    def test_file_is_written_and_readable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'snap.json'
            e.build(str(path), {'status': 'ok'}, {'status': 'ok'})
            loaded = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(sorted(loaded), ['generated_at', 'google', 'note', 'site', 'yandex'])
            self.assertIn('read-only', loaded['note'].lower())

    def test_summary_states_errors_instead_of_hiding_them(self):
        text = e.summary({'generated_at': 'now',
                          'yandex': {'status': 'error', 'error': 'no token'},
                          'google': {'status': 'error', 'error': 'quota'}})
        self.assertIn('no token', text)
        self.assertIn('quota', text)


class PublishTests(unittest.TestCase):
    def test_comment_carries_marker_and_no_secrets(self):
        seen = {}

        def call(url, token, *, method='GET', body=None):
            seen['url'] = url
            seen['body'] = body['body']
            return {'id': 7}

        doc = {'generated_at': 'now', 'site': e.SITE, 'note': 'x',
               'yandex': {'status': 'ok', 'recrawl_quota_remaining': 50},
               'google': {'status': 'error', 'error': 'quota'}}
        result = e.publish(doc, 'owner/repo', 'token', call=call)
        self.assertEqual(result, 7)
        self.assertIn('/issues/244/comments', seen['url'])
        self.assertTrue(seen['body'].startswith(e.MARKER))
        self.assertIn('quota', seen['body'])
        self.assertNotIn('token', seen['body'])

    def test_missing_credentials_skip_quietly(self):
        self.assertIsNone(e.publish({}, 'owner/repo', ''))
        self.assertIsNone(e.publish({}, 'not a repo', 'token', call=lambda *a, **k: None))


if __name__ == '__main__':
    unittest.main()
