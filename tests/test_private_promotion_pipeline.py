"""Offline Excel -> encryption -> approved Telegram envelope -> local recovery."""
import base64
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import analytics_ga4_encrypted_backup as crypto
import analytics_private_snapshot as snapshot
import recover_private_report as recover
import telegram_report as telegram
from recipient_fixture import synthetic_policy

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from openpyxl import load_workbook
except ImportError:
    rsa = None

TOKEN = '12345:EXAMPLE_token'
CHAT = '123456789'


class Response:
    def __init__(self, body):
        self.body = body
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self, limit):
        return json.dumps(self.body).encode('utf-8')[:limit]


class FakeTelegram:
    def __init__(self):
        self.calls = []
    def __call__(self, request, timeout=None):
        method = request.full_url.rsplit('/', 1)[-1]
        self.calls.append((method, request.data))
        if method == 'getChat':
            result = {'id': int(CHAT), 'type': 'private'}
        elif method == 'sendDocument':
            result = {'message_id': 1, 'chat': {'id': int(CHAT), 'type': 'private'}}
        else:
            raise AssertionError('unexpected request')
        return Response({'ok': True, 'result': result})


@unittest.skipUnless(rsa, 'cryptography and openpyxl are required')
class Tests(unittest.TestCase):
    def test_report_and_workbook_roundtrip_in_memory_through_fake_telegram(self):
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        public_pem = private_key.public_key().public_bytes(serialization.Encoding.PEM,
                                                          serialization.PublicFormat.SubjectPublicKeyInfo)
        source = '=HYPERLINK("https://example.invalid/","open")'
        doc = {
            'schema': 1, 'created_at': '2026-01-01T00:00:00Z',
            'ga4': {'totals': {'active_users': 1, 'sessions': 2, 'page_views': 3},
                    'totals_metadata': {'sampled': False, 'thresholded': False},
                    'events_metadata': {'sampled': False, 'thresholded': False},
                    'events': {}, 'sources': [{'channel': 'Organic', 'source': source, 'sessions': 1}]},
            'search_console': [{'start': '2025-12-01', 'end': '2025-12-28', 'metrics': None},
                               {'start': '2025-11-03', 'end': '2025-11-30', 'metrics': None}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            public_key = Path(tmp, 'test-public.pem')
            public_key.write_bytes(public_pem)
            encrypted = snapshot.prepare_encrypted(doc, seal=lambda raw: crypto.encrypt(raw, public_key))
        transport = FakeTelegram()
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(telegram.report_recipient, 'POLICY', synthetic_policy(TOKEN, CHAT)), \
                mock.patch('urllib.request.build_opener', side_effect=AssertionError('real network forbidden')):
            self.assertEqual(telegram.send_encrypted_bundle('promotion_snapshot', encrypted,
                                                           TOKEN, CHAT, opener=transport), 1)
        self.assertEqual([method for method, _ in transport.calls], ['getChat', 'sendDocument'])
        sent = transport.calls[1][1]
        self.assertNotIn(source.encode(), sent)
        self.assertNotIn(TOKEN.encode(), sent)
        content = sent.split(b'Content-Type: application/json; charset=utf-8\r\n\r\n', 1)[1]
        bundle = json.loads(content.rsplit(b'\r\n--', 1)[0])
        self.assertEqual(bundle['kind'], 'promotion_snapshot')

        def decrypt(envelope):
            key = private_key.decrypt(base64.b64decode(envelope['key']),
                                      padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                                                   algorithm=hashes.SHA256(), label=None))
            return AESGCM(key).decrypt(base64.b64decode(envelope['nonce']),
                                       base64.b64decode(envelope['ciphertext']), crypto.MARKER.encode())

        restored = recover.decrypt_bundle(bundle, private_key)
        self.assertEqual(restored['promotion-snapshot.json'], decrypt(bundle['snapshot']))
        self.assertEqual(restored['promotion-workbook.xlsx'], decrypt(bundle['workbook']))
        self.assertEqual(json.loads(restored['promotion-snapshot.json'])['ga4']['sources'][0]['source'], source)
        book = load_workbook(io.BytesIO(restored['promotion-workbook.xlsx']))
        self.addCleanup(book.close)
        self.assertEqual(book['Источники']['B2'].value, source)
        self.assertEqual(book['Источники']['B2'].data_type, 's')
        self.assertEqual(book['Поиск Google']['D2'].data_type, 'f')


if __name__ == '__main__':
    unittest.main()
