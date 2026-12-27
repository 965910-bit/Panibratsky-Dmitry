"""reviews.html must allow the page's own requests: the review list and the form
talk to Supabase (REST), and visitor counting posts to /api/pv. A `connect-src 'none'`
policy silently blocks all of them, so the published reviews never appear."""
import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class ReviewsCspTests(unittest.TestCase):
    def setUp(self):
        self.html = (REPO_ROOT / 'reviews.html').read_text(encoding='utf-8')
        self.config = (REPO_ROOT / 'js' / 'scm-supabase-config.js').read_text(encoding='utf-8')

    def connect_src(self):
        csp = re.search(r'http-equiv="Content-Security-Policy"\s+content="([^"]*)"', self.html)
        self.assertIsNotNone(csp, 'reviews.html has no CSP meta')
        directive = re.search(r'connect-src([^;]*)', csp.group(1))
        self.assertIsNotNone(directive, 'connect-src directive missing')
        return directive.group(1).split()

    def test_supabase_host_from_config_is_allowed(self):
        match = re.search(r"url\s*:\s*['\"]https://([a-z0-9.-]+\.supabase\.co)", self.config)
        self.assertIsNotNone(match, 'Supabase URL not found in public config')
        self.assertIn('https://' + match.group(1), self.connect_src())

    def test_connect_src_is_not_none_and_allows_same_origin(self):
        sources = self.connect_src()
        self.assertNotIn("'none'", sources)
        self.assertIn("'self'", sources)


if __name__ == '__main__':
    unittest.main()
