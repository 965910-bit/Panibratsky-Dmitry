import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import sitemap_reachability as r


class JudgeTests(unittest.TestCase):
    def test_clean_200_is_ok(self):
        self.assertEqual(r.judge({'url': 'u', 'status': 200, 'final': 'u',
                                  'type': 'text/html', 'error': None}), 'ok')

    def test_404_is_a_problem(self):
        self.assertEqual(r.judge({'url': 'u', 'status': 404, 'final': 'u',
                                  'type': 'text/html', 'error': None}), 'status_404')

    def test_redirect_is_a_problem(self):
        """Yandex counts a redirect where a 200 was promised."""
        self.assertEqual(r.judge({'url': 'u', 'status': 200, 'final': 'v',
                                  'type': 'text/html', 'error': None}), 'redirects')

    def test_pdf_answer_is_not_html(self):
        self.assertEqual(r.judge({'url': 'u', 'status': 200, 'final': 'u',
                                  'type': 'application/pdf', 'error': None}), 'not_html')

    def test_network_failure_is_named(self):
        self.assertEqual(r.judge({'url': 'u', 'status': None, 'final': 'u',
                                  'type': None, 'error': 'URLError'}), 'unreachable')


class ProbeTests(unittest.TestCase):
    def test_probe_reports_http_error_without_raising(self):
        class Opener:
            def open(self, request, timeout=None):
                raise r.urllib.error.HTTPError('u', 403, 'no', {}, None)
        result = r.probe('https://scm-news.ru/', opener=Opener())
        self.assertEqual(result['status'], 403)
        self.assertEqual(result['error'], 'http')
        self.assertEqual(r.judge(result), 'status_403')

    def test_probe_reports_network_failure_without_raising(self):
        class Opener:
            def open(self, request, timeout=None):
                raise r.urllib.error.URLError('blocked')
        result = r.probe('https://scm-news.ru/', opener=Opener())
        self.assertIsNone(result['status'])
        self.assertEqual(r.judge(result), 'unreachable')


if __name__ == '__main__':
    unittest.main()
