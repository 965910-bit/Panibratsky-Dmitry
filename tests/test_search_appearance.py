import tempfile
import unittest
from pathlib import Path

import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import search_appearance


def page(canonical, og_url=None, extra='', pad=''):
    og = f'{pad}<meta property="og:url" content="https://scm-news.ru/about.html">\n' if og_url else ''
    return (f'<html><head>\n{pad}<link rel="canonical" href="{canonical}">\n{extra}{og}'
            f'{pad}<title>Проверка</title>\n</head><body></body></html>')


class SearchAppearanceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / 'images').mkdir()
        (self.root / 'icons').mkdir()
        # 1x1 PNG: only dimensions are read by the generator.
        (self.root / 'preview.png').write_bytes(
            b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\x0dIHDR' + (1200).to_bytes(4, 'big')
            + (675).to_bytes(4, 'big') + b'\x08\x02\x00\x00\x00')
        self.cards = {'about.html': 'preview.png'}

    def render(self, html, cards=None):
        original_cards, original_root = search_appearance.CARDS, search_appearance.ROOT
        search_appearance.CARDS = cards or self.cards
        search_appearance.ROOT = self.root
        try:
            return search_appearance.render('about.html', html)
        finally:
            search_appearance.CARDS, search_appearance.ROOT = original_cards, original_root

    def test_directives_are_added_once_and_render_is_idempotent(self):
        html = self.render(page('https://scm-news.ru/about.html'))
        self.assertEqual(html.count('max-image-preview:large'), 1)
        self.assertEqual(html.count('rel="icon"'), 1)
        # Two by design: 180x180 for iOS, 120x120 because Yandex recommends
        # that size and may pick any declared icon.
        self.assertEqual(html.count('rel="apple-touch-icon"'), 2)
        self.assertIn('icon-120.png', html)
        self.assertEqual(html.count('rel="manifest"'), 1)
        self.assertEqual(html.count('property="og:image"'), 1)
        self.assertEqual(html.count('name="twitter:image"'), 1)
        self.assertEqual(self.render(html), html)

    def test_page_that_already_declares_120_does_not_get_a_second(self):
        """trends.html shipped 120x120 itself; regenerating must not double it."""
        html = self.render(page('https://scm-news.ru/about.html',
                                extra='<link rel="apple-touch-icon" href="icons/ios/icon-120.png" sizes="120x120">\n'))
        self.assertEqual(html.count('icon-120.png'), 1)
        self.assertEqual(self.render(html), html)

    def test_old_logo_and_duplicate_robots_are_replaced(self):
        html = self.render(page(
            'https://scm-news.ru/about.html',
            extra='<meta name="robots" content="noindex">\n<link rel="icon" href="icons/x.png">\n'
                  '<meta property="og:image" content="https://scm-news.ru/icons/logo-512.png">\n'))
        self.assertNotIn('noindex', html)
        self.assertNotIn('logo-512', html)
        self.assertEqual(html.count('rel="icon"'), 1)

    def test_existing_apple_touch_sizes_are_kept(self):
        html = self.render(page(
            'https://scm-news.ru/about.html',
            extra='<link rel="apple-touch-icon" href="icons/ios/icon-120.png" sizes="120x120">\n'))
        self.assertIn('icon-120.png', html)
        self.assertNotIn('icon-180.png', html)

    def test_named_og_url_anchor_keeps_head_before_closing_tag(self):
        html = self.render(page('https://scm-news.ru/about.html', og_url=True, pad='  '))
        self.assertLess(html.index('twitter:image'), html.index('</head>'))
        self.assertIn('  <meta property="og:image"', html)

    def test_missing_canonical_is_reported(self):
        with self.assertRaisesRegex(ValueError, 'canonical'):
            self.render('<html><head><title>x</title></head></html>')

    def test_site_wide_check_passes_on_repository(self):
        failures, stale = search_appearance.verify()
        self.assertEqual(failures, [])
        self.assertEqual(stale, [])


class ImageSizeTests(unittest.TestCase):
    def test_png_and_jpeg_dimensions(self):
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp, 'a.png')
            png.write_bytes(b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\x0dIHDR'
                            + (1200).to_bytes(4, 'big') + (675).to_bytes(4, 'big'))
            self.assertEqual(search_appearance.image_size(png), (1200, 675))
            jpeg = Path(tmp, 'a.jpg')
            jpeg.write_bytes(b'\xff\xd8\xff\xc0\x00\x11\x08'
                             + (630).to_bytes(2, 'big') + (1200).to_bytes(2, 'big') + b'\x00' * 12)
            self.assertEqual(search_appearance.image_size(jpeg), (1200, 630))
            other = Path(tmp, 'a.gif')
            other.write_bytes(b'GIF89a')
            self.assertIsNone(search_appearance.image_size(other))


if __name__ == '__main__':
    unittest.main()
