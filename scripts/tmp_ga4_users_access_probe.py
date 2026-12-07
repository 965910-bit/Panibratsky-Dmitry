#!/usr/bin/env python3
"""One-off, minimal read check for a previously observed GA4 property.

No user identities, roles, counts, or access bindings are requested or output.
The only selected response field is an opaque pagination marker, which is
never returned or printed. A nonconforming response is rejected without output.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request

from google_report_readiness import _valid_credential, refresh_classified
from telegram_report import NoRedirect

REPOSITORY_ID = '1102759388'
# Historically reported for scm-news.ru; this check does not verify a current link.
URL = ('https://analyticsadmin.googleapis.com/v1alpha/properties/531336422/'
       'accessBindings?pageSize=1&fields=nextPageToken')
MAX_RESPONSE = 16384
MAX_PAGE_TOKEN = 4096
OAUTH_STATUSES = frozenset({
    'ok', 'invalid_configuration', 'invalid_grant', 'invalid_client',
    'unauthorized_client', 'access_denied', 'invalid_request', 'http_400',
    'http_401', 'http_403', 'http_404', 'http_429', 'http_5xx', 'http_other',
    'network_or_unconfirmed', 'invalid_response', 'unconfirmed',
})
READ_STATUSES = frozenset({
    'not_checked', 'ok', 'invalid_request', 'invalid_response', 'unauthorized',
    'denied_scope_or_role', 'not_found_or_hidden', 'rate_limited', 'http_other',
    'unconfirmed',
})


def _fixed(value, allowed):
    return value if isinstance(value, str) and value in allowed else 'unconfirmed'


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError('duplicate field')
        obj[key] = value
    return obj


def read_one_page(token, *, opener=None):
    """Call a single fixed GET and return only a fixed status, never its body."""
    if not _valid_credential(token):
        return 'invalid_request'
    req = urllib.request.Request(URL, method='GET', headers={
        'Authorization': 'Bearer ' + token, 'Accept': 'application/json',
    })
    try:
        open_request = opener or urllib.request.build_opener(NoRedirect).open
        with open_request(req, timeout=20) as response:
            raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            return 'invalid_response'
        data = json.loads(raw, object_pairs_hook=_unique_object)
        if not isinstance(data, dict) or set(data) - {'nextPageToken'}:
            return 'invalid_response'
        if 'nextPageToken' in data and (
                not isinstance(data['nextPageToken'], str)
                or len(data['nextPageToken']) > MAX_PAGE_TOKEN):
            return 'invalid_response'
        # A missing pagination marker does NOT establish the number of bindings.
        return 'ok'
    except urllib.error.HTTPError as error:
        status = {401: 'unauthorized', 403: 'denied_scope_or_role',
                  404: 'not_found_or_hidden', 429: 'rate_limited'}.get(error.code, 'http_other')
        error.close()
        return status
    except (ValueError, TypeError, UnicodeError):
        return 'invalid_response'
    except Exception:
        # Neither errors, provider bodies, URLs, nor tokens belong in logs.
        return 'unconfirmed'


def inspect(credentials, *, refresh=refresh_classified, read=read_one_page):
    state = {'oauth': 'unconfirmed', 'list_access': 'not_checked'}
    try:
        oauth, token = refresh(credentials)
        state['oauth'] = _fixed(oauth, OAUTH_STATUSES)
        if state['oauth'] != 'ok':
            return state
        if not _valid_credential(token):
            state['oauth'] = 'invalid_response'
            return state
        state['list_access'] = 'unconfirmed'
        state['list_access'] = _fixed(read(token), READ_STATUSES - {'not_checked'})
    except Exception:
        pass
    return state


def main(env=None):
    env = os.environ if env is None else env
    ref = env.get('GITHUB_REF', '')
    if (env.get('GITHUB_REPOSITORY_ID') != REPOSITORY_ID
            or env.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or env.get('GITHUB_RUN_ATTEMPT') != '1'
            or not isinstance(ref, str) or not re.fullmatch(r'refs/heads/[^\s]{1,255}', ref)):
        print('GA4 property access check blocked.', file=sys.stderr)
        return 1
    credentials = tuple(env.get('SCM_GA4_USERS_' + suffix, '') for suffix in
                        ('CLIENT_ID', 'CLIENT_SECRET', 'REFRESH_TOKEN'))
    state = inspect(credentials)
    state = state if isinstance(state, dict) else {}
    oauth = _fixed(state.get('oauth'), OAUTH_STATUSES)
    read = _fixed(state.get('list_access'), READ_STATUSES)
    print('::notice title=GA4 known property access::oauth=' + oauth + '; list_access=' + read
          + '; one_page_only; no_binding_fields_requested; site_link_unverified'
          + '; no_user_changes; no_messages')
    return 0 if oauth == 'ok' and read == 'ok' else 1


if __name__ == '__main__':
    raise SystemExit(main())
