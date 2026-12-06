import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import webmaster_yandex_pipeline_alert as a


class Tests(unittest.TestCase):
    def test_only_all_success_is_success(self):
        self.assertEqual(a.classify(['success'] * 4), 'success')
        for bad in ('failure', 'skipped', 'cancelled', ''):
            for idx in range(4):
                stages = ['success'] * 4
                stages[idx] = bad
                self.assertEqual(a.classify(stages), 'failure')

    def test_invalid_is_not_success(self):
        for stages in ([], ['success'] * 3, ['success'] * 4 + ['failure'], ['success'] * 3 + ['unexpected']):
            with self.assertRaises(ValueError):
                a.classify(stages)

    def test_failure_sends_only_private_notice(self):
        env = {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
               'GITHUB_REPOSITORY_ID': '1102759388', 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true',
               'ACCESS_OUTCOME': 'success', 'SITEMAP_OUTCOME': 'failure',
               'DIAGNOSTICS_OUTCOME': 'skipped', 'ISSUES_OUTCOME': 'skipped'}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(a.telegram_report, 'send_sensitive_text', return_value=1) as send:
            self.assertEqual(a.main(), 0)
            send.assert_called_once_with(a.MESSAGE)
        with mock.patch.dict(os.environ, {**env, 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': ''}, clear=True), \
                mock.patch.object(a.telegram_report, 'send_sensitive_text') as send:
            self.assertEqual(a.main(), 1)
            send.assert_not_called()

    def test_failure_redacts_secrets(self):
        env = {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
               'GITHUB_REPOSITORY_ID': '1102759388', 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true'}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(a.telegram_report, 'send_sensitive_text', side_effect=ValueError('secret')), \
                mock.patch('builtins.print') as out:
            self.assertEqual(a.main(), 1)
            self.assertNotIn('secret', str(out.call_args_list))


if __name__ == '__main__':
    unittest.main()
