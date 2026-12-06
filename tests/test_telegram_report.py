"""Reports are sent only after verifying the dedicated private destination."""
import base64
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import demand_exports
from demand_paths import data_path
import telegram_report as t
from recipient_fixture import synthetic_policy

TOKEN = '12345:EXAMPLE_token'
CHAT = '123456789'


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        return False
    def read(self, size):
        return json.dumps(self.payload).encode()[:size]


class FakeTelegram:
    def __init__(self, *, kind='private', chat_id=123456789, verify_ok=True, send_ok=True):
        self.calls = []
        self.kind = kind
        self.chat_id = chat_id
        self.verify_ok = verify_ok
        self.send_ok = send_ok

    def __call__(self, request, timeout=None):
        is_document = request.full_url.endswith('/sendDocument')
        body = request.data if is_document else json.loads(request.data.decode('utf-8'))
        self.calls.append({'url': request.full_url, 'body': body,
                           'content_type': request.get_header('Content-type'), 'timeout': timeout})
        if request.full_url.endswith('/getChat'):
            return FakeResponse({'ok': self.verify_ok,
                                 'result': {'id': self.chat_id, 'type': self.kind}})
        if request.full_url.endswith('/sendMessage') or is_document:
            return FakeResponse({'ok': self.send_ok, 'result': {
                'message_id': 1, 'chat': {'id': self.chat_id, 'type': self.kind}}})
        raise AssertionError('unexpected API method')


class SendTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(t.report_recipient, 'POLICY', synthetic_policy(TOKEN, CHAT))
        patch.start()
        self.addCleanup(patch.stop)

    def test_message_is_plain_text_and_preflight_precedes_send(self):
        transport = FakeTelegram()
        self.assertEqual(t.send('склад <b>и</b> & прочее', token=TOKEN, chat=CHAT, opener=transport), 1)
        self.assertEqual([c['url'].rsplit('/', 1)[-1] for c in transport.calls],
                         ['getChat', 'sendMessage'])
        sent = transport.calls[1]['body']
        self.assertNotIn('parse_mode', sent)
        self.assertEqual(sent['text'], 'склад <b>и</b> & прочее')
        self.assertNotIn(TOKEN, json.dumps(sent))
        self.assertTrue(sent['disable_web_page_preview'])

    def test_long_report_checks_once_then_sends_plain_chunks_to_same_private_chat(self):
        transport = FakeTelegram()
        report = '\n'.join('строка %d %s' % (i, 'x' * 60) for i in range(200))
        count = t.send(report, token=TOKEN, chat=CHAT, opener=transport)
        self.assertGreater(count, 1)
        self.assertEqual(len(transport.calls), count + 1)
        self.assertTrue(transport.calls[0]['url'].endswith('/getChat'))
        self.assertTrue(all(c['url'].endswith('/sendMessage') for c in transport.calls[1:]))
        self.assertTrue(all(c['body']['chat_id'] == CHAT for c in transport.calls))
        self.assertEqual(''.join(c['body']['text'] for c in transport.calls[1:]), report)

    def test_partial_delivery_stops_immediately_without_retry(self):
        transport = FakeTelegram()
        def fail_second(request, timeout=None):
            if request.full_url.endswith('/sendMessage') and sum(
                    call['url'].endswith('/sendMessage') for call in transport.calls) == 1:
                transport.send_ok = False
            return transport(request, timeout)
        with self.assertRaises(t.TelegramError):
            t.send('x' * (t.LIMIT * 3), token=TOKEN, chat=CHAT, opener=fail_second)
        self.assertEqual([c['url'].rsplit('/', 1)[-1] for c in transport.calls],
                         ['getChat', 'sendMessage', 'sendMessage'])

    def test_private_check_alone_never_sends_a_message(self):
        transport = FakeTelegram()
        t.verify_private(TOKEN, CHAT, opener=transport)
        self.assertEqual(len(transport.calls), 1)
        self.assertTrue(transport.calls[0]['url'].endswith('/getChat'))

    def test_non_private_or_unmatched_chat_is_refused_before_send(self):
        for kind, chat_id in [('channel', 123456789), ('group', 123456789),
                              ('supergroup', 123456789), ('private', 123456788)]:
            with self.subTest(kind=kind, chat_id=chat_id):
                transport = FakeTelegram(kind=kind, chat_id=chat_id)
                with self.assertRaises(t.TelegramError):
                    t.send('отчёт', token=TOKEN, chat=CHAT, opener=transport)
                self.assertEqual(len(transport.calls), 1)
                self.assertTrue(transport.calls[0]['url'].endswith('/getChat'))

    def test_invalid_destinations_are_refused_without_network(self):
        for chat in ('', '-10012345678', '@channel', '0', ' 123', '123\n', '1/../../'):
            with self.subTest(chat=chat):
                transport = FakeTelegram()
                with self.assertRaises(t.TelegramError):
                    t.send('x', token=TOKEN, chat=chat, opener=transport)
                self.assertEqual(transport.calls, [])

    def test_invalid_tokens_are_refused_without_network(self):
        for token in ('', 'secret', '1:foo/path', '1:foo?x=y', '1:foo\n'):
            with self.subTest(token=token):
                transport = FakeTelegram()
                with self.assertRaises(t.TelegramError):
                    t.send('x', token=token, chat=CHAT, opener=transport)
                self.assertEqual(transport.calls, [])

    def test_empty_message_is_refused_before_network(self):
        transport = FakeTelegram()
        with self.assertRaises(t.TelegramError):
            t.send('   ', token=TOKEN, chat=CHAT, opener=transport)
        self.assertEqual(transport.calls, [])

    def test_rejected_or_unconfirmed_delivery_raises(self):
        for transport in (FakeTelegram(verify_ok=False), FakeTelegram(send_ok=False)):
            with self.subTest(transport=transport):
                with self.assertRaises(t.TelegramError):
                    t.send('x', token=TOKEN, chat=CHAT, opener=transport)
        def bad_message(request, timeout=None):
            if request.full_url.endswith('/getChat'):
                return FakeResponse({'ok': True, 'result': {'id': int(CHAT), 'type': 'private'}})
            return FakeResponse({'ok': True, 'result': {'message_id': 1,
                                  'chat': {'id': int(CHAT), 'type': 'channel'}}})
        with self.assertRaises(t.TelegramError):
            t.send('x', token=TOKEN, chat=CHAT, opener=bad_message)

    def test_dedicated_vars_are_used_and_legacy_fallback_is_refused(self):
        transport = FakeTelegram()
        env = {'TELEGRAM_REPORT_BOT_TOKEN': TOKEN, 'TELEGRAM_REPORT_CHAT_ID': CHAT,
               'TELEGRAM_BOT_TOKEN': '999:other', 'TELEGRAM_CHAT_ID': '987654321'}
        with mock.patch.dict(os.environ, env, clear=True):
            t.send('hi', opener=transport)
        self.assertIn('/bot' + TOKEN + '/', transport.calls[0]['url'])
        self.assertEqual(transport.calls[1]['body']['chat_id'], CHAT)
        with mock.patch.dict(os.environ, {'TELEGRAM_BOT_TOKEN': TOKEN,
                                        'TELEGRAM_CHAT_ID': CHAT}, clear=True):
            with self.assertRaises(t.TelegramError):
                t.send('hi', opener=FakeTelegram())

    def make_export(self, tmp, source='yandex', rows=None):
        metadata = {'requested': {'from': '2026-11-26', 'to': '2026-12-02'},
                    'actual': None, 'row_limit_reached': False}
        csv = Path(tmp) / 'queries.csv'
        return demand_exports.write(csv, source, rows or [('склад', 5)], metadata)

    @mock.patch.dict(os.environ, {'SCM_DEMAND_REPORTS_OWNER_CONFIRMED': 'true'}, clear=True)
    def test_document_is_verified_and_sent_as_private_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.make_export(tmp, rows=[('=1+1, склад\nчасть', 5)])
            transport = FakeTelegram()
            self.assertEqual(t.send_document(path, 'yandex-queries.json', token=TOKEN, chat=CHAT, opener=transport), 1)
            self.assertEqual([c['url'].rsplit('/', 1)[-1] for c in transport.calls],
                             ['getChat', 'sendDocument'])
            call = transport.calls[1]
            self.assertIn('multipart/form-data; boundary=', call['content_type'])
            self.assertIn(b'filename="yandex-queries.json"', call['body'])
            self.assertIn(b'Content-Type: application/json; charset=utf-8', call['body'])
            self.assertIn('=1+1, склад'.encode(), call['body'])
            self.assertIn(b'\\n', call['body'])
            self.assertNotIn(TOKEN.encode(), call['body'])
            self.assertIn(CHAT.encode(), call['body'])

    @mock.patch.dict(os.environ, {'SCM_DEMAND_REPORTS_OWNER_CONFIRMED': 'true'}, clear=True)
    def test_document_rejects_non_private_chats_and_unsafe_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.make_export(tmp)
            transport = FakeTelegram(kind='channel')
            with self.assertRaises(t.TelegramError):
                t.send_document(path, 'yandex-queries.json', token=TOKEN, chat=CHAT, opener=transport)
            self.assertEqual(len(transport.calls), 1)
            self.assertTrue(transport.calls[0]['url'].endswith('/getChat'))
            for filename in ('../queries.json', 'bad"name.json', 'x.csv', 'google-queries.json'):
                with self.subTest(filename=filename), self.assertRaises(t.TelegramError):
                    t.send_document(path, filename, token=TOKEN, chat=CHAT, opener=FakeTelegram())
            path.write_bytes(b'x' * (t.MAX_DOCUMENT + 1))
            transport = FakeTelegram()
            with self.assertRaises(t.TelegramError):
                t.send_document(path, 'yandex-queries.json', token=TOKEN, chat=CHAT, opener=transport)
            self.assertEqual(transport.calls, [])
            if hasattr(os, 'O_NOFOLLOW'):
                link = Path(tmp) / 'link.json'
                link.symlink_to(path)
                with self.assertRaises(t.TelegramError):
                    t.send_document(link, 'yandex-queries.json', token=TOKEN, chat=CHAT, opener=FakeTelegram())

    def test_direct_document_call_requires_owner_approval_before_read_or_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.make_export(tmp)
            cases = [({'SCM_DEMAND_REPORTS_OWNER_CONFIRMED': 'false'}, TOKEN, CHAT),
                     ({}, '12345:OTHER_token', CHAT), ({}, TOKEN, '123456788'),
                     ({'DEMAND_REPORT_APPROVED_CHAT_ID': CHAT}, TOKEN, '@channel')]
            for env, token, chat in cases:
                transport = FakeTelegram()
                with self.subTest(env=env, token=token, chat=chat), \
                        mock.patch.dict(os.environ, env, clear=True), \
                        mock.patch.object(demand_exports, 'read') as read:
                    with self.assertRaises(t.TelegramError):
                        t.send_document(path, 'yandex-queries.json', token=token, chat=chat, opener=transport)
                    read.assert_not_called()
                    self.assertEqual(transport.calls, [])

    def test_demand_requires_its_recorded_approval_and_tested_pair(self):
        env = {'TELEGRAM_REPORT_BOT_TOKEN': TOKEN, 'TELEGRAM_REPORT_CHAT_ID': CHAT}
        bad = [{'SCM_DEMAND_REPORTS_OWNER_CONFIRMED': 'false'},
               {'TELEGRAM_REPORT_CHAT_ID': '123456788'},
               {'TELEGRAM_REPORT_BOT_TOKEN': '12345:OTHER_token'}]
        with tempfile.TemporaryDirectory() as tmp:
            message = Path(tmp) / 'report.txt'
            message.write_text('private report', encoding='utf-8')
            for changes in bad:
                with self.subTest(changes=changes), \
                        mock.patch.dict(os.environ, {**env, **changes}, clear=True), \
                        mock.patch.object(t, 'send') as send:
                    self.assertEqual(t.main(['--require-demand-approval', str(message)]), 1)
                    send.assert_not_called()
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(t, 'send', return_value=1) as send, \
                    mock.patch.object(t, 'verify_private') as verify:
                self.assertEqual(t.main(['--check-demand-approval']), 0)
                verify.assert_called_once_with(TOKEN, CHAT, opener=None)
                send.assert_not_called()
                self.assertEqual(t.main(['--require-demand-approval', str(message)]), 0)
                send.assert_called_once_with('private report')

    def test_demand_preflight_checks_private_chat_before_collection(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            for kind in ('channel', 'group', 'supergroup'):
                transport = FakeTelegram(kind=kind)
                with self.subTest(kind=kind), self.assertRaises(t.TelegramError):
                    t.preflight_demand(TOKEN, CHAT, opener=transport)
                self.assertEqual([c['url'].rsplit('/', 1)[-1] for c in transport.calls], ['getChat'])
            transport = FakeTelegram()
            self.assertEqual(t.preflight_demand(TOKEN, CHAT, opener=transport), (TOKEN, CHAT))
            self.assertEqual([c['url'].rsplit('/', 1)[-1] for c in transport.calls], ['getChat'])

    def test_sensitive_preflight_and_send_require_approved_private_chat(self):
        cases = [({'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'false'}, TOKEN, CHAT),
                 ({}, '12345:OTHER_token', CHAT), ({}, TOKEN, '123456788')]
        for env, token, chat in cases:
            transport = FakeTelegram()
            with self.subTest(env=env, token=token, chat=chat), mock.patch.dict(os.environ, env, clear=True):
                with self.assertRaises(t.TelegramError):
                    t.preflight_sensitive(token, chat, opener=transport)
                with self.assertRaises(t.TelegramError):
                    t.send_sensitive_text('private', token, chat, opener=transport)
                self.assertEqual(transport.calls, [])
        with mock.patch.dict(os.environ, {}, clear=True):
            transport = FakeTelegram(kind='channel')
            with self.assertRaises(t.TelegramError):
                t.send_sensitive_text('private', TOKEN, CHAT, opener=transport)
            self.assertEqual(len(transport.calls), 1)
            transport = FakeTelegram()
            self.assertEqual(t.preflight_sensitive(TOKEN, CHAT, opener=transport), (TOKEN, CHAT))
            self.assertEqual(t.send_sensitive_text('private', TOKEN, CHAT, opener=transport), 1)
            self.assertEqual([c['url'].rsplit('/', 1)[-1] for c in transport.calls],
                             ['getChat', 'getChat', 'sendMessage'])

    def test_report_consent_alone_does_not_unblock_existing_provider_writes(self):
        cases = [{}, {'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true'},
                 {'PRIVATE_REPORT_APPROVED_CHAT_ID': CHAT},
                 {'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'false', 'PRIVATE_REPORT_APPROVED_CHAT_ID': CHAT},
                 {'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true', 'PRIVATE_REPORT_APPROVED_CHAT_ID': '123456788'}]
        for env in cases:
            transport = FakeTelegram()
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True):
                with self.assertRaises(t.TelegramError):
                    t.preflight_existing_provider_action(TOKEN, CHAT, opener=transport)
                self.assertEqual(transport.calls, [])
        env = {'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true', 'PRIVATE_REPORT_APPROVED_CHAT_ID': CHAT}
        with mock.patch.dict(os.environ, env, clear=True):
            transport = FakeTelegram()
            with self.assertRaises(t.TelegramError):
                t.preflight_existing_provider_action('12345:OTHER_token', CHAT, opener=transport)
            self.assertEqual(transport.calls, [])
            self.assertEqual(t.preflight_existing_provider_action(TOKEN, CHAT, opener=transport), (TOKEN, CHAT))
            self.assertEqual([c['url'].rsplit('/', 1)[-1] for c in transport.calls], ['getChat'])

    def test_sensitive_cli_checks_approval_before_read_and_send(self):
        env = {'TELEGRAM_REPORT_BOT_TOKEN': TOKEN, 'TELEGRAM_REPORT_CHAT_ID': CHAT}
        with tempfile.TemporaryDirectory() as tmp:
            message = Path(tmp) / 'private.txt'
            message.write_text('private text', encoding='utf-8')
            with mock.patch.dict(os.environ, {**env, 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'false'}, clear=True), \
                    mock.patch.object(t, 'send_sensitive_text') as send:
                self.assertEqual(t.main(['--require-sensitive-approval', str(message)]), 1)
                send.assert_not_called()
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(t, 'send_sensitive_text', return_value=1) as send:
                self.assertEqual(t.main(['--require-sensitive-approval', str(message)]), 0)
                send.assert_called_once_with('private text')
                self.assertEqual(t.main(['--require-sensitive-approval', '--document', 'x', 'y']), 2)

    def test_sensitive_bundle_enforces_kind_envelope_and_approval(self):
        def encode(value):
            return base64.b64encode(value).decode('ascii')
        envelope = {'version': 1, 'cipher': 'AES-256-GCM+RSA-OAEP-SHA256',
                    'key': encode(b'k' * 384), 'nonce': encode(b'n' * 12),
                    'ciphertext': encode(b'c' * 32)}
        bundle = {'snapshot': envelope, 'workbook': envelope}
        transport = FakeTelegram()
        with mock.patch.dict(os.environ, {'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'false'}, clear=True):
            with self.assertRaises(t.TelegramError):
                t.send_encrypted_bundle('promotion_snapshot', bundle, TOKEN, CHAT, opener=transport)
        self.assertEqual(transport.calls, [])
        with mock.patch.dict(os.environ, {}, clear=True):
            for kind, invalid in [('other', bundle), ('promotion_snapshot', {'snapshot': envelope}),
                                  ('promotion_snapshot', {'snapshot': {'plaintext': 'private'}, 'workbook': envelope}),
                                  ('ga4_config_backup', {'backup': dict(envelope, nonce='garbage')})]:
                with self.subTest(kind=kind, invalid=invalid), self.assertRaises(t.TelegramError):
                    t.send_encrypted_bundle(kind, invalid, TOKEN, CHAT, opener=transport)
                self.assertEqual(transport.calls, [])
            self.assertEqual(t.send_encrypted_bundle('promotion_snapshot', bundle, TOKEN, CHAT, opener=transport), 1)
        self.assertEqual([c['url'].rsplit('/', 1)[-1] for c in transport.calls], ['getChat', 'sendDocument'])
        self.assertIn(b'filename="promotion-snapshot-encrypted.json"', transport.calls[1]['body'])
        self.assertIn(b'"kind":"promotion_snapshot"', transport.calls[1]['body'])
        self.assertNotIn(TOKEN.encode(), transport.calls[1]['body'])

    def test_transport_errors_never_echo_credentials(self):
        def fail(request, timeout=None):
            raise urllib.error.URLError('secret request ' + request.full_url)
        with self.assertRaises(t.TelegramError) as caught:
            t.send('hi', token=TOKEN, chat=CHAT, opener=fail)
        self.assertNotIn(TOKEN, str(caught.exception))
        self.assertNotIn(CHAT, str(caught.exception))


class ChunkTests(unittest.TestCase):
    def test_short_message_is_one_chunk(self):
        self.assertEqual(t.chunks('привет'), ['привет'])

    def test_long_message_splits_on_lines(self):
        text = '\n'.join('строка %d %s' % (i, 'x' * 60) for i in range(200))
        parts = t.chunks(text)
        self.assertGreater(len(parts), 1)
        for part in parts:
            self.assertLessEqual(len(part), t.LIMIT)

    def test_no_content_is_lost(self):
        text = '\n\n' + '\n'.join('строка %d' % i for i in range(500)) + '\n\n'
        self.assertEqual(''.join(t.chunks(text)), text)

    def test_emoji_and_line_boundaries_respect_utf16_limit(self):
        original = ('🚚' * 2200) + '\n\n' + ('Данные 📦\n' * 600)
        parts = t.chunks(original)
        self.assertEqual(''.join(parts), original)
        self.assertTrue(all(len(part.encode('utf-16-le')) // 2 <= t.LIMIT for part in parts))
        with self.assertRaises(ValueError):
            t.chunks('🚚', limit=1)

    def test_single_line_over_limit_is_split_without_losing_content(self):
        original = 'x' * (t.LIMIT * 2 + 5)
        parts = t.chunks(original)
        self.assertEqual(''.join(parts), original)
        self.assertTrue(all(len(part) <= t.LIMIT for part in parts))


if __name__ == '__main__':
    unittest.main()
