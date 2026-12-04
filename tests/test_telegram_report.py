"""Reports go to Telegram as plain text.

Every parse mode turns some of the query text into markup or a command, and
query text is written by strangers. Plain text cannot be injected into.
"""
import json
import os
import sys, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import telegram_report as t


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        return False
    def read(self, size):
        return json.dumps(self.payload).encode()


class SendTests(unittest.TestCase):
    def opener(self, ok=True):
        calls = []
        def call(request, timeout=None):
            calls.append({
                'url': request.full_url,
                'body': json.loads(request.data.decode('utf-8')),
            })
            return FakeResponse({'ok': ok})
        return call, calls

    def test_message_is_plain_text_without_parse_mode(self):
        opener, calls = self.opener()
        t.send('склад <b>и</b> & прочее', token='T', chat='C', opener=opener)
        sent = calls[0]['body']
        self.assertNotIn('parse_mode', sent)
        self.assertEqual(sent['text'], 'склад <b>и</b> & прочее')

    def test_token_is_never_in_the_body(self):
        opener, calls = self.opener()
        t.send('x', token='SECRET_TOKEN', chat='C', opener=opener)
        self.assertNotIn('SECRET_TOKEN', json.dumps(calls[0]['body']))

    def test_empty_message_is_refused(self):
        with self.assertRaises(t.TelegramError):
            t.send('   ', token='T', chat='C', opener=self.opener()[0])

    def test_missing_credentials_are_refused(self):
        with self.assertRaises(t.TelegramError):
            t.send('x', token='', chat='', opener=self.opener()[0])

    def test_rejected_message_raises(self):
        opener, _ = self.opener(ok=False)
        with self.assertRaises(t.TelegramError):
            t.send('x', token='T', chat='C', opener=opener)

    def test_prefers_report_env_vars_over_legacy(self):
        opener, calls = self.opener()
        env = {
            'TELEGRAM_REPORT_BOT_TOKEN': 'REPORT_TOKEN',
            'TELEGRAM_BOT_TOKEN': 'LEGACY_TOKEN',
            'TELEGRAM_REPORT_CHAT_ID': 'REPORT_CHAT',
            'TELEGRAM_CHAT_ID': 'LEGACY_CHAT',
        }
        with mock.patch.dict(os.environ, env, clear=True):
            t.send('hi', opener=opener)
        self.assertIn('REPORT_TOKEN', calls[0]['url'])
        self.assertEqual(calls[0]['body']['chat_id'], 'REPORT_CHAT')

    def test_falls_back_to_legacy_env_vars(self):
        opener, calls = self.opener()
        env = {
            'TELEGRAM_BOT_TOKEN': 'LEGACY_TOKEN',
            'TELEGRAM_CHAT_ID': 'LEGACY_CHAT',
        }
        with mock.patch.dict(os.environ, env, clear=True):
            t.send('hi', opener=opener)
        self.assertIn('LEGACY_TOKEN', calls[0]['url'])
        self.assertEqual(calls[0]['body']['chat_id'], 'LEGACY_CHAT')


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
