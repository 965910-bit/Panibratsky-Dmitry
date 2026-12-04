import datetime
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

    def test_rejects_a_future_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'page.html').write_text(
                '<p class="page-verified">Проверено 5 июня 2027.</p>', encoding='utf-8')
            problems = cpd.check(root, today=datetime.date(2026, 12, 2))
            self.assertEqual(problems[0][0], 'page.html')
            self.assertIn('future', problems[0][1])

    def test_flags_date_modified_that_disagrees_with_the_visible_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'page.html').write_text(
                '<p class="page-verified">Проверено 2 декабря 2026.</p>'
                '<script type="application/ld+json">'
                '{"@type":"Article","dateModified":"2026-04-09"}</script>', encoding='utf-8')
            problems = cpd.check(root, today=datetime.date(2026, 12, 3))
            self.assertEqual(len(problems), 1)
            self.assertIn('does not match', problems[0][1])

    def test_accepts_matching_date_modified(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'page.html').write_text(
                '<p class="page-verified">Проверено 2 декабря 2026.</p>'
                '<script type="application/ld+json">'
                '{"@type":"Article","dateModified":"2026-12-02"}</script>', encoding='utf-8')
            self.assertEqual(cpd.check(root, today=datetime.date(2026, 12, 3)), [])

    def test_uppercase_month_is_still_a_date(self):
        # scm-problems and scm-architect write "16 НОЯБРЯ 2026" in caps; before
        # this the whole rule skipped them without saying so.
        self.assertEqual(cpd.parse_dates('ИССЛЕДОВАНИЕ / 16 НОЯБРЯ 2026'), [(2026, 11, 16)])
        self.assertEqual(cpd.parse_dates('16 Ноября 2026'), [(2026, 11, 16)])

    def test_uppercase_mismatch_is_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'page.html').write_text(
                '<p class="page-verified">Проверено 2 ДЕКАБРЯ 2026.</p>'
                '<script type="application/ld+json">'
                '{"@type":"Article","dateModified":"2026-12-01"}</script>', encoding='utf-8')
            self.assertEqual(cpd.check(root, today=datetime.date(2026, 12, 3))[0][1][:12], 'dateModified')

    def test_flags_block_without_readable_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'page.html').write_text(
                '<p class="page-verified">Проверено недавно.</p>', encoding='utf-8')
            self.assertEqual(cpd.check(root)[0][0], 'page.html')

    def test_malformed_json_ld_is_ignored_not_fatal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'page.html').write_text(
                '<p class="page-verified">Проверено 2 декабря 2026.</p>'
                '<script type="application/ld+json">{not json}</script>', encoding='utf-8')
            self.assertEqual(cpd.check(root, today=datetime.date(2026, 12, 3)), [])


if __name__ == '__main__':
    unittest.main()
