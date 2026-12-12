#!/usr/bin/env python3
"""Read the target GA4 account and direct service-account role through WIF.

This branch-only diagnostic sends bounded GET requests, holds access bindings
only in memory, and outputs fixed classifications rather than account IDs,
users, tokens, or Google responses. It never changes Analytics or Cloud. A
confirmed direct account role is not proof of every effective permission or
of the absence of inherited or property-level data restrictions.
"""
import os
import re
import sys
import urllib.parse

import analytics_ga4_wif_read as identity
import google_oauth_capability_probe as read

PROPERTY_RESULTS = read.HTTP_RESULTS | {
    'account_parent_confirmed', 'account_confirmed_for_subproperty', 'property_parent_only',
}
ACCOUNT_RESULTS = read.HTTP_RESULTS | {'not_checked', 'invalid_parent', 'confirmed', 'deleted'}
PROPERTIES_RESULTS = read.HTTP_RESULTS | {
    'not_checked', 'invalid_parent', 'target_listed', 'target_not_listed',
    'pagination_error', 'pagination_limit',
}
BINDING_RESULTS = read.RESULT_VALUES['ga4_account_binding'] | {'not_checked'}
CONFIRMED_PARENTS = frozenset({'account_parent_confirmed', 'account_confirmed_for_subproperty'})
PROPERTY_NAME = re.compile(r'properties/[1-9][0-9]{0,19}\Z')


def account_read(token, account, *, fetch=read._get):
    """Get only identity and deletion status for a validated account name."""
    if not isinstance(token, str) or not identity.TOKEN.fullmatch(token):
        return 'invalid_token'
    if not isinstance(account, str) or not read.ACCOUNT_PATTERN.fullmatch(account):
        return 'invalid_parent'
    url = 'https://analyticsadmin.googleapis.com/v1beta/' + account + '?fields=name,deleted'
    try:
        body = fetch(url, token)
    except read.ProbeFailure as error:
        return error.code
    if not isinstance(body, dict) or set(body) - {'name', 'deleted'} or body.get('name') != account:
        return 'invalid_response'
    deleted = body.get('deleted', False)
    if type(deleted) is not bool:
        return 'invalid_response'
    return 'deleted' if deleted else 'confirmed'


def properties_read(token, account, *, fetch=read._get):
    """List accessible descendants, without claiming that inaccessible ones do not exist."""
    if not isinstance(token, str) or not identity.TOKEN.fullmatch(token):
        return 'invalid_token'
    if not isinstance(account, str) or not read.ACCOUNT_PATTERN.fullmatch(account):
        return 'invalid_parent'
    page = ''
    pages = set()
    properties = set()
    for _ in range(read.MAX_PAGES):
        params = {'filter': 'ancestor:' + account, 'pageSize': 100,
                  'fields': 'properties(name),nextPageToken'}
        if page:
            params['pageToken'] = page
        url = 'https://analyticsadmin.googleapis.com/v1beta/properties?' + urllib.parse.urlencode(params)
        try:
            body = fetch(url, token)
        except read.ProbeFailure as error:
            return error.code
        if not isinstance(body, dict) or set(body) - {'properties', 'nextPageToken'}:
            return 'invalid_response'
        rows = body.get('properties', [])
        page = body.get('nextPageToken', '')
        if (not isinstance(rows, list) or len(rows) > 100 or not isinstance(page, str)
                or len(page) > 4096 or any(ord(ch) < 32 or ord(ch) == 127 for ch in page)):
            return 'invalid_response'
        for row in rows:
            if not isinstance(row, dict) or set(row) != {'name'}:
                return 'invalid_response'
            name = row['name']
            if not isinstance(name, str) or not PROPERTY_NAME.fullmatch(name) or name in properties:
                return 'invalid_response'
            properties.add(name)
        if not page:
            return 'target_listed' if identity.PROPERTY in properties else 'target_not_listed'
        if page in pages:
            return 'pagination_error'
        pages.add(page)
    return 'pagination_limit'


def verify(token, *, fetch=read._get):
    """Return fixed states; never return account names, bindings or API bodies."""
    if not isinstance(token, str) or not identity.TOKEN.fullmatch(token):
        return 'invalid_token', 'not_checked', 'not_checked', 'not_checked'
    prop, account = read.property_parent(token, fetch=fetch)
    if prop not in CONFIRMED_PARENTS:
        return prop, 'not_checked', 'not_checked', 'not_checked'
    if not isinstance(account, str) or not read.ACCOUNT_PATTERN.fullmatch(account):
        return 'invalid_response', 'not_checked', 'not_checked', 'not_checked'
    account_status = account_read(token, account, fetch=fetch)
    if account_status != 'confirmed':
        return prop, account_status, 'not_checked', 'not_checked'
    properties = properties_read(token, account, fetch=fetch)
    binding = read.access_bindings(token, account, fetch=fetch)
    return prop, account_status, properties, binding


def _valid_result(result):
    return (isinstance(result, tuple) and len(result) == 4
            and all(isinstance(value, str) for value in result)
            and result[0] in PROPERTY_RESULTS and result[1] in ACCOUNT_RESULTS
            and result[2] in PROPERTIES_RESULTS and result[3] in BINDING_RESULTS)


def main(argv=None, env=None):
    args = list(sys.argv[1:] if argv is None else argv)
    environ = os.environ if env is None else env
    # Remove it even when the dispatch context is rejected.
    token = environ.pop('GA4_ACCOUNT_WIF_ACCESS_TOKEN', '')
    try:
        if args != ['--branch-check'] or environ.get('GITHUB_RUN_ATTEMPT') != '1':
            raise identity.ProbeError('context_rejected', 'config')
        identity.check_config(environ, branch_probe=True)
        result = verify(token)
        if not _valid_result(result):
            raise ValueError('invalid classifications')
        prop, account, properties, binding = result
        details = ('property=' + prop + '; account_read=' + account
                   + '; accessible_properties=' + properties + '; account_direct_binding=' + binding
                   + '; effective_restrictions_not_fully_verified=true; ga4_writes=0')
        if (prop in CONFIRMED_PARENTS and account == 'confirmed' and properties == 'target_listed'
                and binding == 'direct_admin'):
            print('::notice title=GA4 WIF account readiness::' + details)
            return 0
        print('::warning title=GA4 WIF account readiness::' + details, file=sys.stderr)
    except Exception:
        # Do not leak provider output, exception text, tokens or identities.
        print('::error title=GA4 WIF account readiness::'
              'status=unconfirmed; ga4_writes=0', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
