import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import yandex_permissions_audit as a


class VerdictTests(unittest.TestCase):
    def test_success(self):
        self.assertEqual(a.verdict({'ok': True}), 'ok')

    def test_missing_scope_is_named(self):
        """Yandex says 403 + 'Required scope' when the grant is too narrow."""
        result = a.verdict({'ok': False, 'status': 403, 'error_code': 'ACCESS_FORBIDDEN',
                            'error_message': 'Required scope: COMMON'})
        self.assertTrue(result.startswith('NO_SCOPE'))
        self.assertIn('COMMON', result)

    def test_forbidden_without_scope_wording(self):
        result = a.verdict({'ok': False, 'status': 403,
                            'error_code': 'ACCESS_FORBIDDEN',
                            'error_message': 'host is not verified'})
        self.assertTrue(result.startswith('FORBIDDEN'))

    def test_expired_token_is_not_confused_with_permissions(self):
        """401 and 403 have opposite fixes; conflating them loops forever."""
        self.assertEqual(a.verdict({'ok': False, 'status': 401}), 'TOKEN_EXPIRED')

    def test_gateway_timeout_is_reported_as_server_side(self):
        result = a.verdict({'ok': False, 'status': 504, 'error_code': None,
                            'error_message': ''})
        self.assertTrue(result.startswith('server_504'))

    def test_network_failure(self):
        result = a.verdict({'ok': False, 'status': None, 'error_code': 'NETWORK',
                            'error_message': 'URLError'})
        self.assertIn('NETWORK', result)


class DetailTests(unittest.TestCase):
    def test_successful_write_detail_is_kept(self):
        """A 202 carries task_id and quota_remainder; that proves it landed."""
        import io, json as j
        class Response:
            status = 202
            def read(self, n=None):
                return j.dumps({'task_id': 't-1', 'quota_remainder': 49}).encode()
            def __enter__(self): return self
            def __exit__(self, *a): return False
        original = a.urllib.request.urlopen
        a.urllib.request.urlopen = lambda req, timeout=None: Response()
        try:
            result = a.call('https://api.webmaster.yandex.net/v4/x', 't', method='POST',
                            body={'url': 'https://scm-news.ru/'})
        finally:
            a.urllib.request.urlopen = original
        self.assertTrue(result['ok'])
        self.assertEqual(result['detail']['task_id'], 't-1')
        self.assertEqual(result['detail']['quota_remainder'], 49)


class ShapeTests(unittest.TestCase):
    def test_every_endpoint_has_a_label_and_a_method(self):
        rows = a.endpoints(1, 'https:scm-news.ru:443')
        self.assertTrue(len(rows) >= 6)
        for label, url, method, body in rows:
            self.assertTrue(label)
            self.assertTrue(url.startswith(a.YANDEX_API + '/'))
            self.assertIn(method, ('GET', 'POST'))

    def test_exactly_one_write_is_attempted(self):
        """A probe must not turn into a batch of writes."""
        writes = [r for r in a.endpoints(1, 'h') if r[2] == 'POST']
        self.assertEqual(len(writes), 1)
        self.assertIn('recrawl', writes[0][1])

    def test_the_write_targets_the_site_root(self):
        writes = [r for r in a.endpoints(1, 'h') if r[2] == 'POST']
        self.assertEqual(writes[0][3]['url'], 'https://scm-news.ru/')

    def test_reads_that_need_verify_are_included(self):
        """If these pass, the token already holds verify and 504 is not scope."""
        urls = ' '.join(r[1] for r in a.endpoints(1, 'h'))
        for needed in ('/summary', '/sqi-history', '/search-queries/popular'):
            self.assertIn(needed, urls)

    def test_host_id_is_url_encoded(self):
        rows = a.endpoints(1, 'https:scm-news.ru:443')
        self.assertTrue(all(':' not in r[1].split('/hosts/')[1].split('/')[0]
                            for r in rows[1:]))


if __name__ == '__main__':
    unittest.main()
