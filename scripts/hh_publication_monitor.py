#!/usr/bin/env python3
"""Check weekly HH run and its protected PR; never make changes to hh.ru."""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from live_seo_issue import request, sync

TITLE = 'Аналитика hh.ru: еженедельное обновление не опубликовано'
BODY = ('<!-- scm-hh-publication-monitor:v1 -->\n\n'
        'Еженедельный сбор hh.ru или публикация через защищённый PR не завершились вовремя. '
        'Предыдущие данные сохранены. Проверьте запуск и связанный PR; доступ к hh.ru этот монитор не изменяет.\n\n'
        'Запуск проверки: {run}\n\nЗадача закроется после подтверждения успешного слияния свежего обновления.\n')
APP = 'scm-news-publication-965910[bot]'


def classify(runs, pulls, now, baseline=None):
    """Return success/failure/waiting only for a confirmed scheduled main run."""
    if not isinstance(runs, list):
        raise ValueError('Invalid workflow runs')
    valid = [r for r in runs if isinstance(r, dict) and r.get('event') == 'schedule' and r.get('head_branch') == 'main']
    if baseline is not None:
        valid = [r for r in valid if datetime.fromisoformat(r['created_at'].replace('Z', '+00:00')) >= baseline]
    if not valid:
        return 'failure' if baseline is not None and now - baseline > timedelta(days=9) else 'waiting'
    run = valid[0]
    if type(run.get('id')) is not int or type(run.get('run_attempt')) is not int:
        raise ValueError('Invalid run identity')
    try:
        created = datetime.fromisoformat(run['created_at'].replace('Z', '+00:00'))
    except (KeyError, ValueError, TypeError):
        raise ValueError('Invalid run time') from None
    if created.tzinfo is None or created > now + timedelta(minutes=5):
        raise ValueError('Invalid run time')
    if now - created > timedelta(days=9):
        return 'failure'
    if run.get('status') != 'completed':
        return 'failure' if now - created > timedelta(hours=3) else 'waiting'
    if run.get('conclusion') != 'success':
        return 'failure'
    if not isinstance(pulls, list):
        raise ValueError('Invalid pull request list')
    ref = f"scm-publication/hh/{run['id']}-{run['run_attempt']}"
    matches = [p for p in pulls if isinstance(p, dict) and (p.get('head') or {}).get('ref') == ref
               and (p.get('base') or {}).get('ref') == 'main' and (p.get('user') or {}).get('login') == APP]
    if len(matches) > 1:
        raise ValueError('Ambiguous pull requests')
    if not matches:
        return 'failure' if now - created > timedelta(hours=3) else 'waiting'
    pr = matches[0]
    if pr.get('merged_at'):
        return 'success'
    if pr.get('state') == 'closed':
        return 'failure'
    return 'failure' if now - created > timedelta(hours=3) else 'waiting'


def inspect(repo, token, *, call=request, now=None, baseline=None):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo or ''):
        raise ValueError('Invalid repository')
    base = 'https://api.github.com/repos/' + repo
    result = call(base + '/actions/workflows/hh_analytics.yml/runs?branch=main&event=schedule&per_page=10', token)
    runs = result.get('workflow_runs') if isinstance(result, dict) else None
    if not isinstance(runs, list):
        raise ValueError('Invalid workflow run response')
    relevant = [r for r in runs if isinstance(r, dict) and r.get('event') == 'schedule' and r.get('head_branch') == 'main']
    if baseline is not None:
        relevant = [r for r in relevant if datetime.fromisoformat(r['created_at'].replace('Z', '+00:00')) >= baseline]
    pulls = []
    if relevant and relevant[0].get('status') == 'completed' and relevant[0].get('conclusion') == 'success':
        run = relevant[0]
        if type(run.get('id')) is not int or type(run.get('run_attempt')) is not int:
            raise ValueError('Invalid run identity')
        owner = repo.split('/')[0]
        head = f"{owner}:scm-publication/hh/{run['id']}-{run['run_attempt']}"
        pulls = call(base + '/pulls?' + urlencode({'state': 'all', 'head': head, 'base': 'main', 'per_page': 100}), token)
    return classify(runs, pulls, now or datetime.now(timezone.utc), baseline)


def main():
    event = os.environ.get('GITHUB_EVENT_NAME')
    ref = os.environ.get('GITHUB_REF', '')
    if (event not in ('schedule', 'workflow_dispatch') or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388'
            or not (ref == 'refs/heads/main' or event == 'workflow_dispatch' and ref.startswith('refs/heads/'))):
        print('Monitor blocked.', file=sys.stderr)
        return 1
    token = os.environ.pop('GITHUB_TOKEN', '')
    try:
        with open('data/hh_history.json', encoding='utf-8') as f:
            history = json.load(f)
        if history.get('schema_version') != 1 or history.get('source') != 'hh.ru API':
            raise ValueError('Invalid history')
        baseline = min(datetime.fromisoformat(history['series'][key][0]['updated_at'].replace('Z', '+00:00'))
                       for key in ('warehouse', 'transport'))
        if baseline.tzinfo is None:
            raise ValueError('Invalid baseline')
        outcome = inspect(os.environ.get('GITHUB_REPOSITORY', ''), token, baseline=baseline)
        alert = 'not_written'
        if ref == 'refs/heads/main' and outcome != 'waiting':
            alert = sync(os.environ.get('GITHUB_REPOSITORY', ''), os.environ.get('GITHUB_RUN_ID', ''), token,
                         outcome, title=TITLE, body_template=BODY)
        print(f'::notice title=HH publication monitor::status={outcome}; alert={alert}; deployment_not_checked; hh_writes=0')
        return 1 if outcome == 'failure' else 0
    except Exception:
        print('::error title=HH publication monitor::Unable to confirm status; no inferred success.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
