"""Unit tests for scripts/news_topic_history.py — offline."""
import importlib.util
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('news_topic_history', ROOT / 'scripts' / 'news_topic_history.py')
hist = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hist)


def item(link, category='склады', source='АТИ (новости)'):
    return {'link': link, 'title': 't', 'category': category, 'source': source}


class HistoryTests(unittest.TestCase):
    def test_fresh_and_update_same_day_merges(self):
        prev = [item('a')]
        new = [item('a'), item('b'), item('c', 'транспорт')]
        h = hist.update_history({}, '2026-12-14', hist.fresh_items(prev, new))
        self.assertEqual(h['2026-12-14']['new'], 2)
        self.assertEqual(h['2026-12-14']['topics']['Склады'], 1)
        h = hist.update_history(h, '2026-12-14', [item('d')])
        self.assertEqual(h['2026-12-14']['new'], 3)

    def test_day_without_new_items_leaves_no_trace(self):
        self.assertEqual(hist.update_history({}, '2026-12-14', []), {})
        h = {'2026-12-13': {'new': 5, 'topics': {'Склады': 5}, 'sources': {}}}
        self.assertEqual(hist.update_history(h, '2026-12-14', []), h)

    def test_weekly_trends_need_volume(self):
        h = {'2026-12-13': {'new': 5, 'topics': {'Склады': 5}, 'sources': {}},
             '2026-12-05': {'new': 1, 'topics': {'Склады': 1}, 'sources': {}}}
        lines = hist.weekly_trends(h, today=date(2026, 12, 14))
        self.assertTrue(any('Склады' in x for x in lines))
        self.assertEqual(hist.weekly_trends({}, today=date(2026, 12, 14)), [])

    def test_digest_shows_trends_block(self):
        import importlib.util as iu
        spec2 = iu.spec_from_file_location('news_digest', ROOT / 'scripts' / 'news_digest.py')
        d = iu.module_from_spec(spec2)
        spec2.loader.exec_module(d)
        h = {'2026-12-13': {'new': 6, 'topics': {'Склады': 6}, 'sources': {}},
             '2026-12-05': {'new': 1, 'topics': {'Склады': 1}, 'sources': {}}}
        # Фиксированный today: окно weekly_trends — последние 7 дней, поэтому
        # даты истории (13/05.12) должны попадать в него независимо от календаря.
        text = d.build_digest([], [item('x')], h, today=date(2026, 12, 14))
        self.assertIn('Темы недели', text)


if __name__ == '__main__':
    unittest.main()
