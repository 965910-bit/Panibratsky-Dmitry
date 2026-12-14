#!/usr/bin/env python3
"""Classify protected-PR policy blockers without changing GitHub.

Manual, non-main diagnostic only. It uses the publication app's already
repository-scoped token to read repository and ruleset state through fixed
``gh api`` endpoints. It never creates a token beyond the workflow's app-token
step, creates or merges a PR, changes a ruleset, or prints response data.
"""
import os
import re
import sys

from publication_pr import fetch_policy_state, policy_findings

REPOSITORY_ID = '1102759388'
REPOSITORY_OWNER_ID = '243865161'
REPOSITORY_OWNER = '965910-bit'


def valid_context(env):
    repository = env.get('GITHUB_REPOSITORY', '')
    token = env.get('GH_TOKEN', '')
    ref = env.get('GITHUB_REF', '')
    return (
        env.get('GITHUB_EVENT_NAME') == 'workflow_dispatch'
        and env.get('GITHUB_REPOSITORY_ID') == REPOSITORY_ID
        and env.get('GITHUB_REPOSITORY_OWNER_ID') == REPOSITORY_OWNER_ID
        and isinstance(repository, str)
        and re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository) is not None
        and repository.split('/', 1)[0].lower() == REPOSITORY_OWNER
        and isinstance(ref, str)
        and ref.startswith('refs/heads/')
        and ref != 'refs/heads/main'
        and isinstance(token, str)
        and bool(token)
        and '\n' not in token
        and '\r' not in token
    )


def main(*, env=None, fetch=fetch_policy_state):
    env = os.environ if env is None else env
    if not valid_context(env):
        print('::error title=HH publication policy::diagnostic_blocked; writes=0', file=sys.stderr)
        return 1
    try:
        repo, rules, details = fetch(env['GITHUB_REPOSITORY'])
        # The publication path enforces `validate` in code before merging;
        # the ruleset is only required to force the PR path without bypass.
        findings = policy_findings(repo, rules, details, require_status_check=False)
        if any(not isinstance(code, str) or not re.fullmatch(r'[a-z0-9_]+', code) for code in findings):
            raise ValueError('Invalid policy finding')
        blockers = ','.join(findings) if findings else 'none'
        ready = not findings
        stream = sys.stdout if ready else sys.stderr
        label = 'notice' if ready else 'error'
        print(f'::{label} title=HH publication policy::policy_ready={str(ready).lower()}; '
              f'blockers={blockers}; candidate_rulesets={len(details)}; writes=0', file=stream)
        return 0 if ready else 1
    except Exception:
        # Fixed output only: no token, app key, API response or exception text.
        print('::error title=HH publication policy::diagnostic_unconfirmed; writes=0', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
