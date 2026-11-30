import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import webmaster_google_full_inspection as m


class Tests(unittest.TestCase):
    def test_all_fixed_urls_and_classification(self):
        call = Mock(return_value={'inspectionResult': {'indexStatusResult': {
            'verdict': 'PASS', 'coverageState': 'Submitted and indexed', 'robotsTxtState': 'ALLOWED',
            'indexingState': 'INDEXING_ALLOWED', 'pageFetchState': 'SUCCESSFUL'}}})
        rows = m.run(('a', 'b', 'c'), identify=lambda *a: {'status': 'connected', 'property_type': 'domain'},
                     refresh=lambda *a: 'token', call=call)
        self.assertEqual(len(rows), len(m.URLS))
        self.assertEqual([c.args[1] for c in call.call_args_list], list(m.URLS))
        self.assertTrue(all(r['coverage'] == 'submitted_indexed' for r in rows))

    def test_failure_stops_without_claiming_remainder(self):
        call = Mock(side_effect=TimeoutError('secret'))
        self.assertEqual(m.run(('a', 'b', 'c'), identify=lambda *a: {'status': 'connected', 'property_type': 'domain'},
                               refresh=lambda *a: 'token', call=call), [])
        self.assertEqual(call.call_count, 1)

    def test_redacts_provider_strings(self):
        p = {'inspectionResult': {'indexStatusResult': {'coverageState': 'secret\n::error', 'verdict': 'evil',
              'googleCanonical': 'https://private/', 'robotsTxtState': 'private'}}}
        row = m.classify(m.URLS[0], p)
        self.assertEqual(row['coverage'], 'other_or_unknown')
        self.assertEqual(row['verdict'], 'UNKNOWN')
        self.assertEqual(row['google_canonical'], 'different')
        self.assertNotIn('private', str(row))

    def test_rejects_other_url_and_environment(self):
        with self.assertRaises(ValueError):
            m.request('token', 'https://other/', m.SITE)
        with patch.dict(os.environ, {}, clear=True), patch.object(m, 'run') as run:
            self.assertEqual(m.main(), 1)
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
