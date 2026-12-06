#!/usr/bin/env python3
"""Single-region homepage probe with a dedicated, bot-owned GitHub alert."""
import os
import sys
import time
import urllib.error
import urllib.request

from live_seo_issue import (
    AlertError, NoRedirect, REPOSITORY_ID, request as github_request, sync as sync_issue,
)

URL = 'https://scm-news.ru/'
MARKER = '<!-- scm-uptime-alert:v1 -->'
TITLE = 'Автопроверка сайта: главная страница не отвечает'
BODY = (
    MARKER + '\n\n'
    'Главная страница не ответила ожидаемым HTTP 200 и HTML при трёх проверках '
    'из GitHub Actions. Сбой сети в одном регионе не доказывает глобальную недоступность.\n\n'
    'Запуск: {run}\n\n'
    'Задача закрывается автоматически после следующего успешного ответа. '
    'Доставка уведомлений зависит от подписки GitHub.\n'
)


class MonitorError(Exception):
    pass


def probe():
    req = urllib.request.Request(
        URL, headers={'User-Agent': 'SCM-News-Availability-Monitor/1.0', 'Accept': 'text/html'})
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=15) as response:
            if response.status != 200 or response.headers.get_content_type() != 'text/html':
                return False
            content = response.read(8192).lower()
            return b'<html' in content or b'<!doctype html' in content
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False


def availability(*, check=probe, wait=time.sleep):
    for attempt in range(3):
        if check():
            return True
        if attempt < 2:
            wait(8)
    return False


def alert(repo, run_id, token, available, *, call=github_request):
    """Create/close only our own exact alert and confirm each write response.

    A closed unrelated task must not disable monitoring. No comment is posted
    to that task, and unknown or ambiguous GitHub state never causes a write.
    """
    if type(available) is not bool:
        raise MonitorError('uncertain availability')
    base = 'https://api.github.com/repos/' + (repo or '')

    def confirmed_call(url, api_token, *, method='GET', body=None):
        result = call(url, api_token, method=method, body=body)
        if method in ('POST', 'PATCH'):
            author = result.get('user') if isinstance(result, dict) else None
            if (not isinstance(author, dict) or author.get('login') != 'github-actions[bot]'
                    or author.get('type') != 'Bot' or result.get('title') != TITLE
                    or 'pull_request' in result):
                raise MonitorError('alert identity not confirmed')
        if method == 'POST' and url == base + '/issues':
            if (type(result.get('number')) is not int or result['number'] < 1
                    or result.get('state') != 'open' or result.get('body') != body.get('body')):
                raise MonitorError('alert creation not confirmed')
        if method == 'PATCH':
            number = url.rsplit('/', 1)[-1]
            if (not number.isdigit() or result.get('number') != int(number)
                    or result.get('state') != 'closed'):
                raise MonitorError('alert closure not confirmed')
        return result

    try:
        return sync_issue(repo, run_id, token, 'success' if available else 'failure',
                          call=confirmed_call, title=TITLE, body_template=BODY)
    except AlertError:
        raise MonitorError('alert state unknown') from None


def main():
    if (os.environ.get('GITHUB_EVENT_NAME') not in ('workflow_dispatch', 'schedule')
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_REPOSITORY_ID') != str(REPOSITORY_ID)):
        print('Blocked.', file=sys.stderr)
        return 1
    token = os.environ.pop('GITHUB_TOKEN', '')
    up = None
    try:
        up = availability()
        notice = alert(os.environ.get('GITHUB_REPOSITORY', ''),
                       os.environ.get('GITHUB_RUN_ID', ''), token, up)
        print('::notice title=Homepage availability::reachable=' + str(up).lower()
              + '; alert=' + notice + '; single_region_periodic; not_sla')
        return 0 if up else 1
    except Exception:
        # A failed alert is not evidence that the homepage probe also failed.
        detail = ('probe_failed; availability_unknown' if up is None
                  else 'alert_failed; reachable=' + str(up).lower())
        print('::error title=Homepage availability::' + detail, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
