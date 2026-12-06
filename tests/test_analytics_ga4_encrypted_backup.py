import base64
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import analytics_ga4_encrypted_backup as b
import telegram_report

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:
    rsa = None


class Tests(unittest.TestCase):
    def info(self, *a, **k):
        return {'domain_matches': True, 'can_edit': True, 'property': 'properties/123',
                'token': 'secret', 'key_event_count': 2, 'present': [b.GOALS[0]],
                'old_custom_deletable': 1}

    def pages(self, *a):
        return [{'eventName': b.GOALS[0]},
                {'eventName': 'private_old', 'custom': True, 'deletable': True, 'name': 'private_id'}]

    def test_backup_returns_ciphertext_not_private_content(self):
        plaintext = []
        def seal(raw):
            plaintext.append(json.loads(raw))
            return {'ciphertext': 'encrypted'}
        result = b.backup(('a', 'b', 'c'), find=self.info, list_pages=self.pages, seal=seal)
        self.assertEqual(plaintext[0]['key_events'][0]['eventName'], 'private_old')
        self.assertNotIn('private_old', str(result))
        self.assertNotIn('private_id', str(result))

    def test_state_change_stops_before_seal(self):
        def find(*a, **kw):
            return dict(self.info(), key_event_count=4)
        seal = mock.Mock()
        with self.assertRaises(b.AnalyticsError):
            b.backup(('a', 'b', 'c'), find=find, list_pages=self.pages, seal=seal)
        seal.assert_not_called()

    def test_preflight_before_collection_and_private_delivery(self):
        env = {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/main',
               'GITHUB_REPOSITORY_ID': '1102759388', 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true'}
        log = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(b.telegram_report, 'preflight_sensitive', return_value=('bot', 'chat')), \
                mock.patch.object(b, 'backup', return_value={'encrypted': 'opaque'}) as backup, \
                mock.patch.object(b.telegram_report, 'send_encrypted_bundle', return_value=1) as send, \
                contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            self.assertEqual(b.main(), 0)
            backup.assert_called_once()
            send.assert_called_once_with('ga4_config_backup', {'backup': {'encrypted': 'opaque'}}, 'bot', 'chat')
        self.assertNotIn('opaque', log.getvalue())
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(b.telegram_report, 'preflight_sensitive', side_effect=ValueError('secret')), \
                mock.patch.object(b, 'backup') as backup, contextlib.redirect_stderr(log):
            self.assertEqual(b.main(), 1)
            backup.assert_not_called()
        self.assertNotIn('secret', log.getvalue())

    def test_opt_in_is_required(self):
        env = {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/main',
               'GITHUB_REPOSITORY_ID': '1102759388'}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(b, 'backup') as backup:
            self.assertEqual(b.main(), 1)
            backup.assert_not_called()

    @unittest.skipUnless(rsa, 'cryptography not installed')
    def test_encrypted_envelope_roundtrips_with_a_local_test_key(self):
        private = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        pem = private.public_key().public_bytes(serialization.Encoding.PEM,
                                                 serialization.PublicFormat.SubjectPublicKeyInfo)
        with tempfile.TemporaryDirectory() as tmp:
            key_path = Path(tmp) / 'key.pem'
            key_path.write_bytes(pem)
            envelope = b.encrypt(b'fixture-private-content', key_path)
        self.assertTrue(telegram_report._valid_envelope(envelope))
        key = private.decrypt(base64.b64decode(envelope['key']),
                              padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                                           algorithm=hashes.SHA256(), label=None))
        plain = AESGCM(key).decrypt(base64.b64decode(envelope['nonce']),
                                    base64.b64decode(envelope['ciphertext']), b.MARKER.encode())
        self.assertEqual(plain, b'fixture-private-content')
        self.assertNotIn('fixture-private-content', str(envelope))


if __name__ == '__main__':
    unittest.main()
