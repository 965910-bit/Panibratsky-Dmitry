import sys
from pathlib import Path
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import live_http_diagnostic as http


class LiveHTTPDiagnosticTests(unittest.TestCase):
    def test_fixed_urls_and_errors(self):
        seen = []
        def fetch(url):
            seen.append(url)
            if 'www.' in url: raise urllib.error.URLError('no connection')
            return 301, {'Location': 'https://scm-news.ru/', 'Strict-Transport-Security': 'max-age=300'}
        result = http.probe(fetch)
        self.assertEqual(seen, list(http.URLS.values()))
        self.assertEqual(result['http_apex']['location'], 'https://scm-news.ru/')
        self.assertEqual(result['https_apex']['hsts'], 'max-age=300')
        self.assertEqual(result['https_www'], {'error': 'network'})
        self.assertEqual(result['missing']['status'], 301)

    def test_does_not_expose_redirect_parameters(self):
        self.assertEqual(http.safe_location('https://scm-news.ru/?token=private'), 'redacted redirect with parameters or credentials')
        self.assertEqual(http.safe_location('https://external.example/path'), 'other origin')
        self.assertEqual(http.safe_location('/somewhere'), '/somewhere')

    def test_fixed_get_and_head_googlebot_user_agent_inspect_only_safe_flags(self):
        calls = []
        def fetch(url, *, method, googlebot):
            calls.append((url, method, googlebot))
            if url.startswith('http:'):
                return 301, {'Location':'https://scm-news.ru/business-plan.html'}
            return 200, {'X-Robots-Tag':'googlebot: noindex',
                         'Link':'<https://private.example/secret>; rel="canonical"',
                         'Set-Cookie':'do-not-output'}
        result = http.page_probe(fetch)
        self.assertEqual(len(calls), len(http.PAGE_URLS) * 2)
        self.assertEqual({u for u, _, _ in calls}, set(http.PAGE_URLS.values()))
        self.assertEqual({method for _, method, _ in calls}, {'GET', 'HEAD'})
        self.assertTrue(all(googlebot for _, _, googlebot in calls))
        self.assertEqual(result['http_business_plan_get']['location'], 'https://scm-news.ru/business-plan.html')
        self.assertTrue(result['https_prompts_get']['x_robots_noindex'])
        self.assertTrue(result['https_prompts_head']['http_canonical_present'])
        self.assertNotIn('private', str(result))
        self.assertNotIn('do-not-output', str(result))

    def test_fetch_sends_head_and_simulated_agent_without_following_redirects(self):
        response = mock.MagicMock()
        response.status = 200
        response.headers = {}
        with mock.patch.object(http.urllib.request, 'build_opener') as build:
            build.return_value.open.return_value = response
            self.assertEqual(http.fetch(http.PAGE_URLS['https_prompts'], method='HEAD', googlebot=True), (200, {}))
            handler = build.call_args.args[0]
            self.assertIs(handler, http.NoRedirect)
            request = build.return_value.open.call_args.args[0]
            self.assertEqual(request.get_method(), 'HEAD')
            self.assertEqual(request.get_header('User-agent'), http.GOOGLEBOT_UA)
        with self.assertRaises(ValueError): http.fetch(http.PAGE_URLS['https_prompts'], method='POST')

    def test_page_probe_masks_errors_and_supports_repeated_headers(self):
        from email.message import Message
        headers = Message()
        headers.add_header('X-Robots-Tag', 'index')
        headers.add_header('X-Robots-Tag', 'googlebot: noindex')
        headers.add_header('Link', '<https://scm-news.ru/>; rel="alternate"')
        def fetch(url, *, method, googlebot):
            if method == 'HEAD': raise urllib.error.URLError('private details')
            return 200, headers
        result = http.page_probe(fetch)
        self.assertTrue(result['https_prompts_get']['x_robots_noindex'])
        self.assertFalse(result['https_prompts_get']['http_canonical_present'])
        self.assertEqual(result['https_prompts_head'], {'error':'network'})
        self.assertNotIn('private details', str(result))


if __name__ == '__main__': unittest.main()
