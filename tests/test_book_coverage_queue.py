import csv
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import book_coverage_queue as queue


class BookQueueTests(unittest.TestCase):
    def test_catalog_items_are_preserved_and_not_claimed_complete(self):
        p = queue.CatalogParser()
        p.feed((ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8'))
        self.assertEqual([e['id'] for e in p.entries], list(range(1, 145)))
        self.assertIn('E-Logistics', p.entries[141]['title'])
        with (ROOT / 'audit/КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv').open(encoding='utf-8') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 144)
        self.assertTrue(all(row['проверка_полного_содержания'] == 'не подтверждена' for row in rows))
        self.assertTrue(all(row['идентификация_по_каталогу'] for row in rows))


if __name__ == '__main__':
    unittest.main()
