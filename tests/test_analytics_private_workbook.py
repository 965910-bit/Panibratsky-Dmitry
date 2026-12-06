"""The in-memory report must be complete and treat external dimensions as text."""
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import analytics_private_workbook as w

try:
    from openpyxl import load_workbook
except ImportError:
    load_workbook = None


def example_doc():
    return {
        'schema': 1,
        'created_at': '2026-01-01T00:00:00Z',
        'ga4': {
            'totals': {'active_users': 1, 'sessions': 2, 'page_views': 3},
            'totals_metadata': {'sampled': False, 'thresholded': False},
            'events_metadata': {'sampled': False, 'thresholded': False},
            'events': {w.GOALS[0]: 4},
        },
        'search_console': [
            {'start': '2025-12-01', 'end': '2025-12-28',
             'metrics': {'clicks': 5, 'impressions': 10, 'ctr': .5, 'position': 2}},
            {'start': '2025-11-03', 'end': '2025-11-30', 'metrics': None},
        ],
    }


@unittest.skipUnless(load_workbook, 'openpyxl not installed')
class Tests(unittest.TestCase):
    def test_workbook_sheet_order_and_missing_data(self):
        book = load_workbook(io.BytesIO(w.build(example_doc())))
        self.addCleanup(book.close)
        self.assertEqual(book.sheetnames, ['Описание', 'GA4', 'Источники', 'Цели', 'Поиск Google'])
        self.assertEqual(book['GA4']['B2'].value, 1)
        self.assertEqual(book['Источники']['A2'].value, 'Строк нет в ответе')
        self.assertEqual(book['Цели']['B2'].value, 4)
        self.assertIsNone(book['Цели']['B3'].value)
        self.assertIsNone(book['Поиск Google']['C2'].value)
        self.assertTrue(book['Поиск Google']['D2'].value.startswith('=IF'))
        self.assertEqual(book['Поиск Google']['D2'].data_type, 'f')

    def test_external_source_values_are_literal_even_if_formula_like(self):
        doc = example_doc()
        dimensions = [
            ('=1+1', '=HYPERLINK("https://example.invalid/","open")'),
            ('+channel', '-source'),
            ('@channel', "'quoted source"),
        ]
        doc['ga4']['sources'] = [
            {'channel': channel, 'source': source, 'sessions': len(dimensions) - i}
            for i, (channel, source) in enumerate(dimensions)
        ]
        book = load_workbook(io.BytesIO(w.build(doc)))
        self.addCleanup(book.close)
        sheet = book['Источники']
        for i, (channel, source) in enumerate(dimensions, start=2):
            for col, expected in (('A', channel), ('B', source)):
                with self.subTest(col=col, value=expected):
                    cell = sheet[f'{col}{i}']
                    self.assertEqual(cell.value, expected)
                    self.assertEqual(cell.data_type, 's')
        self.assertEqual(book['Поиск Google']['D2'].data_type, 'f')

    def test_sheet_verification_is_not_a_removable_assertion(self):
        verify = mock.Mock(sheetnames=['Описание', 'GA4', 'Цели', 'Поиск Google'])
        with mock.patch('openpyxl.load_workbook', return_value=verify):
            with self.assertRaisesRegex(ValueError, 'sheets'):
                w.build(example_doc())
        verify.close.assert_called_once_with()

    def test_reject_bad_goal(self):
        with self.assertRaises(ValueError):
            w.build({'schema': 1, 'ga4': {'events': {'=private': 1}}, 'search_console': [{}, {}]})


if __name__ == '__main__':
    unittest.main()
