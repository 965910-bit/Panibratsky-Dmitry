#!/usr/bin/env python3
"""Recover a new private Telegram bundle locally; never contact the network.

Creates a new directory with mode-0600 plaintext files. The matching private
RSA key stays on the owner's machine. Encryption protects confidentiality and
integrity, but possession of the public key alone does not authenticate who
created a bundle.
"""
import argparse
import base64
import getpass
import json
import os
import stat
import sys
from pathlib import Path

import telegram_report
from analytics_ga4_encrypted_backup import MARKER

MAX_KEY_BYTES = 65_536


class RecoveryError(Exception):
    pass


def read_regular(path, maximum):
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > maximum:
            raise RecoveryError('invalid file')
        with os.fdopen(fd, 'rb') as handle:
            fd = -1
            data = handle.read(maximum + 1)
        if len(data) > maximum:
            raise RecoveryError('file too large')
        return data
    finally:
        if fd != -1:
            os.close(fd)


def load_key(data, ask_password=getpass.getpass):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    try:
        key = serialization.load_pem_private_key(data, password=None)
    except TypeError:
        password = ask_password('Пароль закрытого ключа (не отображается): ').encode('utf-8')
        key = serialization.load_pem_private_key(data, password=password)
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 3072:
        raise RecoveryError('invalid private key')
    return key


def decrypt_bundle(bundle, private_key):
    """Validate the exact new bundle format and decrypt all parts in memory."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not isinstance(private_key, rsa.RSAPrivateKey) or private_key.key_size < 3072:
        raise RecoveryError('invalid private key')
    if not isinstance(bundle, dict) or type(bundle.get('schema')) is not int or bundle['schema'] != 1:
        raise RecoveryError('invalid bundle')
    formats = {
        'promotion_snapshot': {'snapshot': 'promotion-snapshot.json', 'workbook': 'promotion-workbook.xlsx'},
        'ga4_config_backup': {'backup': 'ga4-config-backup.json'},
    }
    kind = bundle.get('kind')
    if not isinstance(kind, str) or kind not in formats or set(bundle) != {'schema', 'kind', *formats[kind]}:
        raise RecoveryError('invalid bundle')
    output = {}
    for part, filename in formats[kind].items():
        envelope = bundle[part]
        if not telegram_report._valid_envelope(envelope):
            raise RecoveryError('invalid envelope')
        wrapped = base64.b64decode(envelope['key'], validate=True)
        nonce = base64.b64decode(envelope['nonce'], validate=True)
        ciphertext = base64.b64decode(envelope['ciphertext'], validate=True)
        aes_key = private_key.decrypt(wrapped, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                                                            algorithm=hashes.SHA256(), label=None))
        if len(aes_key) != 32:
            raise RecoveryError('invalid symmetric key')
        plaintext = AESGCM(aes_key).decrypt(nonce, ciphertext, MARKER.encode())
        if part == 'workbook':
            if not plaintext.startswith(b'PK\x03\x04'):
                raise RecoveryError('invalid workbook')
        else:
            doc = json.loads(plaintext)
            if not isinstance(doc, dict) or type(doc.get('schema')) is not int or doc['schema'] != 1:
                raise RecoveryError('invalid document')
        output[filename] = plaintext
    return output


def write_new_directory(path, files):
    """Create a private output directory without overwriting existing data."""
    target = Path(path)
    try:
        target.resolve().relative_to(Path(__file__).resolve().parents[1])
    except ValueError:
        pass
    else:
        raise RecoveryError('output must be outside the repository')
    target.mkdir(mode=0o700, exist_ok=False)
    created = []
    try:
        for name, content in files.items():
            if name not in ('promotion-snapshot.json', 'promotion-workbook.xlsx', 'ga4-config-backup.json'):
                raise RecoveryError('invalid output name')
            dest = target / name
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
            fd = os.open(dest, flags, 0o600)
            created.append(dest)
            try:
                if hasattr(os, 'fchmod'):
                    os.fchmod(fd, 0o600)
                with os.fdopen(fd, 'wb') as handle:
                    fd = -1
                    handle.write(content)
            finally:
                if fd != -1:
                    os.close(fd)
    except Exception:
        for dest in created:
            try:
                dest.unlink()
            except OSError:
                pass
        try:
            target.rmdir()
        except OSError:
            pass
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description='Локально расшифровать новый приватный bundle в новый каталог.')
    parser.add_argument('--bundle', required=True, help='JSON-документ из личного Telegram')
    parser.add_argument('--private-key', required=True, help='путь к закрытому RSA PEM на этом устройстве')
    parser.add_argument('--output-dir', required=True, help='несуществующий каталог вне публичного репозитория')
    args = parser.parse_args(argv)
    try:
        raw = read_regular(args.bundle, telegram_report.MAX_SENSITIVE_BUNDLE)
        bundle = json.loads(raw)
        key = load_key(read_regular(args.private_key, MAX_KEY_BYTES))
        files = decrypt_bundle(bundle, key)
        write_new_directory(args.output_dir, files)
    except Exception:
        # Neither paths, private key, plaintext nor provider-supplied data are
        # echoed; an existing destination is never overwritten.
        print('Восстановление не завершено: проверьте файлы, ключ и новый каталог.', file=sys.stderr)
        return 1
    print('Локальные файлы восстановлены. Сохраняйте их конфиденциально и проверяйте происхождение bundle.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
