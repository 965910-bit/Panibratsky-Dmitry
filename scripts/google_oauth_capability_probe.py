#!/usr/bin/env python3
"""Classify existing Google credentials without exposing them or changing settings.

This is an opt-in, branch-only GitHub Actions diagnostic. It refreshes existing
OAuth grants once, keeps tokens and API responses in memory, and issues bounded
GETs only to known Google APIs for the explicitly targeted project/property.
No provider response, credential, account ID, user list, token or event data is
printed or persisted. An OAuth token issue is not a settings change.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

from analytics_ga4_wif_read import (
    NoRedirect, ProbeError as ContextError, check_config,
    PROPERTY, SERVICE_ACCOUNT, PROVIDER,
)

TOKEN_URL = 'https://oauth2.googleapis.com/token'
SCOPES_PREFIX = 'https://www.googleapis.com/auth/'
PROJECT = 'my-portfolio-analytics-d36ff'
PROJECT_NUMBER = '321281212756'
SITE = 'sc-domain:scm-news.ru'
POOL = PROVIDER.rsplit('/providers/', 1)[0]
TOKEN_PATTERN = re.compile(r'[A-Za-z0-9._~+/=-]{8,8192}\Z')
ACCOUNT_PATTERN = re.compile(r'accounts/[1-9][0-9]{0,19}\Z')
MAX_BODY = 1024 * 1024
MAX_OAUTH_BODY = 32768
MAX_PAGES = 10
SETS = (
    ('ga4', 'SCM_GA4_'),
    ('ga4_users', 'SCM_GA4_USERS_'),
    ('ga4_reports', 'SCM_GA4_REPORT_'),
    ('bigquery', 'SCM_BQ_READ_'),
    ('tag_manager', 'SCM_GTM_'),
)
ACCEPTED_OAUTH_ERRORS = frozenset({
    'invalid_grant', 'invalid_client', 'unauthorized_client', 'invalid_request', 'access_denied',
})
HTTP_RESULTS = frozenset({
    'http_400', 'http_401', 'http_403', 'http_404', 'http_429', 'http_5xx', 'http_other',
    'network_or_unconfirmed', 'invalid_response', 'invalid_token',
})
RESULT_VALUES = {
    'oauth': HTTP_RESULTS | ACCEPTED_OAUTH_ERRORS | {'ok', 'not_configured'},
    'cloud_scope': {'yes', 'no', 'unknown'},
    'ga4_read_scope': {'yes', 'no', 'unknown'},
    'ga4_users_scope': {'yes', 'no', 'unknown'},
    'gsc_scope': {'yes', 'no', 'unknown'},
    'ga4_property': HTTP_RESULTS | {
        'account_parent_confirmed', 'account_confirmed_for_subproperty', 'property_parent_only',
    },
    'gsc': HTTP_RESULTS | {'owner', 'full_user', 'restricted_user', 'unverified_user'},
    'cloud_project': HTTP_RESULTS | {'confirmed', 'invalid_or_inactive'},
    'wif_pool': HTTP_RESULTS | {'active', 'inactive', 'invalid_target'},
    'wif_provider': HTTP_RESULTS | {'active', 'inactive', 'invalid_target'},
    'ga4_property_binding': HTTP_RESULTS | {
        'invalid_parent', 'direct_admin', 'direct_admin_restricted', 'direct_admin_unknown_roles',
        'direct_other_role', 'target_not_directly_listed', 'duplicate_target',
        'pagination_error', 'pagination_limit',
    },
    'ga4_account_binding': HTTP_RESULTS | {
        'invalid_parent', 'direct_admin', 'direct_admin_restricted', 'direct_admin_unknown_roles',
        'direct_other_role', 'target_not_directly_listed', 'duplicate_target',
        'pagination_error', 'pagination_limit', 'account_parent_unconfirmed',
    },
}


class ProbeFailure(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _json(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate field')
            result[key] = value
        return result
    try:
        data = json.loads(raw, object_pairs_hook=unique)
    except (ValueError, UnicodeError, RecursionError, TypeError):
        raise ProbeFailure('invalid_response') from None
    if not isinstance(data, dict):
        raise ProbeFailure('invalid_response')
    return data


def _valid_credential(value):
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= 8192
            and '\n' not in value and '\r' not in value)


def _http_code(code):
    if code in (400, 401, 403, 404, 429):
        return 'http_' + str(code)
    return 'http_5xx' if isinstance(code, int) and 500 <= code < 600 else 'http_other'


def refresh(values, *, opener=None):
    """Return (fixed status, token in memory, granted scopes or None)."""
    if len(values) != 3 or not all(_valid_credential(v) for v in values):
        return 'not_configured', None, None
    body = urllib.parse.urlencode({
        'client_id': values[0], 'client_secret': values[1], 'refresh_token': values[2],
        'grant_type': 'refresh_token',
    }).encode('ascii')
    request = urllib.request.Request(TOKEN_URL, data=body, method='POST', headers={
        'Accept': 'application/json', 'Content-Type': 'application/x-www-form-urlencoded',
    })
    open_request = opener or urllib.request.build_opener(NoRedirect).open
    try:
        with open_request(request, timeout=20) as response:
            raw = response.read(MAX_OAUTH_BODY + 1)
    except urllib.error.HTTPError as error:
        try:
            raw = error.read(MAX_OAUTH_BODY + 1)
            data = _json(raw) if len(raw) <= MAX_OAUTH_BODY else {}
            code = data.get('error')
        except (ProbeFailure, OSError):
            code = None
        finally:
            error.close()
        return (code if isinstance(code, str) and code in ACCEPTED_OAUTH_ERRORS
                else _http_code(error.code)), None, None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return 'network_or_unconfirmed', None, None
    try:
        if not isinstance(raw, bytes) or len(raw) > MAX_OAUTH_BODY:
            raise ProbeFailure('invalid_response')
        payload = _json(raw)
        token = payload.get('access_token')
        if not isinstance(token, str) or not TOKEN_PATTERN.fullmatch(token):
            raise ProbeFailure('invalid_response')
        scope = payload.get('scope')
        if scope is None:
            return 'ok', token, None
        if not isinstance(scope, str) or len(scope) > 16384 or any(ord(c) < 32 for c in scope):
            raise ProbeFailure('invalid_response')
        scopes = frozenset(scope.split())
        if len(scopes) > 100 or any(len(s) > 2048 for s in scopes):
            raise ProbeFailure('invalid_response')
        return 'ok', token, scopes
    except ProbeFailure:
        return 'invalid_response', None, None


def has_scope(scopes, *suffixes):
    if scopes is None:
        return None
    return any(SCOPES_PREFIX + suffix in scopes for suffix in suffixes)


def scope_flag(scopes, *suffixes):
    value = has_scope(scopes, *suffixes)
    return 'unknown' if value is None else ('yes' if value else 'no')


def _get(url, token, *, opener=None):
    """Bounded GET to URLs constructed internally; never follows redirects."""
    if not isinstance(token, str) or not TOKEN_PATTERN.fullmatch(token):
        raise ProbeFailure('invalid_token')
    request = urllib.request.Request(url, method='GET', headers={
        'Authorization': 'Bearer ' + token, 'Accept': 'application/json',
    })
    open_request = opener or urllib.request.build_opener(NoRedirect).open
    try:
        with open_request(request, timeout=20) as response:
            raw = response.read(MAX_BODY + 1)
    except urllib.error.HTTPError as error:
        code = _http_code(error.code)
        error.close()
        raise ProbeFailure(code) from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise ProbeFailure('network_or_unconfirmed') from None
    if not isinstance(raw, bytes) or len(raw) > MAX_BODY:
        raise ProbeFailure('invalid_response')
    return _json(raw)


def property_parent(token, *, fetch=_get):
    url = 'https://analyticsadmin.googleapis.com/v1beta/' + PROPERTY + '?fields=name,parent,account'
    try:
        data = fetch(url, token)
    except ProbeFailure as error:
        return error.code, None
    if data.get('name') != PROPERTY:
        return 'invalid_response', None
    parent = data.get('parent')
    account = data.get('account', '')
    if not isinstance(parent, str) or not isinstance(account, str):
        return 'invalid_response', None
    if account and not ACCOUNT_PATTERN.fullmatch(account):
        return 'invalid_response', None
    if ACCOUNT_PATTERN.fullmatch(parent):
        if account and account != parent:
            return 'invalid_response', None
        return 'account_parent_confirmed', parent
    if re.fullmatch(r'properties/[1-9][0-9]{0,19}', parent):
        if account:
            return 'account_confirmed_for_subproperty', account
        return 'property_parent_only', None
    return 'invalid_response', None


def access_bindings(token, parent, *, fetch=_get):
    """Return fixed classification for direct target bindings, not identities."""
    if parent != PROPERTY and not ACCOUNT_PATTERN.fullmatch(parent):
        return 'invalid_parent'
    page = ''
    seen = set()
    matches = 0
    target_roles = set()
    for _ in range(MAX_PAGES):
        params = {'pageSize': 100, 'fields': 'accessBindings(user,roles),nextPageToken'}
        if page:
            params['pageToken'] = page
        url = ('https://analyticsadmin.googleapis.com/v1alpha/' + parent + '/accessBindings?'
               + urllib.parse.urlencode(params))
        try:
            body = fetch(url, token)
        except ProbeFailure as error:
            return error.code
        if set(body) - {'accessBindings', 'nextPageToken'}:
            return 'invalid_response'
        bindings = body.get('accessBindings', [])
        if not isinstance(bindings, list) or len(bindings) > 100:
            return 'invalid_response'
        for binding in bindings:
            if not isinstance(binding, dict) or set(binding) - {'user', 'roles'}:
                return 'invalid_response'
            user, roles = binding.get('user'), binding.get('roles', [])
            if not isinstance(user, str) or not isinstance(roles, list) or any(
                    not isinstance(role, str) for role in roles):
                return 'invalid_response'
            if user.lower() == SERVICE_ACCOUNT.lower():
                matches += 1
                target_roles.update(roles)
        page = body.get('nextPageToken', '')
        if (not isinstance(page, str) or len(page) > 4096
                or any(ord(char) < 32 or ord(char) == 127 for char in page)):
            return 'invalid_response'
        if not page:
            if matches > 1:
                return 'duplicate_target'
            if matches == 0:
                return 'target_not_directly_listed'
            if 'predefinedRoles/admin' not in target_roles:
                return 'direct_other_role'
            known_roles = {'predefinedRoles/viewer', 'predefinedRoles/analyst',
                           'predefinedRoles/editor', 'predefinedRoles/admin',
                           'predefinedRoles/no-cost-data', 'predefinedRoles/no-revenue-data'}
            restrictions = {'predefinedRoles/no-cost-data', 'predefinedRoles/no-revenue-data'}
            if target_roles & restrictions:
                return 'direct_admin_restricted'
            if target_roles - known_roles:
                return 'direct_admin_unknown_roles'
            return 'direct_admin'
        if page in seen:
            return 'pagination_error'
        seen.add(page)
    return 'pagination_limit'


def gsc_role(token, *, fetch=_get):
    url = ('https://www.googleapis.com/webmasters/v3/sites/'
           + urllib.parse.quote(SITE, safe='') + '?fields=siteUrl,permissionLevel')
    try:
        body = fetch(url, token)
    except ProbeFailure as error:
        return error.code
    if body.get('siteUrl') != SITE:
        return 'invalid_response'
    return {
        'siteOwner': 'owner', 'siteFullUser': 'full_user',
        'siteRestrictedUser': 'restricted_user', 'siteUnverifiedUser': 'unverified_user',
    }.get(body.get('permissionLevel'), 'invalid_response')


def cloud_project(token, *, fetch=_get):
    url = ('https://cloudresourcemanager.googleapis.com/v1/projects/' + PROJECT
           + '?fields=projectId,projectNumber,lifecycleState')
    try:
        body = fetch(url, token)
    except ProbeFailure as error:
        return error.code
    return ('confirmed' if body.get('projectId') == PROJECT
            and str(body.get('projectNumber', '')) == PROJECT_NUMBER
            and body.get('lifecycleState') == 'ACTIVE' else 'invalid_or_inactive')


def cloud_resource(token, name, *, fetch=_get):
    if name not in (POOL, PROVIDER):
        return 'invalid_target'
    url = 'https://iam.googleapis.com/v1/' + name + '?fields=name,state,disabled'
    try:
        body = fetch(url, token)
    except ProbeFailure as error:
        return error.code
    disabled = body.get('disabled', False)
    if body.get('name') != name or type(disabled) is not bool or not isinstance(body.get('state'), str):
        return 'invalid_response'
    return 'active' if body['state'] == 'ACTIVE' and not disabled else 'inactive'


def diagnose(env, *, refresh_grant=refresh, fetch=_get):
    """Inspect only known credential sets and target resources; return fixed labels."""
    results = []
    usable = []
    for label, prefix in SETS:
        values = tuple(env.pop(prefix + name, '') for name in ('CLIENT_ID', 'CLIENT_SECRET', 'REFRESH_TOKEN'))
        status, token, scopes = refresh_grant(values)
        if status != 'ok':
            results.append((label, {'oauth': status}))
            continue
        row = {
            'oauth': 'ok',
            'cloud_scope': scope_flag(scopes, 'cloud-platform', 'cloud-platform.read-only', 'iam'),
            'ga4_read_scope': scope_flag(scopes, 'analytics.readonly', 'analytics.edit'),
            'ga4_users_scope': scope_flag(scopes, 'analytics.manage.users.readonly', 'analytics.manage.users'),
            'gsc_scope': scope_flag(scopes, 'webmasters.readonly', 'webmasters'),
        }
        results.append((label, row))
        usable.append((label, row, token, scopes))

    parents = set()
    for _label, row, token, scopes in usable:
        # An omitted scope response is not evidence of a missing permission.
        # In that case only the same bounded, read-only requests are attempted.
        if has_scope(scopes, 'analytics.readonly', 'analytics.edit') is not False:
            status, parent = property_parent(token, fetch=fetch)
            row['ga4_property'] = status
            if parent:
                parents.add(parent)
        if has_scope(scopes, 'webmasters.readonly', 'webmasters') is not False:
            row['gsc'] = gsc_role(token, fetch=fetch)
        if has_scope(scopes, 'cloud-platform', 'cloud-platform.read-only') is not False:
            row['cloud_project'] = cloud_project(token, fetch=fetch)
        if has_scope(scopes, 'cloud-platform', 'iam') is not False:
            row['wif_pool'] = cloud_resource(token, POOL, fetch=fetch)
            if row['wif_pool'] == 'active':
                row['wif_provider'] = cloud_resource(token, PROVIDER, fetch=fetch)

    for _label, row, token, scopes in usable:
        if has_scope(scopes, 'analytics.manage.users.readonly', 'analytics.manage.users') is not False:
            row['ga4_property_binding'] = access_bindings(token, PROPERTY, fetch=fetch)
            row['ga4_account_binding'] = (access_bindings(token, next(iter(parents)), fetch=fetch)
                                         if len(parents) == 1 else 'account_parent_unconfirmed')
    return results


def _validate_results(results):
    """Fail closed before output if anything is not a predefined category."""
    if not isinstance(results, list) or len(results) != len(SETS):
        raise ProbeFailure('invalid_results')
    if [item[0] for item in results] != [label for label, _prefix in SETS]:
        raise ProbeFailure('invalid_results')
    for _label, row in results:
        if not isinstance(row, dict) or 'oauth' not in row:
            raise ProbeFailure('invalid_results')
        if any(key not in RESULT_VALUES or not isinstance(value, str)
               or value not in RESULT_VALUES[key] for key, value in row.items()):
            raise ProbeFailure('invalid_results')


def main(env=None):
    env = os.environ if env is None else env
    try:
        check_config(env, branch_probe=True)
        if env.get('GOOGLE_EXISTING_CREDENTIALS_PROBE') != 'true' or env.get('GITHUB_RUN_ATTEMPT') != '1':
            raise ContextError('context_rejected', 'config')
        results = diagnose(env)
        _validate_results(results)
        for label, row in results:
            # A second explicit allowlist prevents accidental provider-data output.
            print('::notice title=Existing Google OAuth::credential=' + label + '; '
                  + '; '.join(key + '=' + value for key, value in row.items())
                  + '; settings_writes=0; no_user_data_logged')
        return 0
    except Exception:
        # Never print exception text, network responses, credentials or tokens.
        print('::error title=Existing Google OAuth::probe_unconfirmed; settings_writes=0', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
