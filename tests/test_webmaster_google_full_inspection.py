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

    def test_only_explicit_manual_confirmation_may_collect_and_send(self):
        base = {'GITHUB_REF': 'refs/heads/main', 'GITHUB_RUN_ATTEMPT': '1',
                'GITHUB_REPOSITORY_ID': '1102759388', 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true',
                'SCM_FULL_GSC_REPORT_CONFIRMATION': 'SEND_FULL_REPORT'}
        with patch.dict(os.environ, {**base, 'GITHUB_EVENT_NAME': 'workflow_dispatch'}, clear=True), \
             patch.object(m.telegram_report, 'preflight_sensitive', return_value=('bot', 'chat')), \
             patch.object(m.telegram_report, 'send_sensitive_text', return_value=1) as send, \
             patch.object(m, 'run', return_value=[]) as run:
            self.assertEqual(m.main(), 1)  # An incomplete result must fail, even if delivered.
            run.assert_called_once()
            self.assertIn('Непроверенные адреса неизвестны', send.call_args.args[0])
        for overrides in ({'GITHUB_EVENT_NAME': 'schedule'},
                          {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'SCM_FULL_GSC_REPORT_CONFIRMATION': ''},
                          {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'SCM_FULL_GSC_REPORT_CONFIRMATION': 'send_full_report'},
                          {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/other'}):
            with self.subTest(overrides=overrides), patch.dict(os.environ, {**base, **overrides}, clear=True), \
                 patch.object(m, 'run') as run, \
                 patch.object(m.telegram_report, 'preflight_sensitive') as preflight, \
                 patch.object(m.telegram_report, 'send_sensitive_text') as send:
                self.assertEqual(m.main(), 1)
                preflight.assert_not_called()
                run.assert_not_called()
                send.assert_not_called()

    def test_rejects_other_url_and_environment(self):
        with self.assertRaises(ValueError):
            m.request('token', 'https://other/', m.SITE)
        with patch.dict(os.environ, {}, clear=True), patch.object(m, 'run') as run:
            self.assertEqual(m.main(), 1)
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
