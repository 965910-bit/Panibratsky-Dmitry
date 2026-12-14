#!/usr/bin/env python3
"""Select only tightly constrained Dependabot updates and ask GitHub to merge.

Runs from trusted main, never checks out or executes pull-request code. The
active no-bypass ruleset forces the pull-request path; because it has no
required status check, this script itself verifies GitHub Actions' `validate`
succeeded for the exact head before merging. Failures are not bypassed. Only
one review-free, patch-level playwright-core update can be merged per execution.
"""
import base64
import copy
import json
import os
import re
import subprocess
import sys

from publication_pr import api, api_list, policy, validate_check_state

DEP = 'playwright-core'
FILES = {'package.json', 'package-lock.json'}
VERSION = re.compile(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)\Z')


def allowed_change(base_package, new_package, base_lock, new_lock):
    """Reject all changes except an exact patch upgrade of one dev dependency."""
    before = base_package.get('devDependencies', {}).get(DEP)
    after = new_package.get('devDependencies', {}).get(DEP)
    a, b = VERSION.fullmatch(before or ''), VERSION.fullmatch(after or '')
    if not a or not b:
        return False
    old, new = tuple(map(int, a.groups())), tuple(map(int, b.groups()))
    if old[:2] != new[:2] or new[2] <= old[2]:
        return False
    old_package, next_package = copy.deepcopy(base_package), copy.deepcopy(new_package)
    del old_package['devDependencies'][DEP]
    del next_package['devDependencies'][DEP]
    if old_package != next_package:
        return False
    old_lock, next_lock = copy.deepcopy(base_lock), copy.deepcopy(new_lock)
    try:
        old_root = old_lock['packages']['']['devDependencies'].pop(DEP)
        new_root = next_lock['packages']['']['devDependencies'].pop(DEP)
        old_entry = old_lock['packages'].pop('node_modules/' + DEP)
        new_entry = next_lock['packages'].pop('node_modules/' + DEP)
    except (KeyError, TypeError):
        return False
    if old_root != before or new_root != after or old_lock != next_lock:
        return False
    expected_url = f'https://registry.npmjs.org/playwright-core/-/playwright-core-{after}.tgz'
    if not (old_entry.get('version') == before and old_entry.get('dev') is True
            and new_entry.get('version') == after and new_entry.get('dev') is True
            and new_entry.get('resolved') == expected_url and isinstance(new_entry.get('integrity'), str)
            and new_entry['integrity'].startswith('sha512-')):
        return False
    # A patch may change only the version, tarball URL and integrity. A new
    # install hook, dependency or engine requirement always needs human review.
    for entry in (old_entry, new_entry):
        for key in ('version', 'resolved', 'integrity'):
            entry.pop(key, None)
    return old_entry == new_entry


def read_json_at(repo, path, sha):
    content = api(f'repos/{repo}/contents/{path}?ref={sha}')
    if content.get('encoding') != 'base64' or content.get('type') != 'file':
        raise ValueError('Unexpected GitHub content response')
    raw = base64.b64decode(content['content'], validate=False)
    if len(raw) > 3 * 1024 * 1024:
        raise ValueError('Dependency file too large')
    return json.loads(raw)


def eligible(repo, pr):
    head = pr.get('head') or {}
    base = pr.get('base') or {}
    if (pr.get('state') != 'open' or pr.get('draft') is not False
            or pr.get('user', {}).get('login') != 'dependabot[bot]'
            or base.get('ref') != 'main' or head.get('repo', {}).get('full_name') != repo
            or pr.get('mergeable') is not True or pr.get('mergeable_state') != 'clean'):
        return False
    base_sha, head_sha = base.get('sha', ''), head.get('sha', '')
    if not all(re.fullmatch(r'[0-9a-f]{40}', s) for s in (base_sha, head_sha)):
        return False
    if api(f'repos/{repo}/branches/main')['commit']['sha'] != base_sha:
        return False
    files = api_list(f'repos/{repo}/pulls/{pr["number"]}/files')
    if len(files) != 2 or {item.get('filename') for item in files} != FILES:
        return False
    if any(item.get('status') != 'modified' for item in files):
        return False
    old_package = read_json_at(repo, 'package.json', base_sha)
    new_package = read_json_at(repo, 'package.json', head_sha)
    old_lock = read_json_at(repo, 'package-lock.json', base_sha)
    new_lock = read_json_at(repo, 'package-lock.json', head_sha)
    return allowed_change(old_package, new_package, old_lock, new_lock)


def bot_pull_requests(pulls):
    """Classify validated public PR metadata without trusting branch names."""
    result = []
    for item in pulls:
        author = item.get('user')
        if not isinstance(author, dict) or not isinstance(author.get('login'), str) or not author['login']:
            raise ValueError('Invalid PR author')
        if author['login'] == 'dependabot[bot]':
            result.append(item)
    return result


def main(argv=()):
    argv = list(argv)
    if argv not in ([], ['--scan']):
        print('usage: dependabot_safe_merge.py [--scan]', file=sys.stderr)
        return 2
    try:
        repo = os.environ['GITHUB_REPOSITORY']
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo) or not os.environ.get('GH_TOKEN'):
            raise ValueError('Missing repository or GitHub token')
        # A read-only scan happens before an app token is requested. No policy
        # check or write is needed when there is no eligible patch.
        pulls = bot_pull_requests(api_list(f'repos/{repo}/pulls?state=open'))
        if argv == ['--scan']:
            with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
                output.write('has_candidate=' + ('true' if pulls else 'false') + '\n')
            print('Open Dependabot PRs detected.' if pulls else 'No open Dependabot PRs; no app token requested.')
            return 0
        for item in pulls:
            number = item.get('number')
            if type(number) is not int or number <= 0:
                raise ValueError('Invalid PR number')
            pr = api(f'repos/{repo}/pulls/{number}')
            if not eligible(repo, pr):
                continue
            head = pr['head']['sha']
            policy(repo, require_status_check=False)
            current = api(f'repos/{repo}/pulls/{number}')
            if current.get('number') != number:
                raise ValueError('PR identity changed')
            if (current.get('head') or {}).get('sha') != head or not eligible(repo, current):
                print(f'Candidate PR #{number} changed or lost checks; no merge attempted.')
                return 0
            # Recheck policy immediately before asking GitHub; the ruleset
            # forces the PR path, and `validate` is verified here in code.
            policy(repo, require_status_check=False)
            if validate_check_state(repo, head) != 'success':
                print(f'Candidate PR #{number} has no successful validate check; no merge attempted.')
                return 0
            # Explicit PR number and head match. GitHub still enforces all branch rules.
            subprocess.run(['gh', 'pr', 'merge', str(number), '--merge', '--match-head-commit', head,
                            '--repo', repo], check=True)
            print(f'GitHub merged eligible Dependabot PR #{number}.')
            return 0
        print('No eligible Dependabot patch PRs; policy not checked and no merge attempted.')
        return 0
    except (KeyError, ValueError, TypeError, AttributeError, OSError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        print(f'Dependabot reconciliation failed: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
