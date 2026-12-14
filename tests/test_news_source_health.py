"""Unit tests for scripts/news_source_health.py and news_categories.py — offline."""
import importlib.util
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / (name + '.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

health = load('news_source_health')
cats = load('news_categories')

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)
FEED = [{'pubDate': 'Mon, 14 Dec 2026 10:00:00 +0000'}]


class HealthTests(unittest.TestCase):
    def test_all_good_no_warnings(self):
        w = health.build_warnings(gmail_configured=True, direct_sources=3,
                                  feed_items=FEED, alerts_count=10, now=NOW)
        self.assertEqual(w, [])

    def test_missing_credentials_and_paused_sources(self):
        w = health.build_warnings(gmail_configured=False, direct_sources=0,
                                  feed_items=FEED, alerts_count=0, now=NOW)
        self.assertEqual(len(w), 2)

    def test_zero_alerts_with_credentials(self):
        w = health.build_warnings(gmail_configured=True, direct_sources=1,
                                  feed_items=FEED, alerts_count=0, now=NOW)
        self.assertEqual(len(w), 1)
        self.assertIn('0 кандидатов', w[0])

    def test_stale_feed(self):
        old = [{'pubDate': 'Sun, 01 Nov 2026 10:00:00 +0000'}]
        w = health.build_warnings(gmail_configured=True, direct_sources=1,
                                  feed_items=old, alerts_count=5, now=NOW)
        self.assertTrue(any('устарела' in x for x in w))


class CategoryTests(unittest.TestCase):
    def test_exact_and_language_variants(self):
        self.assertEqual(cats.normalize_category('logistics'), 'Логистика')
        self.assertEqual(cats.normalize_category('логистика'), 'Логистика')
        self.assertEqual(cats.normalize_category('Маркетплейсы'), 'Маркетплейсы и e-commerce')
        self.assertEqual(cats.normalize_category('складская логистика'), 'Склады')

    def test_keyword_fallback_and_other(self):
        self.assertEqual(cats.normalize_category('цифровой двойник'), 'Цифровые технологии')
        self.assertEqual(cats.normalize_category('дроны доставка'), 'Дроны и роботы')
        self.assertEqual(cats.normalize_category('что-то неизвестное'), 'Другое')
        self.assertEqual(cats.normalize_category('', 'Новая WMS для склада'), 'Цифровые технологии')
        self.assertEqual(cats.normalize_category(None), 'Другое')

    def test_canonical_set_is_closed(self):
        for raw in ['ВЭД', 'закупки', 'транспорт', 'экономика', 'цепи поставок']:
            self.assertIn(cats.normalize_category(raw), cats.CANONICAL)


if __name__ == '__main__':
    unittest.main()
