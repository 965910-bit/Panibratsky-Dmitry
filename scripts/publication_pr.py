#!/usr/bin/env python3
"""Prepare and submit one data-only publication PR. Never force-pushes.

Requires an independently installed, repository-scoped GitHub App token in
GH_TOKEN and an active ruleset without bypasses. Intended only for trusted
main-branch scheduled workflows, after their collection/validation steps.
Each nonempty data publication opts out of deployment-triggered indexing;
independent schedules and provider workflows are not changed.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from check_publication_candidate import (MARKER, MARKER_LIMIT, check as check_candidate,
                                         marker_suffix)
from run_summary import report
from validate_hh_publication import load_files as load_hh_files, validate as validate_hh

APP_LOGIN = 'scm-news-publication-965910[bot]'
PATHS = {
    'hh': ['data/hh_warehouse.json', 'data/hh_transport.json', 'data/hh_history.json'],
    'news': ['data/news.json', 'trends.html', 'sitemap.xml', 'rss.xml'],
    'open-data': ['data/open-logistics.json', 'data/open-logistics-archives'],
}
TITLES = {'hh': 'Еженедельное обновление аналитики hh.ru', 'news': 'Автоматическое обновление новостей', 'open-data': 'Автоматическое обновление открытых данных'}


def command(*args, capture=True):
    result = subprocess.run(args, check=True, text=True,
                            stdout=subprocess.PIPE if capture else None,
                            stderr=subprocess.PIPE if capture else None)
    return result.stdout.strip() if capture else ''


def api(endpoint, *args):
    return json.loads(command('gh', 'api', endpoint, *args))


def add_deployment_opt_out(kind, run_id, attempt):
    """Append the fixed opt-out only after a real data change is staged."""
    suffix = marker_suffix(kind, run_id, attempt)
    clean = subprocess.run(['git', 'diff', '--quiet', 'HEAD', '--', MARKER],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    path = Path(MARKER)
    if (clean.returncode != 0 or path.parent.is_symlink() or path.is_symlink()
            or not path.is_file() or path.stat().st_size + len(suffix) > MARKER_LIMIT):
        raise ValueError('Deployment opt-out marker is unavailable or modified')
    before = path.read_bytes()
    if not before or not before.endswith(b'\n'):
        raise ValueError('Invalid deployment opt-out marker')
    path.write_bytes(before + suffix)
    command('git', 'add', '--', MARKER)


def api_list(endpoint, *, max_pages=20):
    """Read bounded REST list pages without requiring newer gh --slurp support.

    A malformed response or an incomplete result at the page limit is an
    error, never an empty list or permission to publish.
    """
    if (not isinstance(endpoint, str) or not endpoint or not isinstance(max_pages, int)
            or isinstance(max_pages, bool) or not 1 <= max_pages <= 20
            or re.search(r'(?:\?|&)(?:page|per_page)=', endpoint)):
        raise ValueError('Invalid paginated endpoint')
    separator = '&' if '?' in endpoint else '?'
    result = []
    for page in range(1, max_pages + 1):
        entries = api(f'{endpoint}{separator}per_page=100&page={page}')
        if not isinstance(entries, list) or len(entries) > 100 or any(not isinstance(item, dict) for item in entries):
            raise ValueError('Invalid paginated response')
        result.extend(entries)
        if len(entries) < 100:
            return result
    raise ValueError('Paginated response exceeds the safe limit')


def validate_policy(repo, rules, details):
    if not repo.get('allow_auto_merge') or repo.get('default_branch') != 'main':
        raise ValueError('Auto-merge must be enabled and main must be the default branch')
    ids = {r.get('ruleset_id') for r in rules if r.get('ruleset_id') is not None}
    for rule_id in ids:
        d = details.get(rule_id, {})
        if (d.get('enforcement') != 'active' or d.get('current_user_can_bypass') != 'never'
                or type(d.get('bypass_count')) is not int or d['bypass_count'] != 0
                or ('bypass_actors' in d and d['bypass_actors'] != [])):
            continue
        effective = [r for r in rules if r.get('ruleset_id') == rule_id]
        pr_rules = [r.get('parameters') or {} for r in effective if r.get('type') == 'pull_request']
        # A human-review requirement would make this path non-automatic. Never bypass it.
        if not any(p.get('required_approving_review_count') == 0
                   and not p.get('require_code_owner_review')
                   and not p.get('require_last_push_approval')
                   and not p.get('required_review_thread_resolution') for p in pr_rules):
            continue
        for rule in effective:
            if rule.get('type') != 'required_status_checks':
                continue
            params = rule.get('parameters') or {}
            checks = params.get('required_status_checks') or []
            if (params.get('strict_required_status_checks_policy') is True and
                    any(c.get('context') == 'validate' and c.get('integration_id') == 15368 for c in checks)):
                return
    raise ValueError('Need an active no-bypass ruleset requiring PR and strict validate from GitHub Actions')


def policy(repository):
    repo = api('repos/' + repository)
    rules = api('repos/' + repository + '/rules/branches/main')
    ids = {r.get('ruleset_id') for r in rules if r.get('ruleset_id') is not None}
    details = {}
    query = 'query($id: ID!) { node(id: $id) { ... on RepositoryRuleset { bypassActors { totalCount } } } }'
    for i in ids:
        detail = api(f'repos/{repository}/rulesets/{i}')
        data = api('graphql', '-f', 'query=' + query, '-f', 'id=' + detail['node_id'])
        if data.get('errors'):
            raise ValueError('Unable to verify ruleset bypass count')
        detail['bypass_count'] = data['data']['node']['bypassActors']['totalCount']
        details[i] = detail
    validate_policy(repo, rules, details)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kind', required=True, choices=PATHS)
    args = parser.parse_args()
    try:
        repository = os.environ['GITHUB_REPOSITORY']
        base = os.environ['GITHUB_SHA']
        run_id = os.environ['GITHUB_RUN_ID']
        attempt = os.environ['GITHUB_RUN_ATTEMPT']
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
            raise ValueError('Invalid repository name')
        if (not re.fullmatch(r'[0-9a-f]{40}', base) or not re.fullmatch(r'[1-9][0-9]{0,19}', run_id)
                or not re.fullmatch(r'[1-9][0-9]{0,3}', attempt)):
            raise ValueError('Invalid workflow identity')
        if os.environ.get('GITHUB_REF') != 'refs/heads/main' or not os.environ.get('GH_TOKEN'):
            raise ValueError('A main-branch run and app token are required')
        if args.kind == 'hh':
            # Defense in depth: validate the exact checkout and candidate again,
            # even if a future workflow omits its pre-token validation step.
            baseline, candidate = load_hh_files(Path.cwd(), base)
            validate_hh(baseline, candidate)
        policy(repository)
        branch_info = api(f'repos/{repository}/branches/main')
        if branch_info['commit']['sha'] != base or not branch_info.get('protected'):
            raise ValueError('Main advanced or is not protected; rerun from the new base')
        if command('git', 'rev-parse', 'HEAD') != base:
            raise ValueError('Checkout does not match workflow base')
        # Each kind has at most one open publication PR; do not overwrite or force-update it.
        pulls = api_list(f'repos/{repository}/pulls?state=open')
        prefix = f'scm-publication/{args.kind}/'
        if any(p.get('head', {}).get('ref', '').startswith(prefix) for p in pulls):
            raise ValueError('An earlier publication PR is still open; resolve it before retrying')
        command('git', 'config', '--local', 'user.email', 'action@github.com')
        command('git', 'config', '--local', 'user.name', 'GitHub Action')
        command('git', 'add', '--', *PATHS[args.kind])
        result = subprocess.run(['git', 'diff', '--cached', '--quiet'])
        if result.returncode == 0:
            report('ℹ️ Публикация: изменений нет, PR не создан; автоматическое слияние и развёртывание этим запуском не проверялись.')
            return 0
        if result.returncode != 1:
            raise ValueError('Unable to inspect staged changes')
        # A data-only deployment must not independently trigger indexing or
        # drain an earlier recrawl queue. Scheduled provider jobs are unchanged.
        add_deployment_opt_out(args.kind, run_id, attempt)
        command('git', 'commit', '-m', TITLES[args.kind])
        head = command('git', 'rev-parse', 'HEAD')
        check_candidate('.', base, head, args.kind, opt_out=(run_id, attempt))
        # A fresh base is mandatory; a concurrent update must cause a safe failure.
        if api(f'repos/{repository}/branches/main')['commit']['sha'] != base:
            raise ValueError('Main advanced during generation; retry with fresh data')
        branch = prefix + run_id + '-' + attempt
        command('gh', 'auth', 'setup-git')
        command('git', 'push', 'origin', f'{head}:refs/heads/{branch}')
        pull = api(f'repos/{repository}/pulls', '-X', 'POST',
                   '-f', 'title=' + TITLES[args.kind], '-f', 'head=' + branch,
                   '-f', 'base=main', '-f', 'body=Автоматическое обновление данных. Обязательная проверка выполняется до слияния.')
        if (pull.get('user', {}).get('login') != APP_LOGIN or pull.get('head', {}).get('sha') != head
                or pull.get('base', {}).get('ref') != 'main'):
            raise ValueError('Created PR identity or head mismatch; manual review required')
        # Recheck policy before requesting auto-merge; GitHub enforces required checks.
        policy(repository)
        mutation = '''mutation($id: ID!, $head: GitObjectID!) {
          enablePullRequestAutoMerge(input:{pullRequestId:$id, expectedHeadOid:$head, mergeMethod:MERGE}) {
            pullRequest { number autoMergeRequest { enabledAt } }
          }
        }'''
        response = api('graphql', '-f', 'query=' + mutation,
                       '-f', 'id=' + pull['node_id'], '-f', 'head=' + head)
        if response.get('errors') or not response.get('data', {}).get('enablePullRequestAutoMerge', {}).get('pullRequest', {}).get('autoMergeRequest'):
            raise ValueError('Auto-merge was not enabled; manual review required')
        report('⏳ Публикация: PR создан, автослияние запрошено; проверки, слияние и развёртывание ещё не подтверждены.')
        print('Publication PR created; waiting for required GitHub checks:', pull['html_url'])
        return 0
    except (KeyError, ValueError, TypeError, AttributeError, UnicodeError, OSError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        # Never print command stderr or credentials. Failure must remain visible.
        report('❌ Публикация: выполнение прервано; создание PR или слияние не подтверждены. Проверьте журнал и открытые PR.')
        print(f'Publication PR failed: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
