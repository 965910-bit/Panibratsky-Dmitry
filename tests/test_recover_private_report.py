"""Generated-key, offline recovery; no real key, Telegram or Google is used."""
import base64
import contextlib
import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import analytics_ga4_encrypted_backup as crypto
import recover_private_report as recover

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
except ImportError:
    rsa = None


@unittest.skipUnless(rsa, 'cryptography is required')
class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.private = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        cls.other = rsa.generate_private_key(public_exponent=65537, key_size=3072)

    def make_bundle(self, tmp):
        pub = Path(tmp, 'public.pem')
        pub.write_bytes(self.private.public_key().public_bytes(serialization.Encoding.PEM,
                                                               serialization.PublicFormat.SubjectPublicKeyInfo))
        raw = json.dumps({'schema': 1, 'private': 'PRIVATE-DATA-X'}).encode()
        bundle = {'schema': 1, 'kind': 'ga4_config_backup', 'backup': crypto.encrypt(raw, pub)}
        return bundle, raw

    def key_file(self, tmp, key=None):
        path = Path(tmp, 'key.pem')
        path.write_bytes((key or self.private).private_bytes(serialization.Encoding.PEM,
                         serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        return path

    def test_cli_recovers_to_new_private_directory_without_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle, raw = self.make_bundle(tmp)
            source = Path(tmp, 'bundle.json')
            source.write_text(json.dumps(bundle), encoding='utf-8')
            key = self.key_file(tmp)
            target = Path(tmp, 'recovered')
            with mock.patch('urllib.request.build_opener', side_effect=AssertionError('network forbidden')), \
                    contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(recover.main(['--bundle', str(source), '--private-key', str(key),
                                               '--output-dir', str(target)]), 0)
            self.assertEqual((target / 'ga4-config-backup.json').read_bytes(), raw)
            self.assertEqual(target.stat().st_mode & 0o777, 0o700)
            self.assertEqual((target / 'ga4-config-backup.json').stat().st_mode & 0o777, 0o600)
            self.assertNotIn('PRIVATE-DATA-X', out.getvalue() + err.getvalue())
            self.assertNotIn(str(key), out.getvalue() + err.getvalue())

    def test_readme_shell_example_recovers_a_generated_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle, raw = self.make_bundle(tmp)
            source = Path(tmp, 'bundle.json')
            source.write_text(json.dumps(bundle), encoding='utf-8')
            key = self.key_file(tmp)
            target = Path(tmp, 'recovered')
            readme = (ROOT / 'README.md').read_text(encoding='utf-8')
            start = readme.index('python scripts/recover_private_report.py --bundle ')
            command = readme[start:readme.index('\n```', start)]
            command = command.replace('python ', shlex.quote(sys.executable) + ' ', 1)
            for placeholder, value in (
                ('/безопасный/путь/promotion-snapshot-encrypted.json', source),
                ('/безопасный/путь/private-key.pem', key),
                ('/безопасный/путь/новый-каталог', target),
            ):
                command = command.replace(placeholder, shlex.quote(str(value)))
            result = subprocess.run(['sh', '-c', command], cwd=ROOT, text=True,
                                    capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((target / 'ga4-config-backup.json').read_bytes(), raw)

    def test_wrong_key_tampering_and_existing_destination_never_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle, raw = self.make_bundle(tmp)
            source = Path(tmp, 'bundle.json')
            source.write_text(json.dumps(bundle), encoding='utf-8')
            target = Path(tmp, 'out')
            wrong = self.key_file(tmp, self.other)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(recover.main(['--bundle', str(source), '--private-key', str(wrong),
                                               '--output-dir', str(target)]), 1)
            self.assertFalse(target.exists())
            key = self.key_file(tmp)
            target.mkdir()
            original = target / 'ga4-config-backup.json'
            original.write_text('existing', encoding='utf-8')
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(recover.main(['--bundle', str(source), '--private-key', str(key),
                                               '--output-dir', str(target)]), 1)
            self.assertEqual(original.read_text(encoding='utf-8'), 'existing')
            ciphertext = bytearray(base64.b64decode(bundle['backup']['ciphertext']))
            ciphertext[-1] ^= 1
            bundle['backup']['ciphertext'] = base64.b64encode(ciphertext).decode()
            with self.assertRaises(Exception):
                recover.decrypt_bundle(bundle, self.private)

    def test_encrypted_pem_and_bad_bundle_are_handled_locally(self):
        data = self.private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.BestAvailableEncryption(b'test-password'))
        recovered = recover.load_key(data, ask_password=lambda prompt: 'test-password')
        self.assertEqual(recovered.public_key().public_numbers(), self.private.public_key().public_numbers())
        for bad in ({}, {'schema': True, 'kind': 'ga4_config_backup', 'backup': {}},
                    {'schema': 1, 'kind': [], 'backup': {}}):
            with self.subTest(bad=bad), self.assertRaises(recover.RecoveryError):
                recover.decrypt_bundle(bad, self.private)

    def test_refuses_output_inside_repository_and_cleans_partial_new_directory(self):
        with self.assertRaises(recover.RecoveryError):
            recover.write_new_directory(ROOT / '.cache' / 'never-create-private', {'ga4-config-backup.json': b'x'})
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp, 'new')
            with self.assertRaises(recover.RecoveryError):
                recover.write_new_directory(target, {'ga4-config-backup.json': b'private', 'bad-name': b'x'})
            self.assertFalse(target.exists())

    def test_reader_refuses_symlinks_special_files_and_oversized_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp, 'file')
            source.write_bytes(b'123456')
            with self.assertRaises(recover.RecoveryError):
                recover.read_regular(source, 5)
            link = Path(tmp, 'link')
            link.symlink_to(source)
            if hasattr(os, 'O_NOFOLLOW'):
                with self.assertRaises(OSError):
                    recover.read_regular(link, 10)
            if hasattr(os, 'mkfifo'):
                fifo = Path(tmp, 'fifo')
                os.mkfifo(fifo)
                with self.assertRaises(recover.RecoveryError):
                    recover.read_regular(fifo, 10)


class WorkflowDependencyTests(unittest.TestCase):
    def test_main_ci_installs_private_report_dependencies_before_python_suite(self):
        workflow = (ROOT / '.github/workflows/site-tests.yml').read_text(encoding='utf-8')
        self.assertIn('requirements/private-reports.lock', workflow)
        self.assertIn('import cryptography, openpyxl', workflow)
        self.assertLess(workflow.index('requirements/private-reports.lock'),
                        workflow.index('python -m unittest discover -s tests -v'))


if __name__ == '__main__': unittest.main()
