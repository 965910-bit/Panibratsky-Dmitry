#!/usr/bin/env python3
"""Run guarded webmaster actions after a verified production Pages deployment.

Disabled unless SCM_WEBMASTER_AUTOMATION=1. Never print credentials. No blind
retries after partial/ambiguous provider writes; this is not a durable queue.
"""
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

import indexnow_submit as ix
import telegram_report
from webmaster_actions import ActionError, google_action, yandex_action

GOOGLE_TOKEN_URL = 'https://oauth2.googleapis.com/token'


def google_credentials():
    """Return (creds, refresh) for the Search Console readers.

    A short-lived read-only WIF token (SCM_GSC_WIF_ACCESS_TOKEN, set by the
    protected workflow after google-github-actions/auth) replaces the legacy
    OAuth refresh token. Without it the OAuth path is used unchanged. The env
    variable is consumed here so it is not visible to later code.
    """
    token = os.environ.pop('SCM_GSC_WIF_ACCESS_TOKEN', '')
    creds = [os.environ.pop(k, '') for k in ('SCM_WM_GOOGLE_CLIENT_ID', 'SCM_WM_GOOGLE_CLIENT_SECRET', 'SCM_WM_GOOGLE_REFRESH_TOKEN')]
    if token:
        if not re.fullmatch(r'[\x21-\x7e]{20,4096}', token):
            raise ActionError('invalid WIF access token')
        return ['wif', 'wif', 'wif'], (lambda *args: token)
    return creds, refresh_google


def refresh_google(client_id, client_secret, refresh_token):
    if not all((client_id, client_secret, refresh_token)):
        raise ActionError('incomplete Google OAuth configuration')
    data = urllib.parse.urlencode({'client_id': client_id, 'client_secret': client_secret,
                                   'refresh_token': refresh_token, 'grant_type': 'refresh_token'}).encode()
    req = urllib.request.Request(GOOGLE_TOKEN_URL, data=data, method='POST',
                                 headers={'Content-Type': 'application/x-www-form-urlencoded', 'Accept': 'application/json'})
    try:
        with urllib.request.build_opener(ix.NoRedirect).open(req, timeout=20) as response:
            raw = response.read(16385)
        if len(raw) > 16384:
            raise ActionError('invalid OAuth response')
        payload = json.loads(raw)
        token = payload.get('access_token') if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token or '\n' in token or '\r' in token:
            raise ActionError('invalid OAuth response')
        return token
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise ActionError('Google OAuth refresh failed') from None


def build_plan(event, repo, github_token, *, fetch=ix.request, git=ix.git, ancestry=subprocess.run):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
        raise ActionError('invalid repository')
    current = event.get('workflow_run', {})
    sha = current.get('head_sha', '')
    if (event.get('action') != 'completed' or current.get('head_branch') != 'main'
            or current.get('conclusion') != 'success' or current.get('run_attempt', 1) != 1
            or not re.fullmatch(r'[a-f0-9]{40}', sha) or git('rev-parse', 'HEAD') != sha):
        raise ActionError('deployment event is not eligible')
    workflow_id = current.get('workflow_id')
    if type(workflow_id) is not int or workflow_id <= 0:
        raise ActionError('invalid workflow')
    github_api = 'https://api.github.com/repos/' + repo
    _, _, body = fetch(github_api + '/actions/workflows/' + str(workflow_id), token=github_token)
    workflow = json.loads(body)
    if workflow.get('name') != 'pages-build-deployment' or workflow.get('path') != 'dynamic/pages/pages-build-deployment':
        raise ActionError('not the Pages deployment workflow')
    _, _, body = fetch(github_api + '/git/ref/heads/main', token=github_token)
    if json.loads(body)['object']['sha'] != sha:
        raise ActionError('main advanced before validation')
    previous = ix.find_previous_deployment(event, github_api, github_token, fetch=fetch)
    if not previous:
        raise ActionError('no earlier successful deployment')
    baseline = previous.get('head_sha', '')
    if not re.fullmatch(r'[a-f0-9]{40}', baseline):
        raise ActionError('invalid baseline')
    ancestry(['git', 'merge-base', '--is-ancestor', baseline, sha], cwd=ix.ROOT, check=True, capture_output=True)
    changed = git('diff', '--name-only', '--diff-filter=AM', baseline, sha, '--').splitlines()
    urls = ix.changed_urls(changed)
    return {'sha': sha, 'github_api': github_api, 'urls': urls}


def run_yandex_batch(plan, github_token, token, fetch, yandex_call):
    """Keep known results if a later URL fails; never blindly retry a write."""
    urls = plan['urls']
    batch, deferred = urls[:5], list(urls[5:])
    recrawl = []
    sitemap = None
    # Even with no changed pages, the missing sitemap may need submission.
    operations = batch if batch else [None]
    for index, url in enumerate(operations):
        remaining = batch[index:] if url is not None else []
        try:
            _, _, body = fetch(plan['github_api'] + '/git/ref/heads/main', token=github_token)
            if json.loads(body)['object']['sha'] != plan['sha']:
                raise ActionError('main advanced')
        except Exception:
            return {'status':'error', 'message':'Публикация изменилась или не проверена; оставшиеся URL не отправлены.',
                    'result':{'sitemap':sitemap,'recrawl':recrawl}, 'deferred_urls':remaining + deferred}
        try:
            response = yandex_call(token, [url] if url is not None else [], True)
            sm = response.get('sitemap')
            entries = response.get('recrawl')
            if sm not in ('already_present', 'submitted', 'not_checked') or not isinstance(entries, list):
                raise ActionError('invalid provider result')
            if url is None:
                if entries:
                    raise ActionError('unexpected provider result')
            else:
                if len(entries) != 1 or not isinstance(entries[0], dict) or entries[0].get('url') != url:
                    raise ActionError('invalid provider result')
                entry = entries[0]
                state = entry.get('status')
                if state not in ('accepted','already_added','quota_exhausted'):
                    raise ActionError('invalid provider result')
                clean = {'url':url, 'status':state}
                if state == 'accepted':
                    task = entry.get('task_id')
                    if not isinstance(task,str) or not re.fullmatch(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}',task):
                        raise ActionError('invalid task id')
                    clean['task_id'] = task
                recrawl.append(clean)
            sitemap = 'submitted' if sitemap == 'submitted' or sm == 'submitted' else sm
        except Exception:
            # Even a failed response can follow a successful remote operation.
            if url is not None:
                recrawl.append({'url':url, 'status':'unknown'})
            return {'status':'error', 'message':'Результат действия неизвестен; проверьте кабинет перед повтором.',
                    'result':{'sitemap':sitemap,'recrawl':recrawl},
                    'deferred_urls':batch[index+1:] + deferred}
        if url is not None and state == 'quota_exhausted':
            return {'status':'ok', 'result':{'sitemap':sitemap,'recrawl':recrawl},
                    'deferred_urls':batch[index+1:] + deferred}
    return {'status':'ok', 'result':{'sitemap':sitemap,'recrawl':recrawl}, 'deferred_urls':deferred}


def run(event, repo, github_token, google, yandex_token, *, fetch=ix.request,
        git=ix.git, ancestry=subprocess.run, validate=ix.validate_live,
        refresh=refresh_google, google_call=google_action, yandex_call=yandex_action):
    plan = build_plan(event, repo, github_token, fetch=fetch, git=git, ancestry=ancestry)
    # Check every changed URL, including those deferred by the per-run cap.
    validate(plan['urls'])
    _, _, body = fetch(plan['github_api'] + '/git/ref/heads/main', token=github_token)
    if json.loads(body)['object']['sha'] != plan['sha']:
        raise ActionError('main advanced during validation')
    result = {'changed_count': len(plan['urls']), 'sources': {}, 'not_guaranteed_indexed': True}
    if any(google.values()):
        try:
            token = refresh(google.get('id'), google.get('secret'), google.get('refresh'))
            result['sources']['google'] = {'status': 'ok', 'result': google_call(token, True)}
        except Exception:
            result['sources']['google'] = {'status': 'error', 'message': 'Google: ошибка доступа или действия; проверьте состояние перед повтором.'}
    else:
        result['sources']['google'] = {'status': 'not_connected'}
    if yandex_token:
        result['sources']['yandex'] = run_yandex_batch(plan, github_token, yandex_token, fetch, yandex_call)
    else:
        result['sources']['yandex'] = {'status': 'not_connected', 'deferred_urls': plan['urls']}
    return result


def yandex_recrawl_only(token, urls, apply):
    # A prior sitemap PUT returned an ambiguous 504. Do not repeat that write
    # on every deployment; recrawl of new pages remains independent and live.
    if not urls:
        return {'sitemap': 'not_checked', 'recrawl': []}
    return yandex_action(token, urls, apply, manage_sitemap=False)


def main():
    if os.environ.get('SCM_WEBMASTER_AUTOMATION') != '1':
        print('Автоматизация кабинетов не включена; запросы не выполнялись.')
        return 0
    if (os.environ.get('GITHUB_RUN_ATTEMPT', '1') != '1'
            or os.environ.get('GITHUB_EVENT_NAME') != 'workflow_run'
            or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388'
            or os.environ.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED') != 'true'):
        print('::error title=Webmaster actions::context_or_approval_blocked; writes=0', file=sys.stderr)
        return 1
    try:
        # Fail before any provider write if the independently approved private
        # chat cannot be reached. Chat type alone does not establish ownership.
        authorized_recrawl = (os.environ.get('SCM_YANDEX_RECRAWL_AUTHORIZED') == 'true'
                              and os.environ.get('SCM_WEBMASTER_GOOGLE_WIF') == 'true')
        preflight = (telegram_report.preflight_sensitive if authorized_recrawl
                     else telegram_report.preflight_existing_provider_action)
        bot, chat = preflight()
    except Exception:
        print('::error title=Webmaster actions::private_preflight_failed; writes=0', file=sys.stderr)
        return 1
    delegated_google = os.environ.get('SCM_WEBMASTER_GOOGLE_WIF') == 'true'
    google = {'id': os.environ.pop('SCM_WM_GOOGLE_CLIENT_ID', ''),
              'secret': os.environ.pop('SCM_WM_GOOGLE_CLIENT_SECRET', ''),
              'refresh': os.environ.pop('SCM_WM_GOOGLE_REFRESH_TOKEN', '')}
    yandex = os.environ.pop('SCM_WM_YANDEX_ACCESS_TOKEN', '')
    if delegated_google:
        google = {}  # separate WIF run owns Google sitemap reconciliation
    if not any(google.values()) and not yandex:
        print('::error title=Webmaster actions::provider_not_configured; writes=0', file=sys.stderr)
        return 1
    try:
        with open(os.environ['GITHUB_EVENT_PATH'], encoding='utf-8') as f:
            event = json.load(f)
        result = run(event, os.environ['GITHUB_REPOSITORY'], os.environ['GITHUB_TOKEN'], google, yandex,
                     yandex_call=yandex_recrawl_only)
        if delegated_google:
            result['sources']['google'] = {'status': 'delegated', 'message': 'Отдельный запуск WIF; его результат проверяется отдельно.'}
        text = ('Действия вебмастеров после публикации. Принятие заявки не гарантирует '
                'обход или индексацию. Неизвестный исход сверяйте в кабинетах перед повтором.\n' +
                json.dumps(result, ensure_ascii=False, indent=2))
        if len(text) > 32_000:
            raise ActionError('report too large')
        incomplete = any(item['status'] not in ('ok', 'delegated') or item.get('deferred_urls') or
                         any(r.get('status') == 'quota_exhausted' for r in item.get('result', {}).get('recrawl', []))
                         for item in result['sources'].values())
    except Exception:
        # Some writes may have occurred. Notify once, but never retry the action.
        try:
            telegram_report.send_sensitive_text(
                'Проверка или действие после публикации не завершены. Исход записи может быть неизвестен; '
                'проверьте кабинеты перед повтором.', bot, chat)
        except Exception:
            pass
        print('::error title=Webmaster actions::run_unconfirmed; reconcile_before_retry', file=sys.stderr)
        return 1
    try:
        telegram_report.send_sensitive_text(text, bot, chat)
    except Exception:
        print('::error title=Webmaster actions::delivery_unconfirmed; reconcile_before_retry', file=sys.stderr)
        return 1
    if incomplete:
        print('::error title=Webmaster actions::partial_private_report; reconcile_before_retry', file=sys.stderr)
        return 1
    print('::notice title=Webmaster actions::private_delivery_confirmed; indexing_not_guaranteed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
