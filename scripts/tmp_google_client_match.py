#!/usr/bin/env python3
"""Compare existing client IDs and client secrets in memory; never call Google."""
import hmac
import os
import sys

REPOSITORY_ID = '1102759388'
BRANCH = 'refs/heads/arena/7898143a-panibratsky-dmitry'
TARGETS = (('search_console', 'SCM_WM_GOOGLE_'), ('ga4_admin', 'SCM_GA4_'),
           ('ga4_reports', 'SCM_GA4_REPORT_'))
SOURCES = (('ga4_users', 'SCM_GA4_USERS_'), ('bigquery', 'SCM_BQ_READ_'),
           ('gtm', 'SCM_GTM_'))


def valid(value):
    return isinstance(value, str) and 0 < len(value) <= 8192 and '\n' not in value and '\r' not in value


def equal(left, right):
    return hmac.compare_digest(left.encode('utf-8'), right.encode('utf-8'))


def classify(env, target, source):
    tid, tsecret = (env.get(target + suffix, '') for suffix in ('CLIENT_ID', 'CLIENT_SECRET'))
    sid, ssecret = (env.get(source + suffix, '') for suffix in ('CLIENT_ID', 'CLIENT_SECRET'))
    if not all(map(valid, (tid, tsecret, sid, ssecret))):
        return 'unavailable'
    try:
        if not equal(tid, sid):
            return 'different_client'
        return 'same_client_secret' if equal(tsecret, ssecret) else 'different_client_secret'
    except (TypeError, UnicodeError):
        return 'unconfirmed'


def main(env=None):
    env = os.environ if env is None else env
    if (env.get('GITHUB_REPOSITORY_ID') != REPOSITORY_ID
            or env.get('GITHUB_REF') != BRANCH
            or env.get('GITHUB_EVENT_NAME') != 'push'
            or env.get('GITHUB_RUN_ATTEMPT') != '1'):
        print('Client match check blocked.', file=sys.stderr)
        return 1
    allowed = {'unavailable', 'different_client', 'same_client_secret', 'different_client_secret', 'unconfirmed'}
    for target_label, target in TARGETS:
        results = []
        for source_label, source in SOURCES:
            try:
                status = classify(env, target, source)
            except Exception:
                status = 'unconfirmed'
            if not isinstance(status, str) or status not in allowed:
                status = 'unconfirmed'
            results.append(source_label + '=' + status)
        print('::notice title=Existing client match::target=' + target_label + '; '
              + '; '.join(results) + '; no_google_requests; no_values_logged; no_secret_changes')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
