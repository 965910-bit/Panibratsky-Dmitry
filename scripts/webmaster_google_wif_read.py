#!/usr/bin/env python3
"""Check one Search Console property via the pinned, branch-only WIF probe.

The caller supplies a short-lived token in memory. This diagnostic only issues
one GET for the fixed domain property; it does not register a property, modify
owners or sitemaps, send a report, or print provider responses or credentials.
Cloud-side OIDC and service-account restrictions remain mandatory.
"""
import os
import re
import sys
from urllib.parse import quote

from analytics_ga4_wif_read import ProbeError, TOKEN, check_config
from webmaster_readonly import DOMAIN_PROPERTY, GOOGLE_API, SnapshotError, request_json

URL = GOOGLE_API + '/sites/' + quote(DOMAIN_PROPERTY, safe='')
PERMISSIONS = frozenset({'siteOwner', 'siteFullUser', 'siteRestrictedUser', 'siteUnverifiedUser'})
ERROR_CODES = frozenset({'context_rejected', 'invalid_token', 'token_rejected',
                         'property_or_api_unavailable', 'rate_limited', 'upstream_error',
                         'source_unavailable_or_invalid', 'invalid_or_wrong_property',
                         'invalid_permission'})


class GscProbeError(Exception):
    """An allowlisted classification, without account or response data."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _failure_category(error):
    text = str(error)
    fixed = {
        'HTTP 401': 'token_rejected',
        # Either response may also mean that the property is not registered for
        # this identity, or that the API is disabled; do not guess the cause.
        'HTTP 403': 'property_or_api_unavailable',
        'HTTP 404': 'property_or_api_unavailable',
        'HTTP 429': 'rate_limited',
    }
    if re.fullmatch(r'HTTP 5[0-9]{2}', text):
        return 'upstream_error'
    return fixed.get(text, 'source_unavailable_or_invalid')


def verify(token, *, request=request_json):
    """Read the exact domain property; return only a documented permission."""
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        raise GscProbeError('invalid_token')
    try:
        payload = request(URL, token, 'Bearer')
    except SnapshotError as error:
        raise GscProbeError(_failure_category(error)) from None
    if not isinstance(payload, dict) or payload.get('siteUrl') != DOMAIN_PROPERTY:
        raise GscProbeError('invalid_or_wrong_property')
    permission = payload.get('permissionLevel')
    if not isinstance(permission, str) or permission not in PERMISSIONS:
        raise GscProbeError('invalid_permission')
    return permission


def main(argv=None, env=None):
    args = list(sys.argv[1:] if argv is None else argv)
    environ = os.environ if env is None else env
    # Remove the token even if context validation fails; never print its value.
    token = environ.pop('GSC_WIF_ACCESS_TOKEN', '')
    try:
        if args != ['--branch-check']:
            raise GscProbeError('context_rejected')
        check_config(environ, branch_probe=True)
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
        print('::error title=Search Console WIF readiness::status=' + code + '; google_writes=0', file=sys.stderr)
    except Exception:
        # Do not log arbitrary exception text: it may contain response data.
        print('::error title=Search Console WIF readiness::status=source_unconfirmed; google_writes=0', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
