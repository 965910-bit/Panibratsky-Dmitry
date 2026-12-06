import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import analytics_private_snapshot_alert as alert


class Tests(unittest.TestCase):
    def env(self):
        return {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
                'GITHUB_REPOSITORY_ID': '1102759388',
                'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true'}

    def test_failure_notice_goes_only_to_private_sender(self):
        with patch.dict(os.environ, self.env(), clear=True), \
                patch.object(alert.telegram_report, 'send_sensitive_text', return_value=1) as send:
            self.assertEqual(alert.main(), 0)
            send.assert_called_once_with(alert.MESSAGE)
            self.assertIn('может быть неизвестна', alert.MESSAGE)

    def test_untrusted_or_unapproved_context_never_sends(self):
        for field, value in [('GITHUB_REF', 'refs/heads/other'),
                             ('GITHUB_EVENT_NAME', 'push'),
                             ('GITHUB_REPOSITORY_ID', '1'),
                             ('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED', '')]:
            env = {**self.env(), field: value}
            with self.subTest(field=field), patch.dict(os.environ, env, clear=True), \
                    patch.object(alert.telegram_report, 'send_sensitive_text') as send:
                self.assertEqual(alert.main(), 1)
                send.assert_not_called()

    def test_unconfirmed_delivery_is_failure(self):
        with patch.dict(os.environ, self.env(), clear=True), \
                patch.object(alert.telegram_report, 'send_sensitive_text', side_effect=RuntimeError('private')):
            self.assertEqual(alert.main(), 1)
