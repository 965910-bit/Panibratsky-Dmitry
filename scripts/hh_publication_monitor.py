#!/usr/bin/env python3
"""Check scheduled HH publication through the live Pages data; never write to hh.ru.

A bot issue can be closed only after the scheduled run's own protected PR was
merged, the latest stable Pages build contains that merge, and all three public
files match both the merged data and the built commit byte for byte. An unknown
API/network/git result fails without creating or closing an issue.
"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import live_hh_diagnostic as live
from live_seo_issue import request, sync

TITLE = 'Аналитика hh.ru: еженедельное обновление не опубликовано'
# Existing bot issues use an exact v1 body for ownership; recognize it without
# editing or duplicating the open issue when a new v2 alert is introduced.
LEGACY_BODY = ('<!-- scm-hh-publication-monitor:v1 -->\n\n'
               'Еженедельный сбор hh.ru или публикация через защищённый PR не завершились вовремя. '
               'Предыдущие данные сохранены. Проверьте запуск и связанный PR; доступ к hh.ru этот монитор не изменяет.\n\n'
               'Запуск проверки: {run}\n\nЗадача закроется после подтверждения успешного слияния свежего обновления.\n')
BODY = ('<!-- scm-hh-publication-monitor:v2 -->\n\n'
        'Не подтверждены еженедельный сбор hh.ru, защищённая публикация или данные на сайте. '
        'Проверьте запуск и связанный PR; монитор не изменяет данные на hh.ru.\n\n'
        'Запуск проверки: {run}\n\nЗадача закроется после слияния свежего обновления, успешной сборки Pages '
        'и сверки трёх опубликованных файлов.\n')
APP = 'scm-news-publication-965910[bot]'
REPOSITORY_ID = int(live.REPOSITORY_ID)
DEPLOYMENT_GRACE = timedelta(hours=3)


def timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError('Invalid time')
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if result.tzinfo is None or result.utcoffset() is None:
            raise ValueError('Missing time zone')
        return result.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise ValueError('Invalid time') from None


def scheduled_runs(runs, baseline=None):
    if not isinstance(runs, list):
        raise ValueError('Invalid workflow runs')
    if baseline is not None and (not isinstance(baseline, datetime) or baseline.tzinfo is None
                                 or baseline.utcoffset() is None):
        raise ValueError('Invalid baseline')
    selected = []
    seen = set()
    for run in runs:
        if not isinstance(run, dict):
            raise ValueError('Invalid workflow run')
        if run.get('event') != 'schedule' or run.get('head_branch') != 'main':
            continue
        run_id, attempt = run.get('id'), run.get('run_attempt')
        if (type(run_id) is not int or not 0 < run_id < 10**20 or
                type(attempt) is not int or not 0 < attempt < 10**4):
            raise ValueError('Invalid run identity')
        created = timestamp(run.get('created_at'))
        if baseline is not None and created < baseline:
            continue
        identity = (run_id, attempt)
        if identity in seen:
            raise ValueError('Duplicate workflow run')
        seen.add(identity)
        selected.append((created, run_id, run))
    selected.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item[2] for item in selected]


def matching_pull(run, pulls):
    if not isinstance(pulls, list) or len(pulls) >= 100:
        # A full page might hide another matching PR; never infer uniqueness.
        raise ValueError('Invalid or incomplete pull request list')
    ref = f"scm-publication/hh/{run['id']}-{run['run_attempt']}"
    matches = []
    for pull in pulls:
        if not isinstance(pull, dict):
            raise ValueError('Invalid pull request')
        head, base, user = pull.get('head'), pull.get('base'), pull.get('user')
        if not all(isinstance(item, dict) for item in (head, base, user)):
            raise ValueError('Invalid pull request identity')
        head_repo, base_repo = head.get('repo'), base.get('repo')
        if (head.get('ref') == ref and base.get('ref') == 'main'
                and user.get('login') == APP and user.get('type') == 'Bot'
                and isinstance(head_repo, dict) and head_repo.get('id') == REPOSITORY_ID
                and isinstance(base_repo, dict) and base_repo.get('id') == REPOSITORY_ID):
            matches.append(pull)
    if len(matches) > 1:
        raise ValueError('Ambiguous pull requests')
    return matches[0] if matches else None


def classify(runs, pulls, now, baseline=None):
    """Classify collection and PR state; a merged PR alone is not publication proof."""
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('Invalid current time')
    valid = scheduled_runs(runs, baseline)
    if not valid:
        return 'failure' if baseline is not None and now - baseline > timedelta(days=9) else 'waiting'
    run = valid[0]
    created = timestamp(run.get('created_at'))
    if created > now + timedelta(minutes=5):
        raise ValueError('Invalid run time')
    if now - created > timedelta(days=9):
        return 'failure'
    if run.get('status') != 'completed':
        return 'failure' if now - created > timedelta(hours=3) else 'waiting'
    if run.get('conclusion') != 'success':
        return 'failure'
    pull = matching_pull(run, pulls)
    if pull is None:
        return 'failure' if now - created > timedelta(hours=3) else 'waiting'
    merged_at = pull.get('merged_at')
    if merged_at:
        merged = timestamp(merged_at)
        sha = pull.get('merge_commit_sha')
        if (pull.get('state') != 'closed' or merged < created or merged > now + timedelta(minutes=5)
                or not isinstance(sha, str) or re.fullmatch(r'[0-9a-f]{40}', sha) is None):
            raise ValueError('Invalid merged PR')
        return 'success'
    if pull.get('state') == 'closed':
        return 'failure'
    if pull.get('state') != 'open':
        raise ValueError('Invalid PR state')
    return 'failure' if now - created > timedelta(hours=3) else 'waiting'


def is_ancestor(merge_sha, build_sha):
    if any(not isinstance(sha, str) or re.fullmatch(r'[0-9a-f]{40}', sha) is None
           for sha in (merge_sha, build_sha)):
        raise ValueError('Invalid commit identity')
    result = subprocess.run(['git', 'merge-base', '--is-ancestor', merge_sha, build_sha],
                            cwd=live.ROOT, env=live.git_env(), stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=20)
    if result.returncode not in (0, 1):
        raise ValueError('Commit ancestry unavailable')
    return result.returncode == 0


def deployment_confirmed(merge_sha, token, *, read=live.read_url, blob=live.git_blob, ancestor=is_ancestor):
    """Compare merged, built and publicly served bytes, with a stable Pages build.

    Only fixed public URLs are read and credentials are sent exclusively to
    GitHub. Any unavailable evidence raises rather than inferring success.
    """
    if (not isinstance(merge_sha, str) or re.fullmatch(r'[0-9a-f]{40}', merge_sha) is None
            or not isinstance(token, str) or not token or '\n' in token or '\r' in token):
        raise ValueError('Invalid deployment configuration')
    built = live.build_sha(token, read=read)
    related = ancestor(merge_sha, built)
    if type(related) is not bool:
        raise ValueError('Invalid ancestry result')
    matches = related
    if related:
        merged_data, built_data = {}, {}
        for name in live.FILES:
            merged_data[name] = blob(merge_sha, name)
            built_data[name] = merged_data[name] if built == merge_sha else blob(built, name)
            for content in (merged_data[name], built_data[name]):
                if not isinstance(content, bytes) or len(content) > live.MAX_RESPONSE:
                    raise ValueError('Invalid data blob')
        matches = all(merged_data[name] == built_data[name] for name in live.FILES)
        # No need to request public files if the latest build already differs.
        if matches:
            for name in live.FILES:
                public = read(live.SITE + name)
                if not isinstance(public, bytes) or len(public) > live.MAX_RESPONSE:
                    raise ValueError('Invalid public data')
                matches = (public == built_data[name]) and matches
    if live.build_sha(token, read=read) != built:
        raise ValueError('Pages build changed during comparison')
    return matches


def run_identity(run):
    return None if run is None else tuple(run.get(key) for key in
                                           ('id', 'run_attempt', 'created_at', 'status', 'conclusion'))


def inspect(repo, token, *, call=request, now=None, baseline=None, deployment=None):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo or ''):
        raise ValueError('Invalid repository')
    now = now or datetime.now(timezone.utc)
    base = 'https://api.github.com/repos/' + repo
    runs_url = base + '/actions/workflows/hh_analytics.yml/runs?branch=main&event=schedule&per_page=10'

    def load_runs():
        result = call(runs_url, token)
        if not isinstance(result, dict):
            raise ValueError('Invalid workflow run response')
        return scheduled_runs(result.get('workflow_runs'), baseline)

    relevant = load_runs()
    pulls, pulls_url = [], None
    if relevant and relevant[0].get('status') == 'completed' and relevant[0].get('conclusion') == 'success':
        run = relevant[0]
        owner = repo.split('/')[0]
        head = f"{owner}:scm-publication/hh/{run['id']}-{run['run_attempt']}"
        pulls_url = base + '/pulls?' + urlencode({'state': 'all', 'head': head, 'base': 'main', 'per_page': 100})
        pulls = call(pulls_url, token)
    pipeline = classify(relevant, pulls, now, baseline)
    outcome = pipeline
    pull = None
    if pipeline == 'success':
        pull = matching_pull(relevant[0], pulls)
        verify = deployment_confirmed if deployment is None else deployment
        confirmed = verify(pull['merge_commit_sha'], token)
        if type(confirmed) is not bool:
            raise ValueError('Invalid deployment result')
        if not confirmed:
            outcome = 'waiting' if now - timestamp(pull['merged_at']) <= DEPLOYMENT_GRACE else 'failure'

    if outcome != 'waiting':
        # Do not mutate an alert for a run or PR superseded during inspection.
        updated = load_runs()
        if run_identity(relevant[0] if relevant else None) != run_identity(updated[0] if updated else None):
            raise ValueError('Scheduled run changed during inspection')
        if pulls_url is not None:
            current_pulls = call(pulls_url, token)
            if classify(updated, current_pulls, now, baseline) != pipeline:
                raise ValueError('Pull request changed during inspection')
            if pull is not None:
                current = matching_pull(updated[0], current_pulls)
                if (current is None or current.get('merge_commit_sha') != pull.get('merge_commit_sha')
                        or current.get('merged_at') != pull.get('merged_at')):
                    raise ValueError('Merged pull request changed during inspection')
        if outcome == 'success':
            # Pages is checked last: a build superseded while the run and PR
            # were being re-read must not close the alert on stale evidence.
            verify = deployment_confirmed if deployment is None else deployment
            if verify(pull['merge_commit_sha'], token) is not True:
                raise ValueError('Deployment changed during inspection')
    return outcome


def main():
    event = os.environ.get('GITHUB_EVENT_NAME')
    ref = os.environ.get('GITHUB_REF', '')
    if (event not in ('schedule', 'workflow_dispatch') or os.environ.get('GITHUB_REPOSITORY_ID') != live.REPOSITORY_ID
            or not (ref == 'refs/heads/main' or event == 'workflow_dispatch' and ref.startswith('refs/heads/'))):
        print('Monitor blocked.', file=sys.stderr)
        return 1
    token = os.environ.pop('GITHUB_TOKEN', '')
    try:
        with open('data/hh_history.json', encoding='utf-8') as f:
            history = json.load(f)
        if history.get('schema_version') != 1 or history.get('source') != 'hh.ru API':
            raise ValueError('Invalid history')
        baseline = min(timestamp(history['series'][key][0]['updated_at']) for key in ('warehouse', 'transport'))
        outcome = inspect(os.environ.get('GITHUB_REPOSITORY', ''), token, baseline=baseline)
        alert = 'not_written'
        if ref == 'refs/heads/main' and outcome != 'waiting':
            alert = sync(os.environ.get('GITHUB_REPOSITORY', ''), os.environ.get('GITHUB_RUN_ID', ''), token,
                         outcome, title=TITLE, body_template=BODY, legacy_body_templates=(LEGACY_BODY,))
        print(f'::notice title=HH publication monitor::status={outcome}; alert={alert}; '
              'live_deployment_required_for_success=true; hh_requests=0')
        return 1 if outcome == 'failure' else 0
    except Exception:
        print('::error title=HH publication monitor::Unable to confirm status; no inferred success or alert mutation.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
