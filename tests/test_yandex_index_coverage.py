import contextlib, io, sys, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import yandex_index_coverage as m
from webmaster_actions import ApiError, NetworkError

S = 'https://scm-news.ru/'


def site(*names):
    return [S + n for n in names]


class ReportTests(unittest.TestCase):
    def test_counts_only_sitemap_urls_that_are_in_search(self):
        data = {'searchable_pages_count': 2,
                'in_search': [{'url': S + 'a.html'}, {'url': S + 'stray.html'}],
                'events': [], 'indexed': []}
        result = m.report(data, site('a.html', 'b.html'))
        self.assertEqual(result['in_search'], 1)          # stray.html not counted
        self.assertEqual(result['missing'], 1)
        self.assertIn(S + 'stray.html', result['in_search_not_in_sitemap'])

    def test_reason_comes_from_the_latest_event(self):
        data = {'in_search': [], 'indexed': [],
                'events': [
                    {'url': S + 'a.html', 'event': 'REMOVED_FROM_SEARCH',
                     'reason': 'LOW_QUALITY', 'event_date': '2026-11-01'},
                    {'url': S + 'a.html', 'event': 'APPEARED_IN_SEARCH',
                     'reason': None, 'event_date': '2026-11-05'}]}
        buckets = m.report(data, site('a.html'))['buckets']
        self.assertEqual(list(buckets), ['APPEARED_NOT_IN_SAMPLE'])

    def test_each_gap_gets_its_own_label(self):
        data = {'in_search': [], 'indexed': [{'url': S + 'crawled.html', 'status': 'HTTP_2XX'}],
                'events': []}
        buckets = m.report(data, site('crawled.html', 'unknown.html'))['buckets']
        self.assertEqual(buckets['NO_EVENT'][0]['url'], S + 'crawled.html')
        self.assertEqual(buckets['NEVER_SEEN'][0]['url'], S + 'unknown.html')

    def test_noindex_is_reported_with_its_sentence(self):
        data = {'in_search': [], 'indexed': [],
                'events': [{'url': S + 'a.html', 'event': 'REMOVED_FROM_SEARCH',
                            'reason': 'NO_INDEX', 'event_date': '2026-11-01'}]}
        result = m.report(data, site('a.html'))
        text = '\n'.join(m.lines(result))
        self.assertIn('NO_INDEX', text)
        self.assertIn('noindex', text)

    def test_missing_sample_does_not_claim_missing_indexation_or_crawl(self):
        result = m.report({'in_search': [], 'events': [], 'indexed': []}, site('a.html'))
        text = '\n'.join(m.lines(result))
        self.assertIn('нет в выборке', text)
        self.assertIn('не доказывает исключение', text)
        self.assertIn('это не доказывает, что он не загружался', text)
        self.assertNotIn('нет в поиске', text)

    def test_every_reason_in_the_dictionary_has_a_sentence(self):
        for code in ('NOTHING_FOUND', 'DUPLICATE', 'LOW_QUALITY', 'ROBOTS_URL_ERROR',
                     'NOT_CANONICAL', 'NEVER_SEEN', 'NO_EVENT', 'APPEARED_NOT_IN_SAMPLE'):
            self.assertTrue(m.REASONS[code].strip())

    def test_http_error_carries_the_code_through(self):
        data = {'in_search': [], 'indexed': [{'url': S + 'a.html', 'status': 'HTTP_4XX',
                                              'http_code': 404}],
                'events': [{'url': S + 'a.html', 'event': 'REMOVED_FROM_SEARCH',
                            'reason': 'HTTP_ERROR', 'event_date': '2026-11-01'}]}
        item = m.report(data, site('a.html'))['buckets']['HTTP_ERROR'][0]
        self.assertEqual(item['http_code'], 404)


class RetryTests(unittest.TestCase):
    def test_network_error_is_waited_out(self):
        calls = []
        def request(url, token, scheme):
            calls.append(url)
            if len(calls) < 3:
                raise NetworkError('network error')
            return {'samples': [{'url': S + 'a.html'}], 'count': 1}
        original = m.time.sleep
        m.time.sleep = lambda s: None
        try:
            result = m._fetch(S + 'x', 't', request)
        finally:
            m.time.sleep = original
        self.assertEqual(len(calls), 3)
        self.assertEqual(result['count'], 1)

    def test_forbidden_is_not_retried(self):
        """403 means the token lacks rights; waiting changes nothing."""
        calls = []
        def request(url, token, scheme):
            calls.append(url)
            raise ApiError(403, 'ACCESS_FORBIDDEN')
        with self.assertRaises(ApiError):
            m._fetch(S + 'x', 't', request)
        self.assertEqual(len(calls), 1)

    def test_retry_does_not_log_host_or_url(self):
        log = io.StringIO()
        def request(url, token, scheme):
            raise ApiError(403, 'ACCESS_FORBIDDEN')
        with contextlib.redirect_stdout(log), self.assertRaises(ApiError):
            m._fetch('https://example.invalid/hosts/private-host/path?secret=private', 't', request)
        self.assertNotIn('private', log.getvalue())
        self.assertNotIn('example.invalid', log.getvalue())

    def test_gives_up_after_the_bound(self):
        calls = []
        def request(url, token, scheme):
            calls.append(url)
            raise NetworkError('down')
        original = m.time.sleep
        m.time.sleep = lambda s: None
        try:
            with self.assertRaises(NetworkError):
                m._fetch(S + 'x', 't', request)
        finally:
            m.time.sleep = original
        self.assertEqual(len(calls), 3)


class PagingTests(unittest.TestCase):
    def test_short_page_stops_paging(self):
        calls = []

        def request(url, token, scheme):
            calls.append(url)
            return {'samples': [{'url': S + 'a.html'}], 'count': 1}
        items = m._paged(S + 'x', 't', 'samples', request)
        self.assertEqual(len(items), 1)
        self.assertEqual(len(calls), 1)  # no second call after a short page

    def test_paging_stops_at_the_count(self):
        calls = []

        def request(url, token, scheme):
            calls.append(url)
            start = int(url.split('offset=')[1].split('&')[0])
            chunk = [{'url': S + f'{i}.html'} for i in range(start, min(start + 100, 150))]
            return {'samples': chunk, 'count': 150}
        items = m._paged(S + 'x', 't', 'samples', request)
        self.assertEqual(len(items), 150)
        self.assertEqual(len(calls), 2)

    def test_malformed_answer_raises_instead_of_silently_empty(self):
        for response in ({'wrong_key': []}, {'samples': [None]}):
            with self.subTest(response=response), self.assertRaises(m.ActionError):
                m._paged(S + 'x', 't', 'samples', lambda *args: response)

    def test_pagination_limit_is_not_silently_reported_as_complete(self):
        response = {'samples': [{}] * m.PAGE, 'count': m.PAGE * 3}
        with mock.patch.object(m, 'MAX_PAGES', 2), mock.patch.object(m.time, 'sleep'):
            with self.assertRaises(m.ActionError):
                m._paged(S + 'x', 't', 'samples', lambda *args: response)


if __name__ == '__main__':
    unittest.main()
