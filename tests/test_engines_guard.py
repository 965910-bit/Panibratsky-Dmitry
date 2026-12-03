import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import engines_guard as g

PAGE = ('<html><head><meta name="robots" content="%s">'
        '<link rel="canonical" href="%s"></head><body></body></html>')
SM = ('<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
      '<url><loc>https://scm-news.ru/page.html</loc></url></urlset>')


class Tests(unittest.TestCase):
    def build(self, root, robots='index, follow', canonical='https://scm-news.ru/page.html'):
        (root / 'page.html').write_text(PAGE % (robots, canonical), encoding='utf-8')
        (root / 'index.html').write_text(
            PAGE % (robots, 'https://scm-news.ru/'), encoding='utf-8')
        (root / 'sitemap.xml').write_text(
            SM.replace('</urlset>',
                       '<url><loc>https://scm-news.ru/</loc></url></urlset>'),
            encoding='utf-8')

    def test_repository_has_no_conflicts(self):
        self.assertEqual(g.check(), [])

    def test_page_that_blocks_both_but_is_in_sitemap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.build(root, robots='noindex, follow')
            problems = g.check(root)
            self.assertTrue(any('noindex' in p for p in problems))

    def test_unknown_directive_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.build(root, robots='index, follow, no-indexer')
            self.assertTrue(any('no engine documents' in p for p in g.check(root)))

    def test_google_only_directive_is_not_a_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.build(root, robots='index, follow, max-image-preview:large, max-snippet:-1')
            self.assertEqual(g.check(root), [])

    def test_two_canonicals_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'index.html').write_text(
                PAGE % ('index, follow', 'https://scm-news.ru/'), encoding='utf-8')
            (root / 'page.html').write_text(
                PAGE % ('index, follow', 'https://scm-news.ru/page.html')
                + '<link rel="canonical" href="https://scm-news.ru/other.html">', encoding='utf-8')
            (root / 'sitemap.xml').write_text(
                SM.replace('</urlset>',
                           '<url><loc>https://scm-news.ru/</loc></url></urlset>'),
                encoding='utf-8')
            self.assertTrue(any('canonical' in p for p in g.check(root)))

    def test_offsite_canonical_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.build(root, canonical='https://other.test/page.html')
            self.assertTrue(any('off-site' in p for p in g.check(root)))

    def test_missing_file_listed_in_sitemap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'sitemap.xml').write_text(SM, encoding='utf-8')
            self.assertTrue(any('missing' in p for p in g.check(root)))

    def test_bare_domain_maps_to_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'index.html').write_text(
                PAGE % ('index, follow', 'https://scm-news.ru/'), encoding='utf-8')
            (root / 'sitemap.xml').write_text(
                SM.replace('https://scm-news.ru/page.html', 'https://scm-news.ru/'),
                encoding='utf-8')
            self.assertEqual(g.check(root), [])


if __name__ == '__main__':
    unittest.main()
