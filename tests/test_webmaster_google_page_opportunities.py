import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import webmaster_google_page_opportunities as m


class Tests(unittest.TestCase):
    def test_known_pages_only_and_coarse_classification(self):
        data = {'rows': [{'keys': [m.URLS[0]], 'clicks': 0, 'impressions': 30, 'ctr': 0},
                         {'keys': ['https://other/private'], 'clicks': 1, 'impressions': 2, 'ctr': .5}]}
        rows = m.collect(('a', 'b', 'c'), refresh=lambda *a: 'token',
                         identity=lambda *a, **k: {'status': 'connected', 'property_type': 'domain'},
                         fetch=lambda *a: data)
        self.assertEqual(rows, {m.URLS[0]: 'review_snippet'})

    def test_invalid_metrics_rejected(self):
        data = {'rows': [{'keys': [m.URLS[0]], 'clicks': 2, 'impressions': 1, 'ctr': 0}]}
        with self.assertRaises(ValueError):
            m.collect(('a', 'b', 'c'), refresh=lambda *a: 'token',
                      identity=lambda *a, **k: {'status': 'connected', 'property_type': 'domain'},
                      fetch=lambda *a: data)

    def test_environment_guard(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(m, 'collect') as collect:
            self.assertEqual(m.main(), 1)
            collect.assert_not_called()

if __name__ == '__main__': unittest.main()
