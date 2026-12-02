import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import check_page_dates as cpd


class PageDateTests(unittest.TestCase):
    def test_parses_russian_long_dates(self):
        self.assertEqual(cpd.parse_dates('создан 9 апреля 2026, проверен 2 декабря 2026'),
                         [(2026, 4, 9), (2026, 12, 2)])

    def test_ignores_pages_without_the_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'page.html').write_text('<p>Без дат</p>', encoding='utf-8')
            self.assertEqual(cpd.check(root), [])

    def test_reports_stale_date_against_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'page.html').write_text(
                '<p class="page-verified">Проверено 9 апреля 2026.</p>', encoding='utf-8')
            original = cpd.last_change
            cpd.last_change = lambda root, page: (2026, 12, 2)
            try:
                problems = cpd.check(root)
            finally:
                cpd.last_change = original
            self.assertEqual(len(problems), 1)
            self.assertIn('2 декабря 2026', problems[0][1])

    def test_accepts_date_equal_or_newer_than_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'page.html').write_text(
                '<p class="page-verified">Проверено 2 декабря 2026.</p>', encoding='utf-8')
            original = cpd.last_change
            cpd.last_change = lambda root, page: (2026, 12, 2)
            try:
                self.assertEqual(cpd.check(root), [])
            finally:
                cpd.last_change = original

    def test_flags_block_without_readable_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'page.html').write_text(
                '<p class="page-verified">Проверено недавно.</p>', encoding='utf-8')
            original = cpd.last_change
            cpd.last_change = lambda root, page: (2026, 12, 2)
            try:
                problems = cpd.check(root)
            finally:
                cpd.last_change = original
            self.assertEqual(problems[0][0], 'page.html')


if __name__ == '__main__':
    unittest.main()
