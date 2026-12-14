"""Unit tests for scripts/news_digest.py — offline, synthetic feeds."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('news_digest', ROOT / 'scripts' / 'news_digest.py')
digest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(digest)


def item(link, title='Заголовок', source='Google Alert', category='логистика',
         pub='Mon, 14 Dec 2026 10:00:00 +0000'):
    return {'link': link, 'title': title, 'source': source, 'category': category, 'pubDate': pub}


PREV = [item('https://example.com/1'), item('https://example.com/2')]
NEW = PREV + [item('https://example.com/3', 'Новая статья про склады', 'АТИ (новости)', 'склады',
                    'Sun, 13 Dec 2026 09:00:00 +0000')]


class DigestTests(unittest.TestCase):
    def test_counts_sources_and_headlines(self):
        text = digest.build_digest(PREV, NEW)
        self.assertIn('В ленте: 3 записей (было 2); новых: 1', text)
        self.assertIn('АТИ (новости) — 1', text)
        self.assertIn('Новая статья про склады', text)
        self.assertIn('2026-12-13', text)

    def test_no_new_items(self):
        text = digest.build_digest(PREV, PREV)
        self.assertIn('Новых записей в этом сборе нет', text)

    def test_removed_count(self):
        text = digest.build_digest(PREV, PREV[:1])
        self.assertIn('ушло из ленты: 1', text)

    def test_bad_date_does_not_crash(self):
        bad = [item('https://example.com/9', pub='не дата')]
        text = digest.build_digest([], bad)
        self.assertIn('новых: 1', text)

    def test_cli_usage(self):
        self.assertEqual(digest.main([]), 2)


if __name__ == '__main__':
    unittest.main()
