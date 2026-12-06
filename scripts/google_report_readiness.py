#!/usr/bin/env python3
"""Diagnose Google report access with fixed categories, never messages or files.

A manual main-branch run checks the existing approved Telegram destination
before reading Google data. It refreshes either the existing OAuth token or the
separately staged report-only credential set, retrieves the site list in memory
and filters it to this site, checks its domain property, and requests at most one
query row. It never prints or persists credentials, access tokens, provider
responses, other properties, query text or metrics. The Google requests are
read-only apart from OAuth token issue.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

import telegram_report
import webmaster_google_diagnostic
import webmaster_google_queries
from google_report_credentials import LEGACY_SECRET_NAMES, diagnostic_credentials
from webmaster_after_deploy import GOOGLE_TOKEN_URL
from webmaster_readonly import DOMAIN_PROPERTY, GOOGLE_API, SITE, request_json

REPOSITORY_ID = '1102759388'
MAX_OAUTH_BODY = 16384
MAX_CREDENTIAL_LENGTH = 8192
CREDENTIAL_NAMES = LEGACY_SECRET_NAMES


def _valid_credential(value):
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= MAX_CREDENTIAL_LENGTH
            and '\r' not in value and '\n' not in value)


def _http_category(code):
    if code in (400, 401, 403, 404, 429):
        return 'http_' + str(code)
    if type(code) is int and 500 <= code <= 599:
        return 'http_5xx'
    return 'http_other'


def refresh_classified(creds, *, opener=None):
    """Issue one OAuth refresh; return only a fixed status and in-memory token."""
    if len(creds) != 3 or not all(_valid_credential(value) for value in creds):
        return 'invalid_configuration', None
    body = urllib.parse.urlencode({'client_id': creds[0], 'client_secret': creds[1],
                                   'refresh_token': creds[2], 'grant_type': 'refresh_token'}).encode()
    request = urllib.request.Request(GOOGLE_TOKEN_URL, data=body, method='POST', headers={
        'Accept': 'application/json', 'Content-Type': 'application/x-www-form-urlencoded'})
    open_request = opener or urllib.request.build_opener(telegram_report.NoRedirect).open
    try:
        with open_request(request, timeout=20) as response:
            raw = response.read(MAX_OAUTH_BODY + 1)
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(MAX_OAUTH_BODY + 1)
            payload = json.loads(raw) if len(raw) <= MAX_OAUTH_BODY else None
            error = payload.get('error') if isinstance(payload, dict) else None
        except Exception:
            error = None
        finally:
            exc.close()
        allowed = {'invalid_grant', 'invalid_client', 'unauthorized_client', 'access_denied', 'invalid_request'}
        return (error if isinstance(error, str) and error in allowed else _http_category(exc.code)), None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return 'network_or_unconfirmed', None
    try:
        if len(raw) > MAX_OAUTH_BODY:
            return 'invalid_response', None
        payload = json.loads(raw)
        token = payload.get('access_token') if isinstance(payload, dict) else None
        if not _valid_credential(token):
            return 'invalid_response', None
        return 'ok', token
    except (ValueError, TypeError, UnicodeError):
        return 'invalid_response', None


def _request_failure(exc):
    # request_json itself emits only fixed HTTP/status categories, but do not
    # copy any other exception text into a public workflow log.
    fixed = {f'HTTP {code}': f'http_{code}' for code in (400, 401, 403, 404, 429)}
    text = str(exc)
    if re.fullmatch(r'HTTP 5[0-9]{2}', text):
        return 'http_5xx'
    return fixed.get(text, 'unavailable_or_invalid')


def diagnose(env, *, preflight=telegram_report.preflight_demand,
             refresh=refresh_classified, request=request_json, today=None):
    state = {'recipient': 'blocked', 'credential_source': 'not_checked',
             'client_id': 'not_checked', 'client_secret': 'not_checked',
             'refresh_token': 'not_checked', 'oauth': 'not_checked', 'sites': 'not_checked',
             'domain_property': 'not_checked', 'identity': 'not_checked', 'sitemaps': 'not_checked',
             'engine_domain_access': 'not_checked', 'query_sample': 'not_checked'}
    try:
        preflight(env.get('TELEGRAM_REPORT_BOT_TOKEN', ''), env.get('TELEGRAM_REPORT_CHAT_ID', ''))
    except Exception:
        return state
    state['recipient'] = 'approved_private'
    source, creds = diagnostic_credentials(env)
    state['credential_source'] = source
    if source == 'invalid_selection':
        return state
    for label, value in zip(('client_id', 'client_secret', 'refresh_token'), creds):
        state[label] = 'available' if _valid_credential(value) else 'unavailable'
    if not all(_valid_credential(value) for value in creds):
        return state
    try:
        oauth, token = refresh(creds)
    except Exception:
        state['oauth'] = 'unconfirmed'
        return state
    allowed_oauth = {'ok', 'invalid_configuration', 'invalid_grant', 'invalid_client', 'unauthorized_client',
                     'access_denied', 'invalid_request', 'http_400', 'http_401', 'http_403', 'http_404',
                     'http_429', 'http_5xx', 'http_other', 'network_or_unconfirmed', 'invalid_response'}
    state['oauth'] = oauth if isinstance(oauth, str) and oauth in allowed_oauth else 'unconfirmed'
    if state['oauth'] != 'ok' or not _valid_credential(token):
        if state['oauth'] == 'ok':
            state['oauth'] = 'invalid_response'
        return state

    sitemap_urls = {GOOGLE_API + '/sites/' + urllib.parse.quote(prop, safe='') + '/sitemaps'
                    for prop in (SITE, DOMAIN_PROPERTY)}

    def identity_request(url, access_token, scheme):
        if url == GOOGLE_API + '/sites':
            stage = 'sites'
        elif url in sitemap_urls:
            stage = 'sitemaps'
        else:
            raise ValueError('unexpected diagnostic endpoint')
        try:
            payload = request(url, access_token, scheme)
        except Exception as exc:
            state[stage] = _request_failure(exc)
            raise
        state[stage] = 'ok'
        if stage == 'sites':
            entries = payload.get('siteEntry') if isinstance(payload, dict) else None
            if isinstance(entries, list):
                state['domain_property'] = ('present' if any(isinstance(item, dict)
                                             and item.get('siteUrl') == DOMAIN_PROPERTY for item in entries)
                                            else 'absent')
            else:
                state['domain_property'] = 'unconfirmed'
        return payload

    try:
        info = webmaster_google_diagnostic.inspect(*creds, refresh=lambda *_: token, request=identity_request)
    except Exception:
        state['identity'] = ('invalid_response' if state['sites'] == 'ok' and
                             state['sitemaps'] in ('not_checked', 'ok') else 'unconfirmed')
        return state
    status = info.get('status') if isinstance(info, dict) else None
    if status != 'connected':
        state['identity'] = status if status in ('not_connected', 'property_missing', 'unverified') else 'invalid_response'
        return state
    prop_type = info.get('property_type')
    if prop_type not in ('domain', 'url_prefix'):
        state['identity'] = 'invalid_response'
        return state
    state['identity'] = 'connected_' + prop_type

    # The engine snapshot uses the domain property directly, even when the
    # demand collector prefers a URL-prefix property. Check only that first
    # fixed GET here; do not infer that its later aggregate query will work.
    domain_url = GOOGLE_API + '/sites/' + urllib.parse.quote(DOMAIN_PROPERTY, safe='')
    try:
        domain = request(domain_url, token, 'Bearer')
        permission = domain.get('permissionLevel') if isinstance(domain, dict) else None
        if not isinstance(domain, dict) or domain.get('siteUrl') != DOMAIN_PROPERTY:
            state['engine_domain_access'] = 'invalid_response'
        elif permission in ('siteOwner', 'siteFullUser', 'siteRestrictedUser'):
            state['engine_domain_access'] = 'ok'
        elif permission == 'siteUnverifiedUser':
            state['engine_domain_access'] = 'unverified'
        else:
            state['engine_domain_access'] = 'invalid_response'
    except Exception as exc:
        state['engine_domain_access'] = _request_failure(exc)

    selected = DOMAIN_PROPERTY if prop_type == 'domain' else SITE
    expected_url = GOOGLE_API + '/sites/' + urllib.parse.quote(selected, safe='') + '/searchAnalytics/query'

    def sample_request(url, access_token, scheme, body=None):
        if url != expected_url or not isinstance(body, dict):
            raise ValueError('unexpected diagnostic endpoint')
        sample = {**body, 'rowLimit': 1}
        payload = request(url, access_token, scheme, sample)
        rows = payload.get('rows', []) if isinstance(payload, dict) else None
        if isinstance(rows, list) and len(rows) > 1:
            raise webmaster_google_queries.QueriesError('sample exceeded its bound')
        return payload

    try:
        # Reuse the production parser, but request no more than one row and
        # discard the resulting phrase and metrics without logging or saving.
        webmaster_google_queries.fetch(creds, refresh=lambda *_: token,
                                       identify=lambda *_, **__: info,
                                       request=sample_request, today=today)
        state['query_sample'] = 'ok'
    except webmaster_google_queries.QueriesError:
        state['query_sample'] = 'invalid_response'
    except Exception as exc:
        state['query_sample'] = _request_failure(exc)
    return state


def main():
    if (os.environ.get('GITHUB_REPOSITORY_ID') != REPOSITORY_ID
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or os.environ.get('GITHUB_RUN_ATTEMPT') != '1'):
        print('Google report readiness blocked.', file=sys.stderr)
        return 1
    try:
        state = diagnose(os.environ)
        print('::notice title=Google report readiness::' + '; '.join(f'{k}={v}' for k, v in state.items())
              + '; max_query_rows=1; no_report_sent; no_google_writes')
        if state['query_sample'] != 'ok' or state['engine_domain_access'] != 'ok':
            print('::warning title=Google report readiness::source_unavailable_or_unconfirmed')
            return 1
        return 0
    except Exception:
        print('::error title=Google report readiness::diagnostic_unconfirmed; no_report_sent', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
