#!/usr/bin/env python3
"""Temporary, fixed-category checks of existing OAuth refreshes; no API reads.

The four groups already exist. A successful refresh issues an in-memory access
 token only. Never emit, save, or transmit it anywhere other than Google.
"""
import os
import sys

from google_report_readiness import refresh_classified

REPOSITORY_ID = '1102759388'
BRANCH = 'refs/heads/arena/7898143a-panibratsky-dmitry'
GROUPS = (
    ('ga4_admin', 'SCM_GA4_'),
    ('ga4_reports', 'SCM_GA4_REPORT_'),
    ('ga4_users', 'SCM_GA4_USERS_'),
    ('bigquery', 'SCM_BQ_READ_'),
)
ALLOWED = {
    'ok', 'invalid_configuration', 'invalid_grant', 'invalid_client',
    'unauthorized_client', 'access_denied', 'invalid_request', 'http_400',
    'http_401', 'http_403', 'http_404', 'http_429', 'http_5xx', 'http_other',
    'network_or_unconfirmed', 'invalid_response',
}


def classify(env, *, refresh=refresh_classified):
    statuses = {}
    for label, prefix in GROUPS:
        credentials = tuple(env.get(prefix + suffix, '') for suffix in
                            ('CLIENT_ID', 'CLIENT_SECRET', 'REFRESH_TOKEN'))
        try:
            status, access_token = refresh(credentials)
            # The temporary access token is not used for any resource request.
            del access_token
        except Exception:
            status = 'unconfirmed'
        statuses[label] = status if isinstance(status, str) and status in ALLOWED else 'unconfirmed'
    return statuses


def main(env=None):
    env = os.environ if env is None else env
    if (env.get('GITHUB_REPOSITORY_ID') != REPOSITORY_ID
            or env.get('GITHUB_REF') != BRANCH
            or env.get('GITHUB_EVENT_NAME') != 'push'
            or env.get('GITHUB_RUN_ATTEMPT') != '1'):
        print('Existing Google OAuth check blocked.', file=sys.stderr)
        return 1
    statuses = classify(env)
    message = '; '.join(label + '=' + statuses[label] for label, _ in GROUPS)
    print('::notice title=Existing Google OAuth::' + message
          + '; no_resource_requests; no_secret_changes; no_messages')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
