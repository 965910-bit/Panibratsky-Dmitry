#!/usr/bin/env python3
"""Classify existing report settings and GitHub App grants without revealing values.

This is a read-only, manual main-branch diagnostic. It never sends a Telegram
message, collects a report, changes configuration, or mints an installation
access token. The sole external request is a fixed GitHub API GET authenticated
as the already configured publication app. The result does not prove the owner
of a chat, report delivery, provider access, or possession of a decryption key.
"""
import base64
import hmac
import json
import os
import re
import sys
import time
import urllib.request

import telegram_report

REPOSITORY_ID = '1102759388'
REPOSITORY_OWNER = '965910-bit'
MAX_RESPONSE = 1024 * 1024


def _installation_url(repository):
    # The immutable GitHub repository ID is checked by main(). Keep the host and
    # owner fixed, and never let the repository name change the URL structure.
    if (not isinstance(repository, str)
            or not re.fullmatch(r'965910-bit/[A-Za-z0-9_.-]{1,100}', repository, re.IGNORECASE)
            or repository.split('/', 1)[1] in ('.', '..')):
        raise ValueError('invalid repository')
    return 'https://api.github.com/repos/' + repository + '/installation'


def _approval(value, chat):
    if not isinstance(value, str) or not value:
        return 'not_available'
    if (not re.fullmatch(r'[1-9][0-9]{0,19}', value)
            or not isinstance(chat, str)
            or not re.fullmatch(r'[1-9][0-9]{0,19}', chat)):
        return 'invalid_or_uncomparable'
    return 'matches' if hmac.compare_digest(value, chat) else 'different'


def report_configuration(env):
    """Return fixed classifications only; never output values or call a provider."""
    try:
        telegram_report.credentials(env.get('TELEGRAM_REPORT_BOT_TOKEN', ''),
                                    env.get('TELEGRAM_REPORT_CHAT_ID', ''))
        pair = 'configured'
    except telegram_report.TelegramError:
        pair = 'missing_or_invalid'
    chat = env.get('TELEGRAM_REPORT_CHAT_ID', '')
    return {
        'report_pair': pair,
        'private_approval': _approval(env.get('PRIVATE_REPORT_APPROVED_CHAT_ID', ''), chat),
        'private_flag': 'enabled' if env.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED') == 'true' else 'not_enabled',
        'demand_approval': _approval(env.get('DEMAND_REPORT_APPROVED_CHAT_ID', ''), chat),
        'demand_flag': 'enabled' if env.get('SCM_DEMAND_REPORTS_OWNER_CONFIRMED') == 'true' else 'not_enabled',
        'webmaster_automation': 'enabled' if env.get('SCM_WEBMASTER_AUTOMATION') == '1' else 'not_enabled',
    }


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=')


def app_jwt(app_id, private_key, *, now=None):
    """Sign a short-lived GitHub App JWT entirely in memory."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    if (not isinstance(app_id, str) or not re.fullmatch(r'[1-9][0-9]{0,19}', app_id)
            or not isinstance(private_key, str) or not private_key or len(private_key) > 20000):
        raise ValueError('invalid app configuration')
    key = serialization.load_pem_private_key(private_key.replace('\\n', '\n').encode('utf-8'), password=None)
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 2048:
        raise ValueError('invalid app key')
    timestamp = int(time.time() if now is None else now)
    header = _b64(json.dumps({'alg': 'RS256', 'typ': 'JWT'}, separators=(',', ':')).encode())
    payload = _b64(json.dumps({'iat': timestamp - 60, 'exp': timestamp + 480, 'iss': app_id},
                              separators=(',', ':')).encode())
    unsigned = header + b'.' + payload
    signature = key.sign(unsigned, padding.PKCS1v15(), hashes.SHA256())
    return (unsigned + b'.' + _b64(signature)).decode('ascii')


def _installation(jwt, repository, *, opener=None):
    """Read the verified repository's app installation from GitHub, without redirects."""
    request = urllib.request.Request(_installation_url(repository), method='GET', headers={
        'Accept': 'application/vnd.github+json',
        'Authorization': 'Bearer ' + jwt,
        'X-GitHub-Api-Version': '2022-11-28',
        'User-Agent': 'SCM-Existing-Configuration-Diagnostic/1.0',
    })
    open_request = opener or urllib.request.build_opener(
        urllib.request.ProxyHandler({}), telegram_report.NoRedirect).open
    with open_request(request, timeout=15) as response:
        raw = response.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise ValueError('response too large')
    return json.loads(raw)


def app_permissions(env, *, sign=app_jwt, fetch=_installation):
    """Classify installed app grants; failures never reveal credentials or responses."""
    app_id = env.get('SCM_PUBLICATION_APP_ID', '')
    key = env.get('SCM_PUBLICATION_APP_PRIVATE_KEY', '')
    if not app_id or not key:
        return {'app': 'not_available', 'secrets_permission': 'unavailable',
                'variables_permission': 'unavailable'}
    try:
        repository = env.get('GITHUB_REPOSITORY', '')
        _installation_url(repository)  # Validate before handling the app key or making a request.
        installation = fetch(sign(app_id, key), repository)
        if (not isinstance(installation, dict) or str(installation.get('app_id')) != app_id
                or not isinstance(installation.get('account'), dict)
                or str(installation['account'].get('login', '')).lower() != REPOSITORY_OWNER
                or not isinstance(installation.get('permissions'), dict)):
            raise ValueError('unconfirmed installation')
        grants = installation['permissions']

        def classify(name):
            if name not in grants:
                return 'not_listed'
            value = grants[name]
            return value if value in ('read', 'write') else 'unrecognized'

        return {'app': 'confirmed', 'secrets_permission': classify('secrets'),
                'variables_permission': classify('actions_variables')}
    except Exception:
        return {'app': 'unconfirmed', 'secrets_permission': 'unavailable',
                'variables_permission': 'unavailable'}


def main():
    if (os.environ.get('GITHUB_REPOSITORY_ID') != REPOSITORY_ID
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'):
        print('Existing-configuration diagnostic blocked.', file=sys.stderr)
        return 1
    try:
        _installation_url(os.environ.get('GITHUB_REPOSITORY', ''))
    except ValueError:
        print('Existing-configuration diagnostic blocked.', file=sys.stderr)
        return 1
    try:
        config = report_configuration(os.environ)
        grants = app_permissions(os.environ)
        print('::notice title=Existing report configuration::' +
              '; '.join(f'{key}={value}' for key, value in config.items()) +
              '; ownership_and_delivery_not_tested')
        print('::notice title=Publication app permissions::' +
              '; '.join(f'{key}={value}' for key, value in grants.items()) +
              '; no_configuration_changed')
        return 0
    except Exception:
        # No exceptions, provider responses or environment values enter logs.
        print('::error title=Existing configuration::diagnostic_unconfirmed', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
