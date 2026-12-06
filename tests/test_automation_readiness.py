"""No real Telegram or account requests: only synthetic readiness categories."""
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import automation_readiness as readiness

TOKEN = '12345:EXAMPLE_token'
CHAT = '123456789'


def env():
    return {'GITHUB_REPOSITORY_ID': '1102759388', 'GITHUB_REF': 'refs/heads/main',
            'GITHUB_EVENT_NAME': 'schedule', 'TELEGRAM_REPORT_BOT_TOKEN': TOKEN,
            'TELEGRAM_REPORT_CHAT_ID': CHAT, 'PRIVATE_REPORT_APPROVED_CHAT_ID': CHAT,
            'DEMAND_REPORT_APPROVED_CHAT_ID': CHAT, 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true',
            'SCM_DEMAND_REPORTS_OWNER_CONFIRMED': 'true'}


class ReadinessTests(unittest.TestCase):
    def test_private_chat_and_separate_approvals_are_checked(self):
        verify = mock.Mock()
        state = readiness.evaluate(env(), verify=verify)
        self.assertEqual(state, {'chat': 'private_type_confirmed', 'private_gate': 'configured',
                                 'demand_gate': 'configured'})
        verify.assert_called_once_with(TOKEN, CHAT)
        for key, bad in [('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED', ''),
                         ('PRIVATE_REPORT_APPROVED_CHAT_ID', '123456788'),
                         ('PRIVATE_REPORT_APPROVED_CHAT_ID', 'несовпадение')]:
            with self.subTest(key=key, bad=bad):
                state = readiness.evaluate({**env(), key: bad}, verify=mock.Mock())
                self.assertEqual(state['private_gate'], 'blocked')
                self.assertEqual(state['demand_gate'], 'configured')
        state = readiness.evaluate({**env(), 'SCM_DEMAND_REPORTS_OWNER_CONFIRMED': ''}, verify=mock.Mock())
        self.assertEqual(state['demand_gate'], 'blocked')
        self.assertEqual(state['private_gate'], 'configured')

    def test_missing_or_malformed_credentials_do_not_cause_network_requests(self):
        for key, value in [('TELEGRAM_REPORT_BOT_TOKEN', ''), ('TELEGRAM_REPORT_CHAT_ID', '-123'),
                           ('TELEGRAM_REPORT_CHAT_ID', '@channel')]:
            verify = mock.Mock()
            state = readiness.evaluate({**env(), key: value}, verify=verify)
            self.assertEqual(state['chat'], 'not_configured')
            self.assertEqual(state['private_gate'], 'blocked')
            self.assertEqual(state['demand_gate'], 'blocked')
            verify.assert_not_called()

    def test_provider_error_is_unconfirmed_not_a_proof_of_delivery(self):
        verify = mock.Mock(side_effect=RuntimeError('provider-secret-or-response'))
        state = readiness.evaluate(env(), verify=verify)
        self.assertEqual(state, {'chat': 'unconfirmed', 'private_gate': 'blocked', 'demand_gate': 'blocked'})
        self.assertNotIn('provider-secret-or-response', str(state))

    def test_run_prints_categories_only_and_never_sends_a_message(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {**env(), 'SCM_DEMAND_REPORTS_OWNER_CONFIRMED': ''}, clear=True), \
                mock.patch.object(readiness.telegram_report, 'verify_private') as verify, \
                mock.patch.object(readiness.telegram_report, 'send') as send, \
                contextlib.redirect_stdout(out):
            self.assertEqual(readiness.main(), 0)
        self.assertIn('demand_gate=blocked', out.getvalue())
        self.assertIn('delivery_and_key_not_tested', out.getvalue())
        self.assertNotIn(TOKEN, out.getvalue())
        self.assertNotIn(CHAT, out.getvalue())
        verify.assert_called_once_with(TOKEN, CHAT)
        send.assert_not_called()

    def test_only_main_scheduled_or_dispatched_run_may_check(self):
        for key, value in [('GITHUB_REF', 'refs/heads/feature'), ('GITHUB_EVENT_NAME', 'pull_request'),
                           ('GITHUB_REPOSITORY_ID', 'other')]:
            with self.subTest(key=key), mock.patch.dict(os.environ, {**env(), key: value}, clear=True), \
                    mock.patch.object(readiness, 'evaluate') as evaluate, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(readiness.main(), 1)
                evaluate.assert_not_called()

    def test_scheduled_check_is_readonly_and_manual_test_is_explicit(self):
        text = (ROOT / '.github/workflows/automation-readiness.yml').read_text(encoding='utf-8')
        self.assertIn('schedule:', text)
        self.assertIn("github.ref == 'refs/heads/main'", text)
        self.assertIn('contents: read', text)
        self.assertIn('persist-credentials: false', text)
        self.assertIn('scripts/automation_readiness.py', text)
        self.assertIn("github.event_name == 'workflow_dispatch'", text)
        self.assertIn('inputs.send_delivery_test == true', text)
        self.assertNotIn('actions/upload-artifact', text)
        self.assertNotIn('issues: write', text)
        self.assertNotIn('pull-requests: write', text)


if __name__ == '__main__':
    unittest.main()
