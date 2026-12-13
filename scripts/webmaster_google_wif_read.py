#!/usr/bin/env python3
"""Check one Search Console property via a restricted GitHub WIF workflow.

The caller supplies a short-lived token in memory. This diagnostic reads the
fixed domain property; after a 403/404 it also classifies a bounded sites.list
and the fixed URL-prefix property. It never registers a property, modifies
owners or sitemaps, sends a report, or prints provider responses or credentials.
The main workflow requires a protected ref; a separate legacy branch mode must
also be pinned in Cloud. OIDC and service-account restrictions remain mandatory.
"""
import os
import re
import sys
from urllib.parse import quote, urlencode

from analytics_ga4_wif_read import ProbeError, TOKEN, check_config
from webmaster_readonly import DOMAIN_PROPERTY, GOOGLE_API, SITE, SnapshotError, request_json

URL = GOOGLE_API + '/sites/' + quote(DOMAIN_PROPERTY, safe='')
PREFIX_URL = GOOGLE_API + '/sites/' + quote(SITE, safe='')
LIST_URL = GOOGLE_API + '/sites?' + urlencode({'fields': 'siteEntry(siteUrl,permissionLevel)'})
PERMISSIONS = frozenset({'siteOwner', 'siteFullUser', 'siteRestrictedUser', 'siteUnverifiedUser'})
ERROR_CODES = frozenset({'context_rejected', 'invalid_token', 'token_rejected',
                         'http_403', 'http_404', 'rate_limited', 'upstream_error',
                         'source_unavailable_or_invalid', 'invalid_response',
                         'invalid_or_wrong_property', 'invalid_permission'})
LIST_RESULTS = PERMISSIONS | frozenset({'absent', 'not_checked'})
DIAGNOSTIC_RESULTS = ERROR_CODES | PERMISSIONS | frozenset({'ok', 'not_checked'})
MAX_SITES = 5000


class GscProbeError(Exception):
    """An allowlisted classification, without account or response data."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _failure_category(error):
    text = str(error)
    fixed = {
        'HTTP 401': 'token_rejected',
        # A status alone does not establish why the property is unavailable.
        'HTTP 403': 'http_403',
        'HTTP 404': 'http_404',
        'HTTP 429': 'rate_limited',
    }
    if re.fullmatch(r'HTTP 5[0-9]{2}', text):
        return 'upstream_error'
    return fixed.get(text, 'source_unavailable_or_invalid')


def _property_permission(token, url, expected_site, *, request):
    try:
        payload = request(url, token, 'Bearer')
    except SnapshotError as error:
        raise GscProbeError(_failure_category(error)) from None
    if not isinstance(payload, dict) or payload.get('siteUrl') != expected_site:
        raise GscProbeError('invalid_or_wrong_property')
    permission = payload.get('permissionLevel')
    if not isinstance(permission, str) or permission not in PERMISSIONS:
        raise GscProbeError('invalid_permission')
    return permission


def verify(token, *, request=request_json):
    """Read the exact domain property; return only a documented permission."""
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        raise GscProbeError('invalid_token')
    return _property_permission(token, URL, DOMAIN_PROPERTY, request=request)


def listed_permissions(payload):
    """Classify only the two fixed properties; never return unrelated sites."""
    if not isinstance(payload, dict):
        raise GscProbeError('invalid_response')
    entries = payload.get('siteEntry', [])
    if not isinstance(entries, list) or len(entries) > MAX_SITES:
        raise GscProbeError('invalid_response')
    found = {DOMAIN_PROPERTY: 'absent', SITE: 'absent'}
    for item in entries:
        if not isinstance(item, dict):
            raise GscProbeError('invalid_response')
        name = item.get('siteUrl')
        if not isinstance(name, str) or len(name) > 2048:
            raise GscProbeError('invalid_response')
        if name in found:
            permission = item.get('permissionLevel')
            if (found[name] != 'absent' or not isinstance(permission, str)
                    or permission not in PERMISSIONS):
                raise GscProbeError('invalid_response')
            found[name] = permission
    return found[DOMAIN_PROPERTY], found[SITE]


def diagnose(token, *, request=request_json):
    """After a denied domain GET, make at most two additional read-only GETs."""
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        raise GscProbeError('invalid_token')
    domain_list = prefix_list = 'not_checked'
    try:
        domain_list, prefix_list = listed_permissions(request(LIST_URL, token, 'Bearer'))
        list_status = 'ok'
    except SnapshotError as error:
        list_status = _failure_category(error)
    except GscProbeError as error:
        list_status = error.code if error.code in ERROR_CODES else 'invalid_response'
    prefix_status = 'not_checked'
    if list_status not in {'token_rejected', 'rate_limited', 'upstream_error'}:
        try:
            prefix_status = _property_permission(token, PREFIX_URL, SITE, request=request)
        except GscProbeError as error:
            prefix_status = error.code if error.code in ERROR_CODES else 'invalid_response'
    return list_status, domain_list, prefix_list, prefix_status


def _valid_diagnostics(result):
    return (isinstance(result, tuple) and len(result) == 4
            and result[0] in DIAGNOSTIC_RESULTS and result[1] in LIST_RESULTS
            and result[2] in LIST_RESULTS and result[3] in DIAGNOSTIC_RESULTS)


def main(argv=None, env=None):
    args = list(sys.argv[1:] if argv is None else argv)
    environ = os.environ if env is None else env
    # Remove the token even if context validation fails; never print its value.
    token = environ.pop('GSC_WIF_ACCESS_TOKEN', '')
    try:
        if args not in (['--branch-check'], ['--main-check']):
            raise GscProbeError('context_rejected')
        check_config(environ, branch_probe=(args == ['--branch-check']))
        permission = verify(token)
        if not isinstance(permission, str) or permission not in PERMISSIONS:
            raise GscProbeError('invalid_permission')
        if permission != 'siteOwner':
            print('::warning title=Search Console WIF readiness::'
                  'property_confirmed=true; permission=' + permission + '; google_writes=0', file=sys.stderr)
            return 1
        print('::notice title=Search Console WIF readiness::'
              'property_confirmed=true; permission=siteOwner; google_writes=0')
        return 0
    except ProbeError:
        print('::error title=Search Console WIF readiness::status=context_rejected; google_writes=0', file=sys.stderr)
    except GscProbeError as error:
        code = error.code if isinstance(error.code, str) and error.code in ERROR_CODES else 'source_unconfirmed'
        if code in {'http_403', 'http_404'}:
            try:
                details = diagnose(token)
                if not _valid_diagnostics(details):
                    raise ValueError('invalid diagnostics')
                list_status, domain_list, prefix_list, prefix_get = details
                print('::notice title=Search Console WIF details::'
                      'domain_get=' + code + '; sites_list=' + list_status
                      + '; domain_list=' + domain_list + '; prefix_list=' + prefix_list
                      + '; prefix_get=' + prefix_get + '; google_writes=0')
            except Exception:
                print('::warning title=Search Console WIF details::'
                      'status=unconfirmed; google_writes=0', file=sys.stderr)
        print('::error title=Search Console WIF readiness::status=' + code + '; google_writes=0', file=sys.stderr)
    except Exception:
        # Do not log arbitrary exception text: it may contain response data.
        print('::error title=Search Console WIF readiness::status=source_unconfirmed; google_writes=0', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
