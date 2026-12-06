"""Exercise the entire private-report pipeline with fake APIs, never the network."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import telegram_report as telegram
import webmaster_google_queries as google
import weekly_demand_report as weekly
import yandex_queries as yandex
from recipient_fixture import synthetic_policy

TOKEN = '12345:EXAMPLE_token'
CHAT = '123456789'
META = {'requested': {'from': '2026-11-26', 'to': '2026-12-02'},
        'actual': {'from': '2026-11-27', 'to': '2026-12-01'}, 'row_limit_reached': False}


class Response:
    def __init__(self, data):
        self.data = data
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self, limit):
        return json.dumps(self.data).encode('utf-8')[:limit]


class FakeTelegram:
    def __init__(self):
        self.calls = []
    def __call__(self, request, timeout=None):
        method = request.full_url.rsplit('/', 1)[-1]
        self.calls.append((method, request.data))
        if method == 'getChat':
            result = {'id': int(CHAT), 'type': 'private'}
        else:
            result = {'message_id': 1, 'chat': {'id': int(CHAT), 'type': 'private'}}
        return Response({'ok': True, 'result': result})


class PipelineTests(unittest.TestCase):
    def test_partial_report_and_json_delivery_use_only_approved_chat_and_no_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            y_path = Path(tmp, 'яндекс-запросы.csv')
            g_path = Path(tmp, 'google-запросы.csv')
            report_path = Path(tmp, 'demand-report.txt')
            env = {'RUNNER_TEMP': tmp, 'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
                   'SCM_WM_YANDEX_ACCESS_TOKEN': 'secret-token',
                   'SCM_WM_GOOGLE_CLIENT_ID': 'id', 'SCM_WM_GOOGLE_CLIENT_SECRET': 'secret-token',
                   'SCM_WM_GOOGLE_REFRESH_TOKEN': 'refresh',
                   'TELEGRAM_REPORT_BOT_TOKEN': TOKEN, 'TELEGRAM_REPORT_CHAT_ID': CHAT}
            log = io.StringIO()
            phrase = 'private-query-xyz'
            transport = FakeTelegram()
            send = telegram.send
            send_document = telegram.send_document
            with patch.dict(os.environ, env, clear=True), \
                    patch.object(telegram.report_recipient, 'POLICY', synthetic_policy(TOKEN, CHAT)), \
                    patch.object(yandex, 'OUT', str(y_path)), patch.object(google, 'OUT', str(g_path)), \
                    patch.object(yandex, 'fetch', return_value=([(phrase, 5)], META)), \
                    patch.object(google, 'fetch', side_effect=RuntimeError('secret-token ' + phrase)), \
                    patch.object(telegram, 'send', side_effect=lambda text: send(text, TOKEN, CHAT, opener=transport)), \
                    patch.object(telegram, 'send_document',
                                 side_effect=lambda path, name: send_document(path, name, TOKEN, CHAT, opener=transport)), \
                    patch('urllib.request.build_opener', side_effect=AssertionError('unexpected real network')), \
                    contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
                self.assertEqual(telegram.preflight_demand(opener=transport), (TOKEN, CHAT))
                self.assertEqual(yandex.main(), 0)
                self.assertEqual(google.main(), 1)
                os.environ['DEMAND_YANDEX_OUTCOME'] = 'success'
                os.environ['DEMAND_GOOGLE_OUTCOME'] = 'failure'
                self.assertEqual(weekly.main(), 1)
                self.assertEqual(telegram.main(['--require-demand-approval', str(report_path)]), 0)
                self.assertEqual(telegram.main(['--require-demand-approval', '--document',
                                                str(y_path) + '.json', 'yandex-queries.json']), 0)
            self.assertNotIn(phrase, log.getvalue())
            self.assertNotIn('secret-token', log.getvalue())
            self.assertIn(phrase, report_path.read_text(encoding='utf-8'))
            self.assertIn('Google: не удалось получить или сохранить данные',
                          report_path.read_text(encoding='utf-8'))
            self.assertEqual([method for method, _ in transport.calls],
                             ['getChat', 'getChat', 'sendMessage', 'getChat', 'sendDocument'])
            self.assertIn(phrase.encode(), transport.calls[2][1])
            self.assertIn(phrase.encode(), transport.calls[4][1])
            self.assertFalse(g_path.exists())


if __name__ == '__main__':
    unittest.main()
