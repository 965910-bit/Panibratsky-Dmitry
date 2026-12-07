#!/usr/bin/env python3
"""One-off, fixed-scope checks against existing OAuth refresh responses.

Only the Google token endpoint is called. The full response, access tokens and
credential values stay in memory; only fixed present/absent/unknown flags are
printed. No Google resources, messages or stored secrets are changed.
"""
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

from google_report_readiness import GOOGLE_TOKEN_URL, MAX_OAUTH_BODY, _valid_credential
from telegram_report import NoRedirect

REPOSITORY_ID = '1102759388'
# Check the exact working ref without placing its name in the workflow text.
REF_SHA256 = 'd2e0133a71b67ade82bebe24c2beae05528d165d73b320c2a39bf3e7eea10991'
PREFIX = 'https://www.googleapis.com/auth/'
GROUPS = {
    'ga4_users': ('SCM_GA4_USERS_', PREFIX + 'analytics.manage.users',
                  (PREFIX + 'analytics.manage.users.readonly',)),
    'bigquery': ('SCM_BQ_READ_', PREFIX + 'bigquery.readonly',
                 (PREFIX + 'bigquery', PREFIX + 'cloud-platform', PREFIX + 'cloud-platform.read-only')),
    'gtm': ('SCM_GTM_', PREFIX + 'tagmanager.edit.containers',
            (PREFIX + 'tagmanager.readonly',)),
}


def eligible(env):
    ref = env.get('GITHUB_REF', '')
    return (env.get('GITHUB_REPOSITORY_ID') == REPOSITORY_ID
            and env.get('GITHUB_EVENT_NAME') == 'push'
            and env.get('GITHUB_RUN_ATTEMPT') == '1'
            and isinstance(ref, str) and len(ref) <= 512
            and hashlib.sha256(ref.encode('utf-8')).hexdigest() == REF_SHA256)


def check(group, credentials, *, opener=None):
    """Classify only the predefined scopes returned for this access token."""
    unknown = {'expected_scope': 'unknown', 'api_alternative': 'unknown'}
    if group not in GROUPS or len(credentials) != 3 or not all(_valid_credential(v) for v in credentials):
        return 'unavailable', unknown
    _, expected, alternatives = GROUPS[group]
    body = urllib.parse.urlencode({'client_id': credentials[0], 'client_secret': credentials[1],
                                   'refresh_token': credentials[2], 'grant_type': 'refresh_token'}).encode()
    request = urllib.request.Request(GOOGLE_TOKEN_URL, data=body, method='POST', headers={
        'Accept': 'application/json', 'Content-Type': 'application/x-www-form-urlencoded',
    })
    try:
        open_request = opener or urllib.request.build_opener(NoRedirect).open
        with open_request(request, timeout=20) as response:
            raw = response.read(MAX_OAUTH_BODY + 1)
        if len(raw) > MAX_OAUTH_BODY:
            return 'unconfirmed', unknown
        payload = json.loads(raw)
        if not isinstance(payload, dict) or not _valid_credential(payload.get('access_token')):
            return 'unconfirmed', unknown
        scope = payload.get('scope')
        if (not isinstance(scope, str) or not scope.strip() or len(scope) > MAX_OAUTH_BODY
                or any(ord(c) < 32 or ord(c) == 127 for c in scope) or len(scope.split()) > 100):
            return 'unconfirmed', unknown
        found = set(scope.split())
        return 'ok', {
            'expected_scope': 'present' if expected in found else 'absent',
            'api_alternative': 'present' if any(value in found for value in alternatives) else 'absent',
        }
    except urllib.error.HTTPError as error:
        error.close()
        return 'unconfirmed', unknown
    except Exception:
        return 'unconfirmed', unknown


def main(env=None, *, inspect=check, gate_only=False):
    env = os.environ if env is None else env
    if not eligible(env):
        print('Existing grant flag check blocked.', file=sys.stderr)
        return 1
    if gate_only:
        print('Existing grant flag check eligible.')
        return 0
    all_confirmed = True
    for group, (prefix, _, _) in GROUPS.items():
        credentials = tuple(env.get(prefix + suffix, '') for suffix in
                            ('CLIENT_ID', 'CLIENT_SECRET', 'REFRESH_TOKEN'))
        try:
            status, flags = inspect(group, credentials)
        except Exception:
            status, flags = 'unconfirmed', {}
        status = status if isinstance(status, str) and status in ('ok', 'unconfirmed', 'unavailable') else 'unconfirmed'
        values = []
        for label in ('expected_scope', 'api_alternative'):
            value = flags.get(label) if isinstance(flags, dict) and status == 'ok' else None
            values.append(value if isinstance(value, str) and value in ('present', 'absent') else 'unknown')
        if status != 'ok' or 'unknown' in values:
            all_confirmed = False
        print('::notice title=Existing OAuth scope flags::source=' + group + '; status=' + status
              + '; expected_scope=' + values[0] + '; api_alternative=' + values[1]
              + '; token_not_logged; no_resource_requests; no_secret_changes')
    return 0 if all_confirmed else 1


if __name__ == '__main__':
    if len(sys.argv) > 2 or (len(sys.argv) == 2 and sys.argv[1] != '--gate'):
        raise SystemExit(2)
    raise SystemExit(main(gate_only=len(sys.argv) == 2))
