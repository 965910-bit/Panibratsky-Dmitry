"""Post builders for the Telegram promo script: links, filters, campaign tags."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('site_promo', ROOT / 'scripts' / 'site_promo.py')
site_promo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(site_promo)


INDEXABLE_HTML = '''<!doctype html>
<html lang="ru"><head>
<meta name="robots" content="index, follow, max-image-preview:large">
<title>Калькулятор точки заказа | SCM News</title>
<meta name="description" content="Расчёт ROP и страхового запаса.">
</head><body></body></html>'''

NOINDEX_HTML = '''<!doctype html>
<html lang="ru"><head>
<meta name="robots" content="noindex, nofollow">
<title>Служебная | SCM News</title>
</head><body></body></html>'''


class SitePromoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def write(self, name, content):
        path = self.dir / name
        path.write_text(content, encoding='utf-8')
        return path

    def test_indexable_filter_reads_robots_meta(self):
        self.assertTrue(site_promo.is_indexable(self.write('a.html', INDEXABLE_HTML)))
        self.assertFalse(site_promo.is_indexable(self.write('b.html', NOINDEX_HTML)))
        self.assertFalse(site_promo.is_indexable(self.dir / 'missing.html'))

    def test_title_and_description_come_from_the_page(self):
        page = self.write('calc.html', INDEXABLE_HTML)
        self.assertEqual(site_promo.page_title(page), 'Калькулятор точки заказа')
        self.assertEqual(site_promo.page_description(page), 'Расчёт ROP и страхового запаса.')

    def test_update_post_carries_utm_campaign(self):
        page = self.write('calc.html', INDEXABLE_HTML)
        posts = site_promo.build_update_posts([page], 'site-update-2026-12-24')
        self.assertEqual(len(posts), 1)
        post = posts[0]
        self.assertIn('📌 Новое на SCM News: Калькулятор точки заказа', post)
        self.assertIn('utm_source=telegram', post)
        self.assertIn('utm_medium=post', post)
        self.assertIn('utm_campaign=site-update-2026-12-24', post)
        self.assertIn('https://scm-news.ru/calc.html?', post)

    def test_digest_post_lists_titles_and_home_link(self):
        first = self.write('one.html', INDEXABLE_HTML)
        second = self.write('two.html', INDEXABLE_HTML.replace('Калькулятор точки заказа', 'Дайджест недели'))
        post = site_promo.build_digest_post([first, second], 'weekly-digest-2026-W52')
        self.assertIn('📅 Итоги недели — SCM News', post)
        self.assertIn('• Калькулятор точки заказа', post)
        self.assertIn('• Дайджест недели', post)
        self.assertIn('utm_source=telegram', post)
        self.assertIn('utm_medium=digest', post)
        self.assertIn('https://scm-news.ru/?', post)


if __name__ == '__main__':
    unittest.main()
