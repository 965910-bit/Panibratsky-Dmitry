"""Reports are sent only after verifying the dedicated private destination."""
import json
import os
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import telegram_report as t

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
        self.calls.append({'url': request.full_url,
                           'body': json.loads(request.data.decode('utf-8')),
                           'timeout': timeout})
        if request.full_url.endswith('/getChat'):
            return FakeResponse({'ok': self.verify_ok,
                                 'result': {'id': self.chat_id, 'type': self.kind}})
        if request.full_url.endswith('/sendMessage'):
            return FakeResponse({'ok': self.send_ok, 'result': {
                'message_id': 1, 'chat': {'id': self.chat_id, 'type': self.kind}}})
        raise AssertionError('unexpected API method')


class SendTests(unittest.TestCase):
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
        self.assertEqual('\n'.join(c['body']['text'] for c in transport.calls[1:]), report)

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
        lines = ['строка %d' % i for i in range(500)]
        joined = '\n'.join(t.chunks('\n'.join(lines)))
        for line in lines:
            self.assertIn(line, joined)

    def test_single_line_over_limit_is_cut_not_dropped(self):
        parts = t.chunks('x' * (t.LIMIT * 2 + 5))
        self.assertTrue(parts)
        self.assertEqual(parts[0], 'x' * t.LIMIT)


if __name__ == '__main__':
    unittest.main()
