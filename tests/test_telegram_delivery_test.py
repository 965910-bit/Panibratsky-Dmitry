"""Owner-approved, neutral Telegram test; all network activity is mocked."""
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import telegram_delivery_test as delivery

TOKEN = '12345:EXAMPLE_report_token'
CHAT = '123456789'


def env():
    return {'GITHUB_REPOSITORY_ID': delivery.REPOSITORY_ID, 'GITHUB_REF': 'refs/heads/main',
            'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_RUN_ATTEMPT': '1', 'GITHUB_RUN_ID': '9876543',
            'DELIVERY_TEST_AUTHORIZED': 'true', 'TELEGRAM_REPORT_BOT_TOKEN': TOKEN,
            'TELEGRAM_REPORT_CHAT_ID': CHAT}


class TelegramDeliveryTestTests(unittest.TestCase):
    def test_one_private_preflight_and_one_fixed_neutral_message(self):
        out, err = io.StringIO(), io.StringIO()
        responses = [{'type': 'private', 'id': int(CHAT)},
                     {'message_id': 1, 'chat': {'type': 'private', 'id': int(CHAT)}}]
        with mock.patch.dict(os.environ, env(), clear=True), \
                mock.patch.object(delivery.telegram_report, '_request', side_effect=responses) as request, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(delivery.main(), 0)
        self.assertEqual([call.args[0] for call in request.call_args_list], ['getChat', 'sendMessage'])
        self.assertEqual(request.call_args_list[1].args[2]['text'], delivery.MESSAGE)
        self.assertEqual(len(delivery.telegram_report.chunks(delivery.MESSAGE)), 1)
        self.assertIn('telegram_accepted_one_test_message', out.getvalue())
        self.assertIn('owner_receipt_not_verified', out.getvalue())
        self.assertIn('recipient_binding=' + delivery.recipient_binding(TOKEN, CHAT, env()['GITHUB_RUN_ID']),
                      out.getvalue())
        for value in (TOKEN, CHAT):
            self.assertNotIn(value, out.getvalue() + err.getvalue())

    def test_non_private_recipient_is_blocked_before_sending(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env(), clear=True), \
                mock.patch.object(delivery.telegram_report, '_request', return_value={'type': 'group', 'id': int(CHAT)}) as request, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(delivery.main(), 1)
        self.assertEqual(request.call_count, 1)
        self.assertEqual(request.call_args.args[0], 'getChat')
        self.assertIn('delivery_unconfirmed', err.getvalue())

    def test_uncertain_delivery_is_not_retried_or_logged(self):
        out, err = io.StringIO(), io.StringIO()
        responses = [{'type': 'private', 'id': int(CHAT)},
                     delivery.telegram_report.TelegramError('private-provider-detail-' + TOKEN + CHAT)]
        with mock.patch.dict(os.environ, env(), clear=True), \
                mock.patch.object(delivery.telegram_report, '_request', side_effect=responses) as request, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(delivery.main(), 1)
        self.assertEqual([call.args[0] for call in request.call_args_list], ['getChat', 'sendMessage'])
        self.assertIn('reconcile_before_any_new_test', err.getvalue())
        for value in (TOKEN, CHAT, 'private-provider-detail'):
            self.assertNotIn(value, out.getvalue() + err.getvalue())

    def test_unconfirmed_or_unexpected_send_result_is_failure(self):
        for count in (0, 2, True, None):
            with self.subTest(count=count), mock.patch.dict(os.environ, env(), clear=True), \
                    mock.patch.object(delivery.telegram_report, 'send', return_value=count) as send, \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(delivery.main(), 1)
                send.assert_called_once_with(delivery.MESSAGE, token=TOKEN, chat=CHAT)

    def test_binding_is_run_specific_and_contains_no_identifier_or_token(self):
        binding = delivery.recipient_binding(TOKEN, CHAT, '9876543')
        self.assertEqual(len(binding), 64)
        self.assertNotIn(TOKEN, binding)
        self.assertNotIn(CHAT, binding)
        self.assertNotEqual(binding, delivery.recipient_binding(TOKEN, CHAT, '9876544'))
        self.assertNotEqual(binding, delivery.recipient_binding(TOKEN, '123456788', '9876543'))
        with self.assertRaises(ValueError):
            delivery.recipient_binding(TOKEN, CHAT, 'invalid')
        with mock.patch.dict(os.environ, {**env(), 'GITHUB_RUN_ID': 'invalid'}, clear=True), \
                mock.patch.object(delivery.telegram_report, 'send') as send, \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(delivery.main(), 1)
            send.assert_not_called()

    def test_only_explicit_manual_main_first_attempt_is_allowed(self):
        for key, value in [('GITHUB_REPOSITORY_ID', 'other'), ('GITHUB_REF', 'refs/heads/feature'),
                           ('GITHUB_EVENT_NAME', 'schedule'), ('GITHUB_RUN_ATTEMPT', '2'),
                           ('DELIVERY_TEST_AUTHORIZED', 'false')]:
            with self.subTest(key=key), mock.patch.dict(os.environ, {**env(), key: value}, clear=True), \
                    mock.patch.object(delivery.telegram_report, 'send') as send, \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(delivery.main(), 1)
                send.assert_not_called()

    def test_workflow_needs_manual_input_and_uses_existing_report_secrets(self):
        text = (ROOT / '.github/workflows/automation-readiness.yml').read_text(encoding='utf-8')
        self.assertIn('send_delivery_test:', text)
        self.assertIn("github.event_name == 'workflow_dispatch'", text)
        self.assertIn("github.ref == 'refs/heads/main'", text)
        self.assertIn('inputs.send_delivery_test == true', text)
        self.assertIn('scripts/telegram_delivery_test.py', text)
        self.assertIn('secrets.TELEGRAM_REPORT_BOT_TOKEN', text)
        self.assertIn('secrets.TELEGRAM_REPORT_CHAT_ID', text)
        self.assertNotIn('issues: write', text)
        self.assertNotIn('actions/upload-artifact', text)


if __name__ == '__main__':
    unittest.main()
