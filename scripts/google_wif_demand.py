#!/usr/bin/env python3
"""Collect bounded Search Console query data for an approved private report.

This entry point is deliberately limited to the protected WIF workflow. It only
uses the fixed domain property and a short-lived read-only access token; it does
not submit URLs or sitemaps and never logs query rows, tokens or provider errors.
The caller must discard the private files after reporting.
"""
import os
import re
import sys

import analytics_ga4_wif_read as wif
import demand_exports
import telegram_report
import webmaster_google_queries as queries
import webmaster_google_wif_read as gsc
from webmaster_readonly import DOMAIN_PROPERTY


SCHEDULE_CRON = '0 0 * * 0'


class DemandError(Exception):
    """A fixed failure without private content."""


def check_context(env):
    """Only an explicit manual run or the selected weekly schedule is valid."""
    repo = env.get('GITHUB_REPOSITORY', '')
    if not isinstance(repo, str) or not wif.REPO_PATTERN.fullmatch(repo):
        raise DemandError('context_rejected')
    expected = {
        'GITHUB_ACTIONS': 'true',
        'GITHUB_REF': 'refs/heads/main',
        'GITHUB_REF_PROTECTED': 'true',
        'GITHUB_REPOSITORY_ID': wif.REPOSITORY_ID,
        'GITHUB_REPOSITORY_OWNER_ID': wif.OWNER_ID,
        'GITHUB_WORKFLOW_REF': repo + '/' + wif.MAIN_WORKFLOW + '@refs/heads/main',
        'GITHUB_RUN_ATTEMPT': '1',
        'SCM_WIF_DEMAND_EVENT_NAME': '',
    }
    if any(env.get(name) != value for name, value in expected.items()):
        raise DemandError('context_rejected')
    event = env.get('GITHUB_EVENT_NAME')
    if event == 'workflow_dispatch':
        if (env.get('SCM_WIF_DEMAND_OPERATION') != 'gsc_demand_report'
                or env.get('SCM_WIF_DEMAND_APPLY') != 'true'):
            raise DemandError('context_rejected')
    elif event == 'schedule':
        if (env.get('SCM_WIF_DEMAND_SCHEDULE_CRON') != SCHEDULE_CRON
                or env.get('SCM_WIF_SCHEDULES_ENABLED') != 'true'):
            raise DemandError('context_rejected')
    else:
        raise DemandError('context_rejected')
    sha = env.get('GITHUB_SHA', '')
    if (not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{40}', sha)
            or env.get('SCM_WIF_WORKFLOW_SHA') != sha):
        raise DemandError('context_rejected')
    if env.get('SCM_DEMAND_REPORTS_OWNER_CONFIRMED', '') not in ('', 'true'):
        raise DemandError('recipient_not_approved')


def collect(token, *, preflight=telegram_report.preflight_demand,
            verify=gsc.verify, fetch=queries.fetch_with_token, csv_write=queries.write,
            export_write=demand_exports.write, output=None):
    """Check the approved recipient and fixed property before reading rows."""
    preflight()
    if not isinstance(token, str) or not wif.TOKEN.fullmatch(token):
        raise DemandError('invalid_token')
    if verify(token) != 'siteOwner':
        raise DemandError('identity_unconfirmed')
    rows, metadata = fetch(token, DOMAIN_PROPERTY)
    path = queries.OUT if output is None else output
    csv_write(rows, path)
    export_write(path, 'google', rows, metadata)


def main(argv=None, env=None):
    args = list(sys.argv[1:] if argv is None else argv)
    environ = os.environ if env is None else env
    token = environ.pop('GSC_DEMAND_WIF_ACCESS_TOKEN', '')
    try:
        if args not in (['--check-config'], ['--collect-google']):
            raise DemandError('invalid_arguments')
        check_context(environ)
        if args == ['--check-config']:
            print('::notice title=Private WIF demand report::context_ok; google_requests=0; telegram_writes=0')
            return 0
        collect(token)
        print('::notice title=Private WIF demand report::google_read_confirmed; google_writes=0; indexing_requests=0')
        return 0
    except Exception:
        # Never print query text, account identifiers, tokens, or provider errors.
        print('::error title=Private WIF demand report::unavailable; google_writes=0; indexing_requests=0',
              file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
