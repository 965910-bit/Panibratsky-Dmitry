#!/usr/bin/env python3
"""Classify Yandex sample health without creating or closing GitHub issues.

The daily private monitor consumes this pure classifier. Previously created
issues are left untouched: unknown, missing or stale data must not close them.
"""
import datetime
import sys


def classify_health(sm, site, *, today=None):
    if not isinstance(sm, dict) or not isinstance(site, dict):
        raise ValueError('invalid results')
    sitemap_status = site.get('ERRORS_IN_SITEMAPS')
    description_status = site.get('DOCUMENTS_MISSING_DESCRIPTION')
    allowed = ('PRESENT', 'ABSENT', 'UNDEFINED', 'UNKNOWN_STATE', 'NOT_REPORTED')
    if sitemap_status not in allowed or description_status not in allowed:
        raise ValueError('invalid diagnostics')
    if sm.get('state') not in ('found', 'not_found_in_first_page'):
        raise ValueError('invalid sitemap state')
    found = sm['state'] == 'found'
    count = sm.get('errors') if found else None
    if found and (type(count) is not int or count < 0):
        raise ValueError('invalid sitemap result')
    try:
        access_date = datetime.date.fromisoformat(sm.get('access_date', ''))
        date_known = access_date <= (today or datetime.datetime.now(datetime.timezone.utc).date())
    except (TypeError, ValueError):
        date_known = False
    if sitemap_status == 'PRESENT' or (found and count > 0):
        sitemap_outcome = 'attention'
    elif sitemap_status == 'ABSENT' and found and count == 0 and date_known:
        sitemap_outcome = 'no_reported_error'
    else:
        sitemap_outcome = 'unknown'
    description_outcome = {'PRESENT': 'attention', 'ABSENT': 'no_reported_error'}.get(description_status, 'unknown')
    return sitemap_outcome, description_outcome


def main():
    print('GitHub issue updates are disabled; use the approved private Yandex monitor.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
