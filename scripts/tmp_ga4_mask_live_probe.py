#!/usr/bin/env python3
"""One-off, single-page check of the production GA4 users response mask.

This bypasses the GA4-admin identity lookup using a historically observed
property. It does not establish its present relationship to the site. Only
binding resource names and a pagination marker are requested; they are
validated in memory by the production probe and never printed or saved.
"""
import os
import sys
import urllib.parse
import urllib.request

import analytics_ga4_users_probe
from google_report_readiness import _valid_credential, refresh_classified
from webmaster_readonly import NoRedirect

REPOSITORY_ID = '1102759388'
REF = 'refs/heads/arena/7898143a-panibratsky-dmitry'
PROPERTY = 'properties/531336422'
PATH = '/v1alpha/' + PROPERTY + '/accessBindings'
OAUTH = frozenset({
    'ok', 'invalid_configuration', 'invalid_grant', 'invalid_client',
    'unauthorized_client', 'access_denied', 'invalid_request', 'http_400',
    'http_401', 'http_403', 'http_404', 'http_429', 'http_5xx', 'http_other',
    'network_or_unconfirmed', 'invalid_response', 'unconfirmed',
})
READ = frozenset({
    'not_checked', 'complete_first_page', 'continuation_blocked',
    'unauthorized', 'denied_scope_or_role', 'not_found_or_hidden',
    'rate_limited', 'http_other', 'invalid_or_unconfirmed',
})
NAMES = frozenset({'present', 'none_on_page', 'unconfirmed'})


class MorePages(Exception):
    """Stop before a second page can be sent over the network."""


def _fixed(value, choices, default):
    return value if isinstance(value, str) and value in choices else default


def check(credentials, *, refresh=refresh_classified, api_open=None):
    """Return fixed status flags only; use at most one resource request."""
    try:
        status, token = refresh(credentials)
    except Exception:
        return 'unconfirmed', 'not_checked', 'unconfirmed'
    status = _fixed(status, OAUTH, 'unconfirmed')
    if status != 'ok':
        return status, 'not_checked', 'unconfirmed'
    if not _valid_credential(token):
        return 'invalid_response', 'not_checked', 'unconfirmed'

    open_request = api_open or urllib.request.build_opener(NoRedirect).open
    calls = 0

    def one_page(req, timeout):
        nonlocal calls
        if calls:
            raise MorePages()
        calls += 1
        url = urllib.parse.urlsplit(req.full_url)
        if (req.get_method() != 'GET' or url.scheme != 'https'
                or url.netloc != 'analyticsadmin.googleapis.com' or url.path != PATH
                or url.fragment or urllib.parse.parse_qs(url.query, keep_blank_values=True) != {
                    'pageSize': ['100'], 'fields': ['accessBindings(name),nextPageToken']}):
            raise ValueError('unexpected request')
        return open_request(req, timeout=timeout)

    try:
        # The injected identity is a historical constant, not proof of a site
        # match. Reuse the production request, response parser and validation.
        result, count = analytics_ga4_users_probe.probe(
            (), credentials,
            find=lambda *_args, **_kwargs: {'property': PROPERTY, 'domain_matches': True},
            refresh=lambda *_args: token, opener=one_page)
    except MorePages:
        return 'ok', 'continuation_blocked', 'unconfirmed'
    except Exception:
        return 'ok', 'invalid_or_unconfirmed', 'unconfirmed'
    if result == 'property_list_accessible' and type(count) is int and 0 <= count <= 100:
        return 'ok', 'complete_first_page', 'present' if count else 'none_on_page'
    return 'ok', _fixed(result, READ - {'complete_first_page', 'continuation_blocked'},
                        'invalid_or_unconfirmed'), 'unconfirmed'


def main(env=None):
    env = os.environ if env is None else env
    if (env.get('GITHUB_REPOSITORY_ID') != REPOSITORY_ID
            or env.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or env.get('GITHUB_RUN_ATTEMPT') != '1' or env.get('GITHUB_REF') != REF):
        print('GA4 mask check blocked.', file=sys.stderr)
        return 1
    credentials = tuple(env.pop('SCM_GA4_USERS_' + key, '') for key in
                        ('CLIENT_ID', 'CLIENT_SECRET', 'REFRESH_TOKEN'))
    try:
        oauth, read, names = check(credentials)
    except Exception:
        oauth, read, names = 'unconfirmed', 'invalid_or_unconfirmed', 'unconfirmed'
    oauth = _fixed(oauth, OAUTH, 'unconfirmed')
    read = _fixed(read, READ, 'invalid_or_unconfirmed')
    names = _fixed(names, NAMES, 'unconfirmed')
    print('::notice title=GA4 first-page mask check::oauth=' + oauth + '; first_page=' + read
          + '; binding_names=' + names + '; max_pages=1; site_link_unverified'
          + '; no_emails_or_roles_requested; no_user_changes; no_messages')
    return 0 if oauth == 'ok' and read in ('complete_first_page', 'continuation_blocked') else 1


if __name__ == '__main__':
    raise SystemExit(main())
