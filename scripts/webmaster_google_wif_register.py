#!/usr/bin/env python3
"""Conditionally register one already-owned domain for the WIF service account.

This explicit, branch-only workflow is NOT a general Search Console writer.
It checks the current Search Console list, independently verifies ownership via
Site Verification, checks the list again, and issues at most one fixed PUT to
sites.add per dispatch. It sends no owner-update, sitemap, report, DNS, or GA4
requests; no tokens, identities, provider responses, or private sites are logged.
A failed or uncertain PUT is never retried. Read-back is skipped on explicit
quota or authentication rejection.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

from analytics_ga4_wif_read import ProbeError, SERVICE_ACCOUNT, TOKEN, check_config
from webmaster_google_wif_read import (
    GscProbeError, LIST_URL, MAX_SITES, PERMISSIONS, URL, listed_permissions,
)
from webmaster_readonly import DOMAIN_PROPERTY, NoRedirect, _unique_object, SnapshotError

VERIFY_URL = ('https://www.googleapis.com/siteVerification/v1/webResource?'
              + urllib.parse.urlencode({'fields': 'items(site(type,identifier),owners)'}))
DOMAIN = 'scm-news.ru'
MAX_BODY = 2 * 1024 * 1024
MAX_OWNERS = 1000
ROUTES = {
    'sites_list': ('GET', LIST_URL),
    'verification_list': ('GET', VERIFY_URL),
    'add_domain': ('PUT', URL),
    'get_domain': ('GET', URL),
}
ERRORS = frozenset({'invalid_token', 'invalid_stage', 'invalid_response', 'http_400',
                    'http_401', 'http_403', 'http_404', 'http_409', 'rate_limited',
                    'upstream_error', 'http_other', 'network_unconfirmed'})
PERMISSION_RESULTS = PERMISSIONS | ERRORS | frozenset({'absent', 'not_checked'})
VERIFICATION_RESULTS = ERRORS | frozenset({'owner_confirmed', 'not_confirmed', 'not_checked'})
WRITE_RESULTS = ERRORS | frozenset({'accepted', 'not_attempted'})
AFTER_ATTEMPT = frozenset({'owner_confirmed_after_attempt', 'owner_unconfirmed_after_attempt'})
STATUSES = frozenset({'already_owner', 'already_listed', 'site_list_unavailable',
                      'ownership_unconfirmed'}) | AFTER_ATTEMPT


class RegisterError(Exception):
    """An allowlisted classification; never contains provider response data."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _error_code(code):
    fixed = {400: 'http_400', 401: 'http_401', 403: 'http_403', 404: 'http_404',
             409: 'http_409', 429: 'rate_limited'}
    if type(code) is int and 500 <= code <= 599:
        return 'upstream_error'
    return fixed.get(code, 'http_other')


def request(stage, token, *, opener=None):
    """Call one of four fixed routes; only add_domain is a PUT, with no body."""
    if not isinstance(stage, str) or stage not in ROUTES:
        raise RegisterError('invalid_stage')
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        raise RegisterError('invalid_token')
    method, url = ROUTES[stage]
    req = urllib.request.Request(url, method=method, headers={
        'Authorization': 'Bearer ' + token,
        'Accept': 'application/json',
    })
    try:
        open_request = opener or urllib.request.build_opener(NoRedirect).open
        with open_request(req, timeout=20) as response:
            raw = response.read(MAX_BODY + 1)
    except urllib.error.HTTPError as error:
        code = _error_code(error.code)
        error.close()  # Do not read or log Google error bodies.
        raise RegisterError(code) from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise RegisterError('network_unconfirmed') from None
    if not isinstance(raw, bytes) or len(raw) > MAX_BODY:
        raise RegisterError('invalid_response')
    if stage == 'add_domain':
        # sites.add documents an empty successful response. An unexpected body
        # leaves the outcome uncertain and must not trigger another PUT.
        if raw.strip():
            raise RegisterError('invalid_response')
        return None
    try:
        data = json.loads(raw, object_pairs_hook=_unique_object)
    except (ValueError, UnicodeError, RecursionError, SnapshotError):
        raise RegisterError('invalid_response') from None
    if not isinstance(data, dict):
        raise RegisterError('invalid_response')
    return data


def verified_owner(payload):
    """Confirm the fixed service account owns the exact domain; reveal no owners."""
    if not isinstance(payload, dict):
        raise RegisterError('invalid_response')
    items = payload.get('items', [])
    if not isinstance(items, list) or len(items) > MAX_SITES:
        raise RegisterError('invalid_response')
    matches = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get('site'), dict):
            raise RegisterError('invalid_response')
        site = item['site']
        if site.get('type') != 'INET_DOMAIN' or site.get('identifier') != DOMAIN:
            continue
        owners = item.get('owners', [])
        if (not isinstance(owners, list) or len(owners) > MAX_OWNERS
                or any(not isinstance(owner, str) or len(owner) > 320 for owner in owners)):
            raise RegisterError('invalid_response')
        matches.append(any(owner.lower() == SERVICE_ACCOUNT.lower() for owner in owners))
    if len(matches) > 1:
        raise RegisterError('invalid_response')
    return len(matches) == 1 and matches[0]


def _known_error(error):
    code = getattr(error, 'code', None)
    return code if isinstance(code, str) and code in ERRORS else 'invalid_response'


def _domain_listing(token, *, send):
    try:
        domain, _prefix = listed_permissions(send('sites_list', token))
        return domain
    except (RegisterError, GscProbeError) as error:
        raise RegisterError(_known_error(error)) from None


def _current_permission(token, *, send):
    try:
        data = send('get_domain', token)
        if not isinstance(data, dict) or data.get('siteUrl') != DOMAIN_PROPERTY:
            raise RegisterError('invalid_response')
        value = data.get('permissionLevel')
        if not isinstance(value, str) or value not in PERMISSIONS:
            raise RegisterError('invalid_response')
        return value
    except RegisterError as error:
        return _known_error(error)


def register(token, verification_token, *, send=request):
    """Use separate scope tokens and return fixed classifications, never raw data."""
    if (not isinstance(token, str) or not TOKEN.fullmatch(token)
            or not isinstance(verification_token, str) or not TOKEN.fullmatch(verification_token)):
        raise RegisterError('invalid_token')
    try:
        domain = _domain_listing(token, send=send)
    except RegisterError as error:
        return 'site_list_unavailable', _known_error(error), 'not_checked', 'not_attempted', 0
    if domain != 'absent':
        status = 'already_owner' if domain == 'siteOwner' else 'already_listed'
        return status, domain, 'not_checked', 'not_attempted', 0
    try:
        owner = verified_owner(send('verification_list', verification_token))
    except RegisterError as error:
        return 'ownership_unconfirmed', 'absent', _known_error(error), 'not_attempted', 0
    if not owner:
        return 'ownership_unconfirmed', 'absent', 'not_confirmed', 'not_attempted', 0
    # Re-read before the write in case another actor added the domain meanwhile.
    try:
        domain = _domain_listing(token, send=send)
    except RegisterError as error:
        return 'site_list_unavailable', _known_error(error), 'owner_confirmed', 'not_attempted', 0
    if domain != 'absent':
        status = 'already_owner' if domain == 'siteOwner' else 'already_listed'
        return status, domain, 'owner_confirmed', 'not_attempted', 0
    try:
        send('add_domain', token)  # A single fixed PUT; never retry automatically.
        write = 'accepted'
    except RegisterError as error:
        write = _known_error(error)
    # Reconcile a potentially successful/uncertain PUT through a read only.
    # Avoid further traffic on an explicit auth or quota rejection.
    permission = ('not_checked' if write in {'http_401', 'rate_limited'}
                  else _current_permission(token, send=send))
    # A successful read-back confirms the resulting access, not necessarily
    # that this PUT caused it (another actor could have changed the property).
    status = 'owner_confirmed_after_attempt' if permission == 'siteOwner' else 'owner_unconfirmed_after_attempt'
    return status, permission, 'owner_confirmed', write, 1


def _valid_result(result):
    if (not isinstance(result, tuple) or len(result) != 5
            or not all(isinstance(value, str) for value in result[:4])
            or result[0] not in STATUSES or result[1] not in PERMISSION_RESULTS
            or result[2] not in VERIFICATION_RESULTS or result[3] not in WRITE_RESULTS
            or type(result[4]) is not int or result[4] not in (0, 1)):
        return False
    status, permission, verification, write, attempts = result
    if attempts == 0:
        if write != 'not_attempted' or status in AFTER_ATTEMPT:
            return False
    elif (write == 'not_attempted' or verification != 'owner_confirmed'
          or status not in AFTER_ATTEMPT):
        return False
    if status == 'already_owner':
        return permission == 'siteOwner' and verification in {'not_checked', 'owner_confirmed'}
    if status == 'already_listed':
        return permission in PERMISSIONS - {'siteOwner'} and verification in {'not_checked', 'owner_confirmed'}
    if status == 'site_list_unavailable':
        return permission in ERRORS and verification in {'not_checked', 'owner_confirmed'}
    if status == 'ownership_unconfirmed':
        return permission == 'absent' and verification in ERRORS | {'not_confirmed'}
    if status == 'owner_confirmed_after_attempt':
        return permission == 'siteOwner'
    possible_unconfirmed = (PERMISSIONS - {'siteOwner'}) | ERRORS | {'not_checked'}
    return status == 'owner_unconfirmed_after_attempt' and permission in possible_unconfirmed


def main(argv=None, env=None):
    args = list(sys.argv[1:] if argv is None else argv)
    environ = os.environ if env is None else env
    token = environ.pop('GSC_REGISTER_WIF_ACCESS_TOKEN', '')
    verification_token = environ.pop('SITE_VERIFICATION_WIF_ACCESS_TOKEN', '')
    authorized = environ.pop('SCM_GSC_REGISTER_DOMAIN', '')
    confirmed = environ.pop('SCM_GSC_REGISTER_CONFIRM', '')
    try:
        if (args != ['--branch-register'] or authorized != 'true'
                or confirmed != DOMAIN_PROPERTY or environ.get('GITHUB_RUN_ATTEMPT') != '1'):
            raise ProbeError('context_rejected', 'config')
        check_config(environ, branch_probe=True)
        result = register(token, verification_token)
        if not _valid_result(result):
            raise ValueError('invalid result')
        status, permission, verification, write, attempts = result
        details = ('status=' + status + '; domain_permission=' + permission
                   + '; verification=' + verification + '; write_result=' + write
                   + '; gsc_write_attempts=' + str(attempts) + '; owner_update_requests=0')
        if status in {'already_owner', 'owner_confirmed_after_attempt'} and permission == 'siteOwner':
            print('::notice title=Search Console WIF registration::' + details)
            return 0
        print('::warning title=Search Console WIF registration::' + details, file=sys.stderr)
    except ProbeError:
        print('::error title=Search Console WIF registration::'
              'status=context_rejected; gsc_write_attempts=0; owner_update_requests=0', file=sys.stderr)
    except Exception:
        # An unexpected exception may have followed a PUT. Do not claim zero
        # attempts or retry, and never print exception text or provider data.
        print('::error title=Search Console WIF registration::'
              'status=unconfirmed; write_outcome=unknown; owner_update_requests=0', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
