import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import audit_page_queue as queue
import knowledge_inventory as inventory


class PageQueueTests(unittest.TestCase):
    def test_every_tracked_html_has_exactly_one_nonfinal_status(self):
        rows = list(queue.rows())
        self.assertEqual({r[0] for r in rows}, set(inventory.files()))
        self.assertEqual(len(rows), len(inventory.files()))
        self.assertTrue(all('не подтверждена' in r[4] or 'частично' in r[4] for r in rows))
        for row in rows:
            if row[5]:
                self.assertTrue((inventory.ROOT / row[5]).is_file(), row[5])
        self.assertEqual(queue.classify('google4d160d44d70a9cf5.html')[1], 'P3')


if __name__ == '__main__':
    unittest.main()
