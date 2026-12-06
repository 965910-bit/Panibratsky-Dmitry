import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import webmaster_yandex_issue_health as h


class Tests(unittest.TestCase):
    def check(self, sm, site):
        return h.classify_health(sm, site, today=date(2026, 12, 1))

    def test_confirmed_problems(self):
        result = self.check({'state': 'found', 'errors': 1, 'access_date': '2026-10-08'},
                            {'ERRORS_IN_SITEMAPS': 'PRESENT', 'DOCUMENTS_MISSING_DESCRIPTION': 'PRESENT'})
        self.assertEqual(result, ('attention', 'attention'))

    def test_no_reported_error_is_not_a_guarantee(self):
        result = self.check({'state': 'found', 'errors': 0, 'access_date': '2026-11-01'},
                            {'ERRORS_IN_SITEMAPS': 'ABSENT', 'DOCUMENTS_MISSING_DESCRIPTION': 'ABSENT'})
        self.assertEqual(result, ('no_reported_error', 'no_reported_error'))

    def test_unknown_never_becomes_healthy(self):
        for sm, site in [({'state': 'not_found_in_first_page'},
                          {'ERRORS_IN_SITEMAPS': 'ABSENT', 'DOCUMENTS_MISSING_DESCRIPTION': 'UNKNOWN_STATE'}),
                         ({'state': 'found', 'errors': 0, 'access_date': 'unknown'},
                          {'ERRORS_IN_SITEMAPS': 'ABSENT', 'DOCUMENTS_MISSING_DESCRIPTION': 'NOT_REPORTED'}),
                         ({'state': 'found', 'errors': 0, 'access_date': '2027-01-01'},
                          {'ERRORS_IN_SITEMAPS': 'ABSENT', 'DOCUMENTS_MISSING_DESCRIPTION': 'UNDEFINED'})]:
            self.assertEqual(self.check(sm, site), ('unknown', 'unknown'))

    def test_invalid_data_raises(self):
        with self.assertRaises(ValueError):
            self.check({'state': 'found', 'errors': -1},
                       {'ERRORS_IN_SITEMAPS': 'ABSENT', 'DOCUMENTS_MISSING_DESCRIPTION': 'ABSENT'})

    def test_direct_entrypoint_cannot_mutate_github(self):
        with mock.patch('urllib.request.build_opener', side_effect=AssertionError('network')), \
                mock.patch('builtins.print'):
            self.assertEqual(h.main(), 1)


if __name__ == '__main__':
    unittest.main()
