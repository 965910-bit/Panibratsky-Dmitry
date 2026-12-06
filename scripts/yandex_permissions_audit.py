#!/usr/bin/env python3
"""Audit Yandex endpoint access without publishing provider responses.

The owner must separately opt in to private reports and approve the Telegram
recipient. A single recrawl probe is optional and disabled by default; even a
failed POST can have been accepted, so it must never be blindly retried.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

import telegram_report
from webmaster_actions import SITE, YANDEX_API
from webmaster_readonly import NoRedirect, request_json

TIMEOUT = 30
MAX_BODY = 200_000
UUID = re.compile(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}')


class AuditError(Exception):
    pass


def call(url, token, method='GET', body=None):
    """Return bounded categories, never raw provider data or error messages."""
    if (not url.startswith(YANDEX_API + '/') or method not in ('GET', 'POST')
            or not isinstance(token, str) or not token or '\n' in token or '\r' in token):
        raise AuditError('invalid request')
    data = json.dumps(body).encode('utf-8') if body is not None else None
    headers = {'Authorization': 'OAuth ' + token, 'Accept': 'application/json'}
    if data is not None:
        headers['Content-Type'] = 'application/json'
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=TIMEOUT) as response:
            raw = response.read(MAX_BODY + 1)
            status = response.status
        if len(raw) > MAX_BODY:
            return {'ok': False, 'status': None, 'error_code': 'INVALID_RESPONSE'}
        detail = {}
        if method == 'POST':
            # Only a syntactically valid task receipt and numeric quota can be
            # retained. GET response bodies (including queries) are discarded.
            try:
                data = json.loads(raw)
            except (ValueError, UnicodeError):
                data = None
            if isinstance(data, dict):
                task = data.get('task_id')
                quota = data.get('quota_remainder')
                if isinstance(task, str) and UUID.fullmatch(task):
                    detail['task_id'] = task
                if type(quota) is int and 0 <= quota <= 1_000_000:
                    detail['quota_remainder'] = quota
        return {'ok': 200 <= status < 300, 'status': status, 'detail': detail}
    except urllib.error.HTTPError as error:
        # A small error body may distinguish a missing scope, but the body and
        # arbitrary error code must never be sent or logged.
        scope_required = False
        try:
            raw = error.read(601)
            payload = json.loads(raw) if len(raw) <= 600 else None
            message = payload.get('error_message') if isinstance(payload, dict) else None
            scope_required = isinstance(message, str) and 'required scope' in message.lower()
        except (OSError, ValueError, UnicodeError):
            pass
        return {'ok': False, 'status': error.code, 'scope_required': scope_required}
    except (urllib.error.URLError, TimeoutError, OSError):
        return {'ok': False, 'status': None, 'error_code': 'NETWORK'}


def read_json(url, token):
    """Read an identity response without redirects, retaining no exception text."""
    return request_json(url, token, 'OAuth')


def endpoints(user_id, host_id):
    """Fixed endpoint list; the only POST is the optional root recrawl probe."""
    base = YANDEX_API + '/user/' + str(user_id) + '/hosts/' + urllib.parse.quote(host_id, safe='')
    return [
        ('list_sites', YANDEX_API + '/user/' + str(user_id) + '/hosts', 'GET', None),
        ('owners', base + '/owners', 'GET', None),
        ('verification', base + '/verification', 'GET', None),
        ('summary', base + '/summary', 'GET', None),
        ('sqi_history', base + '/sqi-history', 'GET', None),
        ('popular_queries', base + '/search-queries/popular?order_by=TOTAL_SHOWS'
                            '&query_indicator=TOTAL_SHOWS&limit=5', 'GET', None),
        ('in_search', base + '/search-urls/in-search/samples?offset=0&limit=5', 'GET', None),
        ('search_events', base + '/search-urls/events/samples?offset=0&limit=5', 'GET', None),
        ('indexing_samples', base + '/indexing/samples?offset=0&limit=5', 'GET', None),
        ('indexing_history', base + '/indexing/history', 'GET', None),
        ('recrawl_quota', base + '/recrawl/quota', 'GET', None),
        ('recrawl_post', base + '/recrawl/queue', 'POST', {'url': SITE}),
    ]


def verdict(result):
    """A fixed category only; never echo the provider's message or code."""
    if result.get('ok') is True:
        return 'ok'
    status = result.get('status')
    if status == 403:
        return 'NO_SCOPE' if result.get('scope_required') is True else 'FORBIDDEN'
    if status == 401:
        return 'TOKEN_UNAUTHORIZED'
    if type(status) is int and 500 <= status <= 599:
        return 'server_' + str(status)
    if type(status) is int and 100 <= status <= 599:
        return 'HTTP_' + str(status)
    return 'NETWORK_OR_INVALID_RESPONSE'


def audit(token, *, apply_recrawl=False, read=read_json, request=call):
    """Return private fixed-label diagnostics and whether all reads succeeded."""
    if not isinstance(token, str) or not token or '\n' in token or '\r' in token:
        raise AuditError('missing token')
    user = read(YANDEX_API + '/user', token)
    uid = user.get('user_id') if isinstance(user, dict) else None
    if type(uid) is not int or uid < 1:
        raise AuditError('invalid user')
    listed = read(YANDEX_API + '/user/' + str(uid) + '/hosts', token)
    hosts = listed.get('hosts') if isinstance(listed, dict) else None
    if not isinstance(hosts, list):
        raise AuditError('invalid hosts')
    matches = [host for host in hosts if isinstance(host, dict) and host.get('ascii_host_url') == SITE]
    if len(matches) != 1 or matches[0].get('verified') is not True:
        raise AuditError('verified exact host unavailable')
    host_id = matches[0].get('host_id')
    if not isinstance(host_id, str) or not 1 <= len(host_id) <= 500 or '\n' in host_id or '\r' in host_id:
        raise AuditError('invalid host')
    lines = ['Проверка доступа Яндекс Вебмастера: ответы в виде категорий, без сырых данных.']
    complete = True
    for label, url, method, body in endpoints(uid, host_id):
        if method == 'POST' and not apply_recrawl:
            lines.append('recrawl_post: не запрашивался')
            continue
        if method == 'POST' and not complete:
            lines.append('recrawl_post: не выполнен, поскольку проверки чтения неполные')
            continue
        result = request(url, token, method=method, body=body)
        category = verdict(result)
        lines.append(label + ': ' + category)
        if result.get('ok') is not True:
            complete = False
        if method == 'POST':
            detail = result.get('detail')
            if isinstance(detail, dict) and isinstance(detail.get('task_id'), str) and UUID.fullmatch(detail['task_id']):
                lines.append('Идентификатор принятой задачи: ' + detail['task_id'])
            else:
                complete = False
            lines.append('Исход записи может быть неизвестен; проверьте кабинет перед повтором. '
                         'Принятие задачи не гарантирует обход или индексацию.')
    lines.append('Успешное чтение не доказывает наличие всех прав на запись.')
    return '\n'.join(lines), complete


def main():
    if (os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388'
            or os.environ.get('GITHUB_RUN_ATTEMPT') != '1'
            or os.environ.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED') != 'true'):
        print('Permission audit blocked.', file=sys.stderr)
        return 1
    try:
        bot, chat = telegram_report.preflight_existing_provider_action()
    except Exception:
        print('::error title=Yandex permissions::private_preflight_failed; writes=0', file=sys.stderr)
        return 1
    apply_recrawl = os.environ.get('YANDEX_PERMISSION_RECRAWL_APPLY') == 'true'
    try:
        token = os.environ.pop('SCM_WM_YANDEX_ACCESS_TOKEN', '')
        text, complete = audit(token, apply_recrawl=apply_recrawl)
    except Exception:
        # It may have failed after a POST: alert once, without revealing the
        # exception, and never automatically retry the action or the delivery.
        text = ('Проверка доступа не завершена. Если запрашивался переобход, '
                'проверьте его состояние в кабинете перед повтором.')
        complete = False
    try:
        telegram_report.send_sensitive_text(text, bot, chat)
    except Exception:
        print('::error title=Yandex permissions::delivery_unconfirmed; reconcile_before_retry', file=sys.stderr)
        return 1
    if not complete:
        print('::error title=Yandex permissions::partial_private_report; reconcile_before_retry', file=sys.stderr)
        return 1
    print('::notice title=Yandex permissions::private_delivery_confirmed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
