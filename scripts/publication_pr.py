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
import time
from pathlib import Path

from check_publication_candidate import (MARKER, MARKER_LIMIT, check as check_candidate,
                                         marker_suffix)
from run_summary import report
from validate_hh_publication import load_files as load_hh_files, validate as validate_hh

APP_LOGIN = 'scm-news-publication-965910[bot]'
PATHS = {
    'hh': ['data/hh_warehouse.json', 'data/hh_transport.json', 'data/hh_history.json'],
    'news': ['data/news.json', 'data/news-topic-history.json', 'data/gov_news.json', 'data/ati_stats.json', 'trends.html', 'sitemap.xml', 'rss.xml'],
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


def policy_findings(repo, rules, details, *, require_status_check=True):
    """Return fixed blocker codes for the protected publication policy.

    An empty list means at least one ruleset applying to ``main`` is active,
    cannot be bypassed by the calling app or any listed actor, and requires a
    PR without human approval. With ``require_status_check`` it must also
    require strict ``validate`` from GitHub Actions; the publication path
    instead enforces that check in code before merging, because the ruleset
    intentionally has no required status check. The result contains no
    repository response data or credentials.
    """
    findings = []
    if not isinstance(repo, dict):
        return ['repository_metadata_unconfirmed']
    if repo.get('allow_auto_merge') is not True:
        findings.append('auto_merge_disabled')
    if repo.get('default_branch') != 'main':
        findings.append('default_branch_not_main')
    if (not isinstance(rules, list) or any(not isinstance(rule, dict) for rule in rules)
            or not isinstance(details, dict)):
        return sorted(set(findings + ['rules_metadata_unconfirmed']))

    rule_ids = []
    for rule in rules:
        rule_id = rule.get('ruleset_id')
        if rule_id is not None and rule_id not in rule_ids:
            rule_ids.append(rule_id)
    if not rule_ids:
        return sorted(set(findings + ['no_ruleset_applies_to_main']))

    qualified = False
    candidate_blockers = []
    for rule_id in rule_ids:
        blockers = []
        detail = details.get(rule_id)
        if not isinstance(detail, dict):
            blockers.append('ruleset_details_unconfirmed')
            detail = {}
        if detail.get('enforcement') != 'active':
            blockers.append('ruleset_not_active')
        if detail.get('current_user_can_bypass') != 'never':
            blockers.append('current_user_bypass_not_never')
        bypass_count = detail.get('bypass_count')
        if (type(bypass_count) is not int or bypass_count != 0
                or ('bypass_actors' in detail and detail['bypass_actors'] != [])):
            blockers.append('bypass_actor_present_or_unknown')

        effective = [rule for rule in rules if rule.get('ruleset_id') == rule_id]
        pr_rules = [rule.get('parameters') or {} for rule in effective
                    if rule.get('type') == 'pull_request']
        # A human-review requirement would make this path non-automatic. Never bypass it.
        if not any(isinstance(params, dict)
                   and params.get('required_approving_review_count') == 0
                   and not params.get('require_code_owner_review')
                   and not params.get('require_last_push_approval')
                   and not params.get('required_review_thread_resolution')
                   for params in pr_rules):
            blockers.append('pull_request_rule_missing_or_requires_review')

        strict_validate = False
        for rule in effective:
            if rule.get('type') != 'required_status_checks':
                continue
            params = rule.get('parameters') or {}
            if not isinstance(params, dict):
                continue
            checks = params.get('required_status_checks') or []
            if (params.get('strict_required_status_checks_policy') is True
                    and isinstance(checks, list)
                    and any(isinstance(check, dict) and check.get('context') == 'validate'
                            and check.get('integration_id') == 15368 for check in checks)):
                strict_validate = True
                break
        if require_status_check and not strict_validate:
            blockers.append('strict_validate_check_missing')

        if blockers:
            candidate_blockers.extend(blockers)
        else:
            qualified = True

    if qualified:
        return sorted(set(findings))
    return sorted(set(findings + candidate_blockers + ['no_qualifying_ruleset']))


def validate_policy(repo, rules, details, *, require_status_check=True):
    if policy_findings(repo, rules, details, require_status_check=require_status_check):
        raise ValueError('Need an active no-bypass ruleset requiring a pull request before merging')


def fetch_policy_state(repository, *, call=None):
    """Fetch only the GitHub state needed to evaluate the publication policy."""
    if call is None:
        call = api
    if not isinstance(repository, str) or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
        raise ValueError('Invalid repository name')
    repo = call('repos/' + repository)
    rules = call('repos/' + repository + '/rules/branches/main')
    if not isinstance(repo, dict) or not isinstance(rules, list):
        raise ValueError('Invalid publication policy response')
    ids = []
    for rule in rules:
        if not isinstance(rule, dict):
            raise ValueError('Invalid publication policy response')
        rule_id = rule.get('ruleset_id')
        if rule_id is not None and rule_id not in ids:
            ids.append(rule_id)
    details = {}
    query = 'query($id: ID!) { node(id: $id) { ... on RepositoryRuleset { bypassActors { totalCount } } } }'
    for rule_id in ids:
        detail = call(f'repos/{repository}/rulesets/{rule_id}')
        if not isinstance(detail, dict) or not isinstance(detail.get('node_id'), str):
            raise ValueError('Unable to verify ruleset details')
        data = call('graphql', '-f', 'query=' + query, '-f', 'id=' + detail['node_id'])
        if not isinstance(data, dict) or data.get('errors'):
            raise ValueError('Unable to verify ruleset bypass count')
        try:
            bypass_count = data['data']['node']['bypassActors']['totalCount']
        except (KeyError, TypeError):
            raise ValueError('Unable to verify ruleset bypass count') from None
        detail = dict(detail)
        detail['bypass_count'] = bypass_count
        details[rule_id] = detail
    return repo, rules, details


def policy(repository, *, require_status_check=True):
    validate_policy(*fetch_policy_state(repository), require_status_check=require_status_check)


def validate_check_state(repository, head, *, call=None):
    """Classify the GitHub Actions ``validate`` check for one exact head SHA."""
    if call is None:
        call = api
    data = call(f'repos/{repository}/commits/{head}/check-runs?per_page=100')
    if not isinstance(data, dict) or not isinstance(data.get('check_runs'), list):
        raise ValueError('Validate check status is unavailable')
    candidates = []
    for item in data['check_runs']:
        if not isinstance(item, dict):
            raise ValueError('Validate check status is unavailable')
        app = item.get('app')
        if (item.get('name') == 'validate' and isinstance(app, dict)
                and app.get('id') == 15368 and item.get('head_sha') == head):
            candidates.append(item)
    if not candidates:
        return 'waiting'
    latest = max(candidates, key=lambda item: item['id'] if type(item.get('id')) is int else -1)
    if latest.get('status') != 'completed':
        return 'waiting'
    return 'success' if latest.get('conclusion') == 'success' else 'failure'


def wait_for_validate(repository, head, *, call=None, sleep=time.sleep, timeout=1800, interval=30):
    """Wait until ``validate`` succeeds for the exact head; never merge early."""
    if call is None:
        call = api
    if timeout < 0 or interval <= 0:
        raise ValueError('Invalid validate wait configuration')
    elapsed = 0
    while True:
        state = validate_check_state(repository, head, call=call)
        if state == 'success':
            return
        if state == 'failure':
            raise ValueError('Validate check did not succeed; PR left open')
        if elapsed >= timeout:
            raise ValueError('Timed out waiting for validate; PR left open')
        sleep(interval)
        elapsed += interval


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
        policy(repository, require_status_check=False)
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
                or pull.get('base', {}).get('ref') != 'main' or type(pull.get('number')) is not int):
            raise ValueError('Created PR identity or head mismatch; manual review required')
        # The ruleset intentionally has no required status check, so this
        # trusted main-branch publisher is the merge gate: it merges only
        # after GitHub Actions' `validate` succeeds for the exact head SHA.
        wait_for_validate(repository, head)
        current = api(f'repos/{repository}/pulls/{pull["number"]}')
        if (not isinstance(current, dict) or current.get('user', {}).get('login') != APP_LOGIN
                or current.get('head', {}).get('sha') != head
                or current.get('base', {}).get('ref') != 'main'
                or current.get('state') != 'open' or current.get('merged_at')):
            raise ValueError('Publication PR changed before merge; manual review required')
        # Recheck the no-bypass PR policy immediately before merging.
        policy(repository, require_status_check=False)
        merged = api(f'repos/{repository}/pulls/{pull["number"]}/merge', '-X', 'PUT',
                     '-f', 'sha=' + head, '-f', 'merge_method=merge')
        if not isinstance(merged, dict) or merged.get('merged') is not True:
            raise ValueError('Publication PR was not merged; manual review required')
        report('✅ Публикация: PR слит после успешной проверки validate; развёртывание Pages ещё не подтверждено.')
        print('Publication PR merged after validate:', pull['html_url'])
        return 0
    except (KeyError, ValueError, TypeError, AttributeError, UnicodeError, OSError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        # Never print command stderr or credentials. Failure must remain visible.
        report('❌ Публикация: выполнение прервано; создание PR или слияние не подтверждены. Проверьте журнал и открытые PR.')
        print(f'Publication PR failed: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
