#!/usr/bin/env python3
"""Read-only count of GA4 property access bindings; no identities are emitted.

Request only binding resource names and the pagination token. Names are used
only to validate and count records in memory, not displayed or saved. Provider
responses containing unrequested fields (including user emails or roles) fail
closed, although those fields would already have reached memory in that case.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from analytics_ga4_diagnostic import inventory, PROPERTY
from webmaster_after_deploy import refresh_google
from webmaster_readonly import NoRedirect

MAX_RESPONSE = 1_048_576
MAX_BINDING_NAME = 1024


def _unique_object(pairs):
    """Reject duplicate keys instead of allowing an unrequested value to vanish."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('invalid response')
        result[key] = value
    return result


def _valid_binding(binding, prop):
    if not isinstance(binding, dict) or set(binding) != {'name'}:
        return False
    name = binding['name']
    prefix = prop + '/accessBindings/'
    if not isinstance(name, str) or len(name) > MAX_BINDING_NAME or not name.startswith(prefix):
        return False
    suffix = name[len(prefix):]
    return bool(suffix) and '/' not in suffix and suffix.isprintable()


def probe(config, users, *, find=inventory, refresh=refresh_google, opener=None):
    if not all(users):
        return 'not_configured', None
    info = find(*config, include_private=True)
    prop = info.get('property', '')
    if not info.get('domain_matches') or not isinstance(prop, str) or not PROPERTY.fullmatch(prop):
        raise ValueError('identity')
    token = refresh(*users)
    if not isinstance(token, str) or not token or '\n' in token or '\r' in token:
        raise ValueError('token')
    op = opener or urllib.request.build_opener(NoRedirect).open
    page = ''
    seen = set()
    total = 0
    for _ in range(10):
        params = {'pageSize': 100, 'fields': 'accessBindings(name),nextPageToken'}
        if page:
            params['pageToken'] = page
        url = ('https://analyticsadmin.googleapis.com/v1alpha/' + prop + '/accessBindings?'
               + urllib.parse.urlencode(params))
        req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + token,
                                                   'Accept': 'application/json'}, method='GET')
        try:
            with op(req, timeout=20) as response:
                raw = response.read(MAX_RESPONSE + 1)
            if len(raw) > MAX_RESPONSE:
                raise ValueError('too large')
            body = json.loads(raw, object_pairs_hook=_unique_object)
            if not isinstance(body, dict) or set(body) - {'accessBindings', 'nextPageToken'}:
                raise ValueError('invalid response')
            bindings = body.get('accessBindings', [])
            if (not isinstance(bindings, list) or len(bindings) > 100
                    or any(not _valid_binding(binding, prop) for binding in bindings)):
                raise ValueError('invalid bindings')
            total += len(bindings)
            page = body.get('nextPageToken', '')
            if not isinstance(page, str) or len(page) > 4096:
                raise ValueError('invalid pagination')
            if not page:
                return 'property_list_accessible', total
            if page in seen:
                raise ValueError('pagination')
            seen.add(page)
        except urllib.error.HTTPError as error:
            status = {401: 'unauthorized', 403: 'denied_scope_or_role',
                      404: 'not_found_or_hidden', 429: 'rate_limited'}.get(error.code, 'http_other')
            error.close()
            return status, None
    raise ValueError('pagination limit')


def main():
    if (os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388'):
        return 1
    def creds(prefix):
        return [os.environ.pop(prefix + key, '') for key in ('CLIENT_ID', 'CLIENT_SECRET', 'REFRESH_TOKEN')]
    try:
        result, count = probe(creds('SCM_GA4_'), creds('SCM_GA4_USERS_'))
        n = '; bindings=' + str(count) if type(count) is int else ''
        print('::notice title=GA4 user management::status=' + result + n
              + '; property_only; identities_not_output; writes=0; account_level_unverified')
        return 0 if result in ('not_configured', 'property_list_accessible') else 1
    except Exception:
        print('::error title=GA4 user management::identity_or_read_failed; writes=0', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
