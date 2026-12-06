import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import site_uptime_monitor as m

TOKEN = '12345:EXAMPLE_token'
CHAT = '123456789'


class FakeTelegram:
    def __init__(self):
        self.sent = []
        self.verifications = 0
        self.fail = False

    def verify(self, token, chat):
        if self.fail:
            raise m.telegram_report.TelegramError('private chat not verified')
        self.verifications += 1

    def send(self, text, *, token, chat):
        if self.fail:
            raise m.telegram_report.TelegramError('delivery unconfirmed')
        self.sent.append(text)
        return 1


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name) / m.STATE_NAME
        self.telegram = FakeTelegram()

    def sync(self, up, token=TOKEN, chat=CHAT):
        return m.sync_alert(up, self.state, token, chat,
                            verify=self.telegram.verify, send=self.telegram.send)

    def test_retry_and_recovery_probe(self):
        calls = iter([False, False, True])
        waits = []
        self.assertTrue(m.availability(check=lambda: next(calls), wait=waits.append))
        self.assertEqual(waits, [8, 8])
        self.assertFalse(m.availability(check=lambda: False, wait=lambda _: None))

    def test_outage_and_recovery_only_send_on_transitions(self):
        self.assertEqual(self.sync(True), ('ready', 'missing', True))
        self.assertEqual(self.sync(True), ('ready', 'restored', False))
        self.assertEqual(self.sync(False), ('sent', 'restored', True))
        self.assertEqual(self.sync(False), ('already_alerted', 'restored', False))
        self.assertEqual(self.sync(True), ('recovered', 'restored', True))
        self.assertEqual(self.sync(True), ('ready', 'restored', False))
        self.assertEqual(self.telegram.sent, [m.OUTAGE, m.RECOVERED])
        self.assertEqual(self.telegram.verifications, 4)

    def test_cache_contains_neither_credentials_nor_chat_id(self):
        self.sync(False)
        saved = self.state.read_text(encoding='utf-8')
        self.assertNotIn(TOKEN, saved)
        self.assertNotIn(CHAT, saved)
        data = json.loads(saved)
        self.assertEqual(set(data), {'version', 'recipient', 'alerted'})
        self.assertIs(data['alerted'], True)
        self.assertEqual(len(data['recipient']), 64)

    def test_recipient_change_never_sends_recovery_to_new_recipient(self):
        self.sync(False)
        self.telegram.sent.clear()
        self.assertEqual(self.sync(True, chat='111222333'), ('ready', 'recipient_changed', True))
        self.assertEqual(self.telegram.sent, [])
        self.assertEqual(self.sync(False, chat='123456789')[0:2], ('sent', 'recipient_changed'))
        self.assertEqual(self.telegram.sent, [m.OUTAGE])

    def test_invalid_or_missing_cache_does_not_prevent_outage_alert(self):
        self.state.write_text('{untrusted', encoding='utf-8')
        self.assertEqual(self.sync(False), ('sent', 'invalid', True))
        self.assertEqual(self.telegram.sent, [m.OUTAGE])
        self.assertTrue(json.loads(self.state.read_text())['alerted'])

    def test_send_failure_never_marks_a_message_delivered(self):
        self.sync(True)
        initial = self.state.read_bytes()
        self.telegram.fail = True
        with self.assertRaises(m.telegram_report.TelegramError):
            self.sync(False)
        self.assertEqual(self.state.read_bytes(), initial)
        self.telegram.fail = False
        self.sync(False)
        alerted = self.state.read_bytes()
        self.telegram.fail = True
        with self.assertRaises(m.telegram_report.TelegramError):
            self.sync(True)
        self.assertEqual(self.state.read_bytes(), alerted)

    def test_wrong_input_and_recipient_fail_before_network(self):
        for up, token, chat in [(None, TOKEN, CHAT), (True, TOKEN, '-10042'),
                                (False, '', CHAT)]:
            with self.subTest(up=up, token=token, chat=chat):
                with self.assertRaises((m.MonitorError, m.telegram_report.TelegramError)):
                    self.sync(up, token=token, chat=chat)
        self.assertEqual(self.telegram.sent, [])
        self.assertEqual(self.telegram.verifications, 0)

    def test_main_checks_destination_without_sending_when_healthy(self):
        env = {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/main',
               'GITHUB_REPOSITORY_ID': str(m.REPOSITORY_ID), 'RUNNER_TEMP': self.temp.name,
               'TELEGRAM_REPORT_BOT_TOKEN': TOKEN, 'TELEGRAM_REPORT_CHAT_ID': CHAT,
               'GITHUB_OUTPUT': str(Path(self.temp.name) / 'output')}
        out = io.StringIO()
        with patch.dict(os.environ, env, clear=True), patch.object(m, 'availability', return_value=True), \
                patch.object(m.telegram_report, 'verify_private', self.telegram.verify), \
                patch.object(m.telegram_report, 'send', self.telegram.send), redirect_stdout(out):
            self.assertEqual(m.main(), 0)
        self.assertEqual(self.telegram.sent, [])
        self.assertEqual(self.telegram.verifications, 1)
        self.assertIn('reachable=true; private_notification=ready', out.getvalue())
        self.assertNotIn(TOKEN, out.getvalue())
        self.assertNotIn(CHAT, out.getvalue())
        self.assertEqual((Path(self.temp.name) / 'output').read_text(), 'state_changed=true\n')

    def test_main_blocks_untrusted_context_before_network(self):
        good = {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
                'GITHUB_REPOSITORY_ID': str(m.REPOSITORY_ID), 'RUNNER_TEMP': self.temp.name,
                'TELEGRAM_REPORT_BOT_TOKEN': TOKEN, 'TELEGRAM_REPORT_CHAT_ID': CHAT}
        for key, value in [('GITHUB_EVENT_NAME', 'pull_request'),
                           ('GITHUB_REF', 'refs/heads/other'),
                           ('GITHUB_REPOSITORY_ID', '1')]:
            with self.subTest(key=key), patch.dict(os.environ, {**good, key: value}, clear=True), \
                    patch.object(m, 'availability') as probe, redirect_stderr(io.StringIO()):
                self.assertEqual(m.main(), 1)
                probe.assert_not_called()

    def test_main_outage_saves_notified_state_despite_nonzero_exit(self):
        output = Path(self.temp.name) / 'output'
        env = {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
               'GITHUB_REPOSITORY_ID': str(m.REPOSITORY_ID), 'RUNNER_TEMP': self.temp.name,
               'TELEGRAM_REPORT_BOT_TOKEN': TOKEN, 'TELEGRAM_REPORT_CHAT_ID': CHAT,
               'GITHUB_OUTPUT': str(output)}
        with patch.dict(os.environ, env, clear=True), patch.object(m, 'availability', return_value=False), \
                patch.object(m.telegram_report, 'send', self.telegram.send), redirect_stdout(io.StringIO()):
            self.assertEqual(m.main(), 1)
        self.assertEqual(self.telegram.sent, [m.OUTAGE])
        self.assertTrue(json.loads(self.state.read_text())['alerted'])
        self.assertEqual(output.read_text(), 'state_changed=true\n')

    def test_notification_failure_does_not_claim_probe_unknown(self):
        env = {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
               'GITHUB_REPOSITORY_ID': str(m.REPOSITORY_ID), 'RUNNER_TEMP': self.temp.name,
               'TELEGRAM_REPORT_BOT_TOKEN': TOKEN, 'TELEGRAM_REPORT_CHAT_ID': CHAT}
        self.telegram.fail = True
        error = io.StringIO()
        with patch.dict(os.environ, env, clear=True), patch.object(m, 'availability', return_value=True), \
                patch.object(m.telegram_report, 'verify_private', self.telegram.verify), \
                redirect_stderr(error):
            self.assertEqual(m.main(), 1)
        self.assertIn('private_notification_failed; reachable=true', error.getvalue())
        self.assertNotIn('availability_unknown', error.getvalue())
        self.assertNotIn(TOKEN, error.getvalue())
        self.assertNotIn(CHAT, error.getvalue())

    def test_workflow_has_no_public_issue_write_and_cache_has_no_secret(self):
        workflow = (ROOT / '.github/workflows/site-uptime-monitor.yml').read_text()
        self.assertNotIn('issues: write', workflow)
        self.assertNotIn('github.token', workflow)
        self.assertIn('TELEGRAM_REPORT_BOT_TOKEN', workflow)
        self.assertIn('TELEGRAM_REPORT_CHAT_ID', workflow)
        self.assertIn('actions/cache/restore@', workflow)
        self.assertIn('actions/cache/save@', workflow)
        self.assertIn('steps.monitor.outputs.state_changed', workflow)


if __name__ == '__main__':
    unittest.main()
