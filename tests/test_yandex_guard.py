import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import yandex_guard as y

SITEMAP = ('<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
           'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">%s</urlset>')
URL = '<url><loc>%s</loc>%s</url>'


class SitemapTests(unittest.TestCase):
    def write(self, root, body):
        (root / 'sitemap.xml').write_text(SITEMAP % body, encoding='utf-8')

    def test_repository_sitemap_passes(self):
        self.assertEqual(y.sitemap_findings(), [])

    def test_tag_yandex_ignores_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write(root, URL % ('https://scm-news.ru/a.html',
                                    '<changefreq>daily</changefreq>'
                                    '<image:image><image:loc>x.png</image:loc></image:image>'))
            findings = y.sitemap_findings(root)
            self.assertEqual(len(findings), 1)
            self.assertIn('image', findings[0])

    def test_supported_optional_tags_are_not_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write(root, URL % ('https://scm-news.ru/a.html',
                                    '<lastmod>2026-12-03</lastmod><priority>0.8</priority>'))
            self.assertEqual(y.sitemap_findings(root), [])

    def test_foreign_domain_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write(root, URL % ('https://other.test/a.html', ''))
            self.assertIn('not on', y.sitemap_findings(root)[0])

    def test_broken_xml_is_reported_not_crashed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'sitemap.xml').write_text('<urlset>', encoding='utf-8')
            self.assertIn('not valid XML', y.sitemap_findings(root)[0])

    def test_empty_sitemap_is_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write(root, '')
            self.assertEqual(y.sitemap_findings(root), [])


class IconTests(unittest.TestCase):
    def test_repository_declares_yandex_sizes(self):
        self.assertEqual(y.icon_findings(), [])

    def test_missing_size_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 16 and 32 only: no 120
            ico = b'\x00\x00\x01\x00' + (2).to_bytes(2, 'little')
            for width in (16, 32):
                ico += bytes([width, width, 0, 0]) + b'\x00' * 12
            (root / 'favicon.ico').write_bytes(ico)
            self.assertEqual(y.icon_findings(root), [120])


if __name__ == '__main__':
    unittest.main()
