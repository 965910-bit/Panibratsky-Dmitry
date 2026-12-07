#!/usr/bin/env python3
"""Temporary check of fixed scope flags on already-working OAuth credentials.

Only the Google token endpoint is called; the access token and full scope list
stay in memory. No Google resource is read and no secret is changed.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

from google_report_readiness import GOOGLE_TOKEN_URL, MAX_OAUTH_BODY, _valid_credential
from telegram_report import NoRedirect

REPOSITORY_ID = '1102759388'
BRANCH = 'refs/heads/arena/7898143a-panibratsky-dmitry'
GROUPS = (('ga4_users', 'SCM_GA4_USERS_'), ('bigquery', 'SCM_BQ_READ_'), ('gtm', 'SCM_GTM_'))
SCOPE_PREFIX = 'https://www.googleapis.com/auth/'
FLAGS = (('webmasters', SCOPE_PREFIX + 'webmasters'),
         ('webmasters_readonly', SCOPE_PREFIX + 'webmasters.readonly'),
         ('ga4_edit', SCOPE_PREFIX + 'analytics.edit'),
         ('ga4_readonly', SCOPE_PREFIX + 'analytics.readonly'),
         ('ga4_full', SCOPE_PREFIX + 'analytics'))


def check(creds, *, opener=None):
    unknown = {label: 'unknown' for label, _ in FLAGS}
    if len(creds) != 3 or not all(_valid_credential(v) for v in creds):
        return 'unavailable', unknown
    data = urllib.parse.urlencode({'client_id': creds[0], 'client_secret': creds[1],
                                   'refresh_token': creds[2], 'grant_type': 'refresh_token'}).encode()
    req = urllib.request.Request(GOOGLE_TOKEN_URL, data=data, method='POST', headers={
        'Accept': 'application/json', 'Content-Type': 'application/x-www-form-urlencoded'})
    try:
        open_request = opener or urllib.request.build_opener(NoRedirect).open
        with open_request(req, timeout=20) as resp:
            raw = resp.read(MAX_OAUTH_BODY + 1)
        if len(raw) > MAX_OAUTH_BODY:
            return 'unconfirmed', unknown
        payload = json.loads(raw)
        if not isinstance(payload, dict) or not _valid_credential(payload.get('access_token')):
            return 'unconfirmed', unknown
        scope = payload.get('scope')
        if not isinstance(scope, str) or not scope.strip() or len(scope) > MAX_OAUTH_BODY:
            return 'unconfirmed', unknown
        if '\n' in scope or '\r' in scope or len(scope.split()) > 100:
            return 'unconfirmed', unknown
        found = set(scope.split())
        return 'ok', {label: ('present' if value in found else 'absent') for label, value in FLAGS}
    except urllib.error.HTTPError as exc:
        exc.close()
        return 'unconfirmed', unknown
    except Exception:
        return 'unconfirmed', unknown


def main(env=None, *, inspect=check):
    env = os.environ if env is None else env
    if (env.get('GITHUB_REPOSITORY_ID') != REPOSITORY_ID
            or env.get('GITHUB_REF') != BRANCH
            or env.get('GITHUB_EVENT_NAME') != 'push'
            or env.get('GITHUB_RUN_ATTEMPT') != '1'):
        print('Existing scope check blocked.', file=sys.stderr)
        return 1
    for source, prefix in GROUPS:
        creds = tuple(env.get(prefix + suffix, '') for suffix in
                      ('CLIENT_ID', 'CLIENT_SECRET', 'REFRESH_TOKEN'))
        try:
            status, flags = inspect(creds)
        except Exception:
            status, flags = 'unconfirmed', {}
        status = status if status in ('ok', 'unconfirmed', 'unavailable') else 'unconfirmed'
        parts = []
        for label, _ in FLAGS:
            value = flags.get(label) if isinstance(flags, dict) else None
            parts.append(label + '=' + (value if value in ('present', 'absent', 'unknown') else 'unknown'))
        print('::notice title=Existing Google scopes::source=' + source + '; status=' + status + '; '
              + '; '.join(parts) + '; token_not_logged; no_resource_requests; no_secret_changes')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
