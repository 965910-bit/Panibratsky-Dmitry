#!/usr/bin/env python3
"""Inspect four fixed Search Console URLs and encrypt the result for the owner.

This is a bounded read of Google's indexed version, not a live test or an
indexing request. The recipient is chosen by the repository owner at dispatch;
only ciphertext is emitted in a GitHub check annotation, and no report is sent to Telegram.
"""
import base64
from datetime import datetime, timezone
import json
import os
import re
import sys

import analytics_ga4_wif_read as ga4
import google_wif_monitors as monitors
import webmaster_google_full_inspection as inspection
import webmaster_google_wif_read as gsc
from webmaster_readonly import DOMAIN_PROPERTY

OPERATION = 'gsc_priority_encrypted'
PRIORITY_URLS = tuple(inspection.BASE + name for name in (
    'scm-warehouse-equipment.html', 'scm-topic-catalog.html',
    'scm-network-operations.html', 'kontur-360.html',
))
CONTEXT = b'SCM-News Search Console priority inspection v1'
MAX_PLAINTEXT = 16000
MAX_ANNOTATION = 32000
RUN_ID = re.compile(r'[1-9][0-9]{0,19}\Z')
SHA = re.compile(r'[a-f0-9]{40}\Z')


class InspectionError(Exception):
    """A fixed failure category; never contains a token or API response."""


def _b64(raw):
    return base64.b64encode(raw).decode('ascii')


def _decode(value, *, size=None, maximum=None):
    if not isinstance(value, str) or len(value) > (maximum or 1024):
        raise InspectionError('invalid_envelope')
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, TypeError):
        raise InspectionError('invalid_envelope') from None
    if _b64(raw) != value or (size is not None and len(raw) != size):
        raise InspectionError('invalid_envelope')
    return raw


def _recipient(value):
    from cryptography.hazmat.primitives.asymmetric import x25519
    raw = _decode(value, size=32)
    try:
        public = x25519.X25519PublicKey.from_public_bytes(raw)
        # Reject low-order public keys before requesting any Google token.
        x25519.X25519PrivateKey.generate().exchange(public)
    except ValueError:
        raise InspectionError('invalid_recipient') from None
    return raw


def check_context(env):
    """Fail closed before authentication, including the immutable owner actor."""
    repo = env.get('GITHUB_REPOSITORY', '')
    if not isinstance(repo, str) or not ga4.REPO_PATTERN.fullmatch(repo):
        raise InspectionError('context_rejected')
    expected = {
        'GITHUB_ACTIONS': 'true',
        'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REF': 'refs/heads/main',
        'GITHUB_REF_PROTECTED': 'true',
        'GITHUB_REPOSITORY_ID': ga4.REPOSITORY_ID,
        'GITHUB_REPOSITORY_OWNER_ID': ga4.OWNER_ID,
        'GITHUB_ACTOR_ID': ga4.OWNER_ID,
        'SCM_WIF_SENDER_ID': ga4.OWNER_ID,
        'GITHUB_WORKFLOW_REF': repo + '/' + ga4.MAIN_WORKFLOW + '@refs/heads/main',
        'GITHUB_RUN_ATTEMPT': '1',
        'SCM_WIF_OPERATION': OPERATION,
        'SCM_WIF_APPLY': 'false',
        'SCM_WIF_EVENT_NAME': '',
    }
    if any(env.get(name) != value for name, value in expected.items()):
        raise InspectionError('context_rejected')
    sha, run_id = env.get('GITHUB_SHA', ''), env.get('GITHUB_RUN_ID', '')
    if (not isinstance(sha, str) or not SHA.fullmatch(sha)
            or env.get('SCM_WIF_WORKFLOW_SHA') != sha
            or not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id)):
        raise InspectionError('context_rejected')
    recipient = _recipient(env.get('SCM_WIF_RECIPIENT', ''))
    if len(PRIORITY_URLS) != 4 or len(set(PRIORITY_URLS)) != 4 or not set(PRIORITY_URLS) <= set(inspection.URLS):
        raise InspectionError('invalid_url_set')
    return recipient, run_id


def _key(shared, recipient, ephemeral, run_id):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    info = CONTEXT + b'\0' + run_id.encode('ascii') + b'\0' + recipient + ephemeral
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(shared)


def encrypt_report(report, recipient, run_id):
    """Create an authenticated X25519/HKDF/AES-GCM envelope, never plaintext on disk."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import x25519
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if (not isinstance(recipient, bytes) or len(recipient) != 32
            or not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id)):
        raise InspectionError('invalid_recipient')
    cleartext = json.dumps(report, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(cleartext) > MAX_PLAINTEXT:
        raise InspectionError('report_too_large')
    ephemeral_private = x25519.X25519PrivateKey.generate()
    ephemeral = ephemeral_private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    shared = ephemeral_private.exchange(x25519.X25519PublicKey.from_public_bytes(recipient))
    key = _key(shared, recipient, ephemeral, run_id)
    nonce = os.urandom(12)
    encrypted = AESGCM(key).encrypt(nonce, cleartext, CONTEXT + b'\0' + run_id.encode('ascii'))
    return {'version': 1, 'run_id': run_id, 'algorithm': 'X25519-HKDF-SHA256-AES256-GCM',
            'ephemeral': _b64(ephemeral), 'nonce': _b64(nonce), 'ciphertext': _b64(encrypted)}


def decrypt_report(envelope, private_key, expected_run_id):
    """Local recovery helper: authenticate the envelope before returning its JSON."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import x25519
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if (not isinstance(envelope, dict)
            or set(envelope) != {'version', 'run_id', 'algorithm', 'ephemeral', 'nonce', 'ciphertext'}
            or type(envelope['version']) is not int or envelope['version'] != 1
            or envelope['algorithm'] != 'X25519-HKDF-SHA256-AES256-GCM'
            or not isinstance(expected_run_id, str) or not RUN_ID.fullmatch(expected_run_id)
            or envelope['run_id'] != expected_run_id
            or not isinstance(private_key, bytes) or len(private_key) != 32):
        raise InspectionError('invalid_envelope')
    ephemeral = _decode(envelope['ephemeral'], size=32)
    nonce = _decode(envelope['nonce'], size=12)
    ciphertext = _decode(envelope['ciphertext'], maximum=(MAX_PLAINTEXT + 16) * 2)
    if not 16 <= len(ciphertext) <= MAX_PLAINTEXT + 16:
        raise InspectionError('invalid_envelope')
    private = x25519.X25519PrivateKey.from_private_bytes(private_key)
    recipient = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    shared = private.exchange(x25519.X25519PublicKey.from_public_bytes(ephemeral))
    cleartext = AESGCM(_key(shared, recipient, ephemeral, expected_run_id)).decrypt(
        nonce, ciphertext, CONTEXT + b'\0' + expected_run_id.encode('ascii'))
    return json.loads(cleartext)


def encode_annotation(envelope):
    """Use a bounded URL-safe alphabet so ciphertext cannot inject Actions commands."""
    encoded = base64.urlsafe_b64encode(
        json.dumps(envelope, ensure_ascii=True, separators=(',', ':')).encode('ascii')).decode('ascii')
    if len(encoded) > MAX_ANNOTATION:
        raise InspectionError('report_too_large')
    return encoded


def decode_annotation(value):
    """Recover the encrypted envelope from a GitHub check annotation, not its plaintext."""
    if (not isinstance(value, str) or len(value) > MAX_ANNOTATION
            or not re.fullmatch(r'[A-Za-z0-9_-]+={0,2}', value)):
        raise InspectionError('invalid_envelope')
    try:
        raw = base64.b64decode(value, altchars=b'-_', validate=True)
        if base64.urlsafe_b64encode(raw).decode('ascii') != value:
            raise ValueError()
        result = json.loads(raw.decode('ascii'))
    except (ValueError, UnicodeError):
        raise InspectionError('invalid_envelope') from None
    if not isinstance(result, dict):
        raise InspectionError('invalid_envelope')
    return result


def _last_crawl(value):
    if not isinstance(value, str) or len(value) > 64:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return value if parsed.tzinfo is not None else None
    except ValueError:
        return None


def inspect_priorities(token, *, verify=gsc.verify, call=inspection.request, now=None):
    """Read a fixed set once; stop at the first failure, preserving partial status."""
    if not isinstance(token, str) or not ga4.TOKEN.fullmatch(token) or verify(token) != 'siteOwner':
        raise InspectionError('identity_unconfirmed')
    rows, error = [], None
    for url in PRIORITY_URLS:
        try:
            payload = call(token, url, DOMAIN_PROPERTY)
            row = inspection.classify(url, payload)
            result = payload['inspectionResult']['indexStatusResult']
            row['last_crawl_time'] = _last_crawl(result.get('lastCrawlTime'))
            for source, destination in (('googleCanonical', 'google_canonical_url'),
                                        ('userCanonical', 'user_canonical_url')):
                canonical = result.get(source)
                # Preserve only a fixed canonical URL; never trust or follow an arbitrary URL.
                row[destination] = canonical if isinstance(canonical, str) and canonical in inspection.URLS else None
            rows.append(row)
        except Exception as exc:
            error = monitors._inspection_error_category(exc)
            break
    stamp = now or datetime.now(timezone.utc)
    return {'source': 'Search Console URL Inspection API; indexed version, not live',
            'observed_at': stamp.isoformat(timespec='seconds'),
            'requested': len(PRIORITY_URLS), 'completed': len(rows),
            'complete': len(rows) == len(PRIORITY_URLS), 'error': error, 'rows': rows}


def main(args=None, env=None):
    args = sys.argv[1:] if args is None else args
    environ = os.environ if env is None else env
    token = environ.pop('GSC_WIF_ACCESS_TOKEN', '')
    try:
        if args not in ([], ['--check-config']):
            raise InspectionError('invalid_inputs')
        recipient, run_id = check_context(environ)
        if args:
            print('::notice title=GSC priority inspection::context_ok; google_requests=0')
            return 0
        report = inspect_priorities(token)
        envelope = encrypt_report(report, recipient, run_id)
        # Only authenticated ciphertext is public. The owner's private key never
        # leaves their local machine, and provider response text is never logged.
        print('::notice title=GSC encrypted inspection::' + encode_annotation(envelope))
        print('::notice title=GSC priority inspection::encrypted_result_ready; complete='
              + str(report['complete']).lower() + '; google_writes=0; indexing_requests=0; telegram_writes=0')
        return 0 if report['complete'] else 1
    except Exception:
        # Never log exception strings, raw responses, keys, or credentials.
        print('::error title=GSC priority inspection::unconfirmed; google_writes=0; indexing_requests=0; telegram_writes=0', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
