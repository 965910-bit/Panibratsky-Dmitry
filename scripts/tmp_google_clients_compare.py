"""Temporary categories only; no values, token exchanges, messages, or changes."""
import hmac
import os
import re

CLIENTS = {
    'search_console_report_staged': 'SCM_GSC_REPORT_CLIENT_ID',
    'ga4_admin': 'SCM_GA4_CLIENT_ID',
    'ga4_report': 'SCM_GA4_REPORT_CLIENT_ID',
    'ga4_users': 'SCM_GA4_USERS_CLIENT_ID',
    'bigquery': 'SCM_BQ_READ_CLIENT_ID',
    'tag_manager': 'SCM_GTM_CLIENT_ID',
}
PATTERN = re.compile(r'(\d{6,20})-[A-Za-z0-9_-]+\.apps\.googleusercontent\.com\Z')

def classify(base, candidate):
    if not candidate:
        return 'unavailable'
    b, c = PATTERN.fullmatch(base), PATTERN.fullmatch(candidate)
    if not b or not c:
        return 'format_unconfirmed'
    if hmac.compare_digest(base, candidate):
        return 'same_client'
    if hmac.compare_digest(b.group(1), c.group(1)):
        return 'different_client_same_project_number'
    return 'different_project_number'

def main():
    base = os.environ.pop('SCM_WM_GOOGLE_CLIENT_ID', '')
    for label, name in CLIENTS.items():
        candidate = os.environ.pop(name, '')
        try:
            state = classify(base, candidate)
        except Exception:
            state = 'comparison_unconfirmed'
        print(f'::notice title=OAuth client relationship::{label}={state}')
    print('::notice title=Safety::Fixed categories only; no Google requests; no configuration changes')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
