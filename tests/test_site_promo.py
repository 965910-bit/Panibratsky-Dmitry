"""Review-queue post builders for the Telegram promo script.

Covers indexable filtering, UTM links, the single-draft source_url contract
of telegram-review /intake, and text limits.
"""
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

SECOND_HTML = INDEXABLE_HTML.replace('Калькулятор точки заказа', 'Дайджест недели')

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

    def test_single_page_post_carries_title_description_and_utm(self):
        page = self.write('calc.html', INDEXABLE_HTML)
        post = site_promo.build_update_post([page], 'site-update-2026-12-24')
        self.assertIn('📌 Новое на SCM News: Калькулятор точки заказа', post)
        self.assertIn('Расчёт ROP и страхового запаса.', post)
        self.assertIn('utm_source=telegram', post)
        self.assertIn('utm_medium=post', post)
        self.assertIn('utm_campaign=site-update-2026-12-24', post)
        self.assertIn('https://scm-news.ru/calc.html?', post)

    def test_multi_page_post_is_one_combined_list(self):
        first = self.write('one.html', INDEXABLE_HTML)
        second = self.write('two.html', SECOND_HTML)
        post = site_promo.build_update_post([first, second], 'site-update-2026-12-24')
        self.assertIn('📌 Новое на SCM News — 2 материала:', post)
        self.assertIn('• Калькулятор точки заказа', post)
        self.assertIn('• Дайджест недели', post)
        self.assertIn('utm_source=telegram', post)

    def test_source_url_is_clean_and_per_page(self):
        page = self.write('calc.html', INDEXABLE_HTML)
        self.assertEqual(site_promo.page_clean_url(page), 'https://scm-news.ru/calc.html')

    def test_digest_post_lists_titles_and_home_link(self):
        first = self.write('one.html', INDEXABLE_HTML)
        second = self.write('two.html', SECOND_HTML)
        post = site_promo.build_digest_post([first, second], 'weekly-digest-2026-W52')
        self.assertIn('📅 Итоги недели — SCM News', post)
        self.assertIn('• Калькулятор точки заказа', post)
        self.assertIn('• Дайджест недели', post)
        self.assertIn('utm_source=telegram', post)
        self.assertIn('utm_medium=digest', post)
        self.assertIn('https://scm-news.ru/?', post)

    def test_clamp_keeps_worker_limits(self):
        source = 'https://scm-news.ru/calc.html'
        text = 'я' * 4000
        clamped = site_promo.clamp_text(text, source)
        self.assertLessEqual(len(clamped), site_promo.MAX_TEXT)
        self.assertLessEqual(len(clamped) + len(source), site_promo.MAX_TEXT_PLUS_URL)

    def test_submit_without_secret_reports_skip(self):
        import os
        old = os.environ.pop('REVIEW_INTAKE_SECRET', None)
        self.addCleanup(lambda: os.environ.setdefault('REVIEW_INTAKE_SECRET', old) if old else None)
        status, detail = site_promo.submit_intake('text', 'https://scm-news.ru/x.html')
        self.assertEqual(status, 'skip')
        self.assertIn('REVIEW_INTAKE_SECRET', detail)

    def test_report_exit_codes(self):
        self.assertEqual(site_promo.report('queued', 'ok'), 0)
        self.assertEqual(site_promo.report('skip', 'ok'), 0)
        self.assertEqual(site_promo.report('conflict', 'ok'), 0)
        self.assertEqual(site_promo.report('uncertain', 'ok'), 0)
        self.assertEqual(site_promo.report('retry', 'ok'), 0)
        self.assertEqual(site_promo.report('error', 'HTTP 403'), 1)

    def test_map_intake_response_covers_worker_contract(self):
        self.assertEqual(site_promo.map_intake_response(201, 'Draft queued')[0], 'queued')
        self.assertEqual(site_promo.map_intake_response(409, 'x')[0], 'conflict')
        self.assertEqual(site_promo.map_intake_response(503, 'x')[0], 'uncertain')
        status, detail = site_promo.map_intake_response(403, '{"error":"Forbidden"}')
        self.assertEqual(status, 'error')
        self.assertIn('Forbidden', detail)
        status, detail = site_promo.map_intake_response(0, 'fetch failed')
        self.assertEqual(status, 'retry')
        self.assertIn('fetch failed', detail)
        self.assertEqual(site_promo.map_intake_response(418, 'teapot')[0], 'retry')


if __name__ == '__main__':
    unittest.main()
