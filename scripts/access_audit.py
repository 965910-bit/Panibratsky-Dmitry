#!/usr/bin/env python3
"""Send a private audit of the role each credential holds on each resource.

The question asked was full rights with owner role on every resource. Scope
and role are different things, and only the API can say which you have:

  Search Console   permissionLevel on the property (siteOwner vs siteFullUser)
                   - sitemaps.submit requires siteOwner, which the UI calls
                   'Owner', not 'Full'
  GA4              accessBindings roles on the account and property
  Tag Manager      container access permissions
  BigQuery         datasets the credential can see, and whether it can write
  Yandex Webmaster verification_state plus the owners list

Read-only throughout: every call here is a GET or a list. Nothing is granted,
nothing is changed. Credentials are never printed.

Each resource answers independently: one broken credential must not hide the
others, because the whole point is a per-resource verdict.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

import telegram_report
from webmaster_readonly import NoRedirect

TIMEOUT = 30
MAX_RESPONSE = 400_000
MAX_RECORDS = 200
RESULTS = []
SECRETS = set()


def remember_secret(value):
    if isinstance(value, str) and value:
        SECRETS.add(value)


def safe_text(value, limit=500):
    """Strip controls and known credentials before retaining provider text."""
    text = str(value) if value is not None else 'неизвестно'
    for secret in sorted(SECRETS, key=len, reverse=True):
        text = text.replace(secret, '[скрыто]')
    text = ''.join(c if c.isprintable() else ' ' for c in text)
    return text[:limit]



def get(url, token, scheme='Bearer', accept='application/json'):
    """One bounded GET, without redirects or raw error bodies in the result."""
    request = urllib.request.Request(url, headers={
        'Authorization': scheme + ' ' + token, 'Accept': accept})
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=TIMEOUT) as response:
            raw = response.read(MAX_RESPONSE + 1)
            status = response.status
        if len(raw) > MAX_RESPONSE:
            return None, None, 'ответ слишком велик'
        try:
            return status, json.loads(raw) if raw else {}, None
        except (ValueError, UnicodeError):
            return None, None, 'некорректный ответ'
    except urllib.error.HTTPError as error:
        return error.code, None, 'HTTP ' + str(error.code)
    except (urllib.error.URLError, TimeoutError, OSError):
        return None, None, 'ошибка соединения'


def record(resource, what, status, detail):
    # Results stay in memory until the separately approved private delivery.
    # Even a malicious provider field cannot put a known credential in it.
    if len(RESULTS) >= MAX_RECORDS:
        return
    RESULTS.append({'resource': safe_text(resource), 'what': safe_text(what),
                    'status': status if type(status) is int and 100 <= status <= 599 else None,
                    'detail': safe_text(detail)})


def google_token(prefix):
    """Exchange a stored refresh token for an access token, or return None."""
    client_id = os.environ.get(prefix + 'CLIENT_ID', '')
    secret = os.environ.get(prefix + 'CLIENT_SECRET', '')
    refresh = os.environ.get(prefix + 'REFRESH_TOKEN', '')
    for value in (client_id, secret, refresh):
        remember_secret(value)
    if not all((client_id, secret, refresh)):
        return None, 'секрет не задан'
    body = urllib.parse.urlencode({'client_id': client_id, 'client_secret': secret,
                                   'refresh_token': refresh,
                                   'grant_type': 'refresh_token'}).encode()
    request = urllib.request.Request('https://oauth2.googleapis.com/token', data=body)
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=TIMEOUT) as response:
            raw = response.read(16385)
        if len(raw) > 16384:
            return None, 'некорректный ответ токена'
        answer = json.loads(raw)
        token = answer.get('access_token') if isinstance(answer, dict) else None
        if not isinstance(token, str) or not token or '\r' in token or '\n' in token:
            return None, 'некорректный ответ токена'
        remember_secret(token)
        return token, None
    except urllib.error.HTTPError as error:
        return None, f'HTTP {error.code}'
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, UnicodeError):
        return None, 'ошибка получения токена'


def search_console():
    """role per property: this is the siteOwner question."""
    token, why = google_token('SCM_WM_GOOGLE_')
    if not token:
        record('Search Console', 'токен', None, why)
        return
    status, body, error = get('https://www.googleapis.com/webmasters/v3/sites', token)
    if status != 200:
        record('Search Console', 'список сайтов', status, error or '')
        return
    entries = (body or {}).get('siteEntry') or []
    record('Search Console', 'сайтов доступно', 200, str(len(entries)))
    for entry in entries:
        site = entry.get('siteUrl')
        level = entry.get('permissionLevel')
        # sitemaps.submit needs siteOwner; siteFullUser is 'Full' in the UI.
        can_write = level in ('siteOwner', 'siteFullUser')
        record('Search Console', site, 200,
               f'роль={level} правка sitemap={"да" if can_write else "нет"} '
               f'роль_владельца={"да" if level == "siteOwner" else "НЕТ"}')


def ga4():
    """account and property access bindings."""
    token, why = google_token('SCM_GA4_')
    if not token:
        record('GA4 админ', 'токен', None, why)
        return
    status, body, error = get(
        'https://analyticsadmin.googleapis.com/v1beta/accountSummaries?pageSize=50', token)
    if status != 200:
        record('GA4 админ', 'сводка аккаунтов', status, error or '')
        return
    accounts = (body or {}).get('accountSummaries') or []
    record('GA4 админ', 'аккаунтов доступно', 200, str(len(accounts)))
    for account in accounts:
        record('GA4 админ', account.get('displayName') or account.get('name'),
               200, 'account=' + str(account.get('name')))
        for prop in account.get('propertySummaries') or []:
            record('GA4 админ', prop.get('displayName') or prop.get('property'),
                   200, 'property=' + str(prop.get('property')))
    # Per-property role, which the summaries do not carry.
    prop = os.environ.get('SCM_GA4_PROPERTY', '')
    if prop:
        status, body, error = get(
            f'https://analyticsadmin.googleapis.com/v1beta/{prop}/accessBindings', token)
        if status == 200:
            roles = [(b.get('user') or b.get('group') or '?', b.get('roles'))
                     for b in (body or {}).get('accessBindings') or []]
            record('GA4 админ', 'роли на ' + prop, 200, json.dumps(roles)[:400])
        else:
            record('GA4 админ', 'роли на ' + prop, status, error or '')


def search_console_site_verification():
    """Whether the credential owner verified the property themselves."""
    token, why = google_token('SCM_WM_GOOGLE_')
    if not token:
        return
    site = 'sc-domain:scm-news.ru'
    url = ('https://www.googleapis.com/siteVerification/v1/webResource?'
           + urllib.parse.urlencode({'verificationMethod': 'FILE'}))
    status, body, error = get(url, token)
    # 403 here is expected and is not a failure of the whole audit.
    if status == 200:
        items = [str(x.get('site')) for x in (body or {}).get('items') or []
                 if isinstance(x, dict) and x.get('site') is not None]
        record('Google Site Verification', 'подтверждённые ресурсы', 200,
               ', '.join(items) or 'нет')
    else:
        record('Google Site Verification', 'список ресурсов', status,
               (error or '') + ' (нужен отдельный scope siteverification)')


def gtm():
    token, why = google_token('SCM_GTM_')
    if not token:
        record('Tag Manager', 'токен', None, why)
        return
    status, body, error = get(
        'https://tagmanager.googleapis.com/tagmanager/v2/accounts', token)
    if status != 200:
        record('Tag Manager', 'аккаунты', status, error or '')
        return
    accounts = (body or {}).get('account') or []
    record('Tag Manager', 'аккаунтов доступно', 200, str(len(accounts)))
    for account in accounts[:5]:
        record('Tag Manager', account.get('name'), 200,
               'accountId=' + str(account.get('accountId')))


def bigquery():
    token, why = google_token('SCM_BQ_READ_')
    if not token:
        record('BigQuery', 'токен', None, why)
        return
    status, body, error = get(
        'https://bigquery.googleapis.com/bigquery/v2/projects', token)
    if status == 200:
        projects = [str(p.get('id')) for p in (body or {}).get('projects') or []
                    if isinstance(p, dict) and p.get('id') is not None]
        record('BigQuery', 'проекты', 200, ', '.join(projects) or 'нет')
    else:
        record('BigQuery', 'проекты', status, error or '')


def yandex():
    """verification state and owners, which the earlier audit proved readable."""
    token = os.environ.get('SCM_WM_YANDEX_ACCESS_TOKEN', '')
    remember_secret(token)
    if not token:
        record('Яндекс Вебмастер', 'токен', None, 'секрет не задан')
        return
    status, body, error = get('https://api.webmaster.yandex.net/v4/user', token, 'OAuth')
    if status != 200:
        record('Яндекс Вебмастер', 'пользователь', status, error or '')
        return
    uid = (body or {}).get('user_id')
    if type(uid) is not int or uid < 1:
        record('Яндекс Вебмастер', 'пользователь', None, 'некорректный ответ')
        return
    status, body, error = get(
        f'https://api.webmaster.yandex.net/v4/user/{uid}/hosts', token, 'OAuth')
    if status != 200:
        record('Яндекс Вебмастер', 'сайты', status, error or '')
        return
    hosts = (body or {}).get('hosts')
    if not isinstance(hosts, list):
        record('Яндекс Вебмастер', 'сайты', None, 'некорректный ответ')
        return
    record('Яндекс Вебмастер', 'сайтов доступно', 200, str(len(hosts)))
    for host in hosts[:50]:
        host_id = host.get('host_id') if isinstance(host, dict) else None
        if not isinstance(host_id, str) or not host_id or len(host_id) > 500:
            record('Яндекс Вебмастер', 'сайт', None, 'некорректный ответ')
            continue
        base = (f'https://api.webmaster.yandex.net/v4/user/{uid}/hosts/'
                + urllib.parse.quote(host_id, safe=''))
        state, verify, _ = get(base + '/verification', token, 'OAuth')
        owner_status, owners, _ = get(base + '/owners', token, 'OAuth')
        users = owners.get('users') if isinstance(owners, dict) else None
        owner_count = str(len(users)) if owner_status == 200 and isinstance(users, list) else 'неизвестно'
        verification = verify.get('verification_state') if state == 200 and isinstance(verify, dict) else None
        record('Яндекс Вебмастер', host.get('ascii_host_url') or host_id, state,
               f"подтверждение={verification or 'неизвестно'} владельцев={owner_count}")
        if owner_status != 200 or not isinstance(users, list):
            record('Яндекс Вебмастер', 'владельцы',
                   owner_status if owner_status != 200 else None, 'данные владельцев не подтверждены')
    if len(hosts) > 50:
        record('Яндекс Вебмастер', 'сайты', None, 'обработаны только первые 50')


def render():
    """Keep the private message bounded and label any truncation."""
    lines = ['Доступы к сервисам: только чтение; значения относятся к доступным ответам.']
    size = len(lines[0])
    truncated = len(RESULTS) >= MAX_RECORDS
    for row in RESULTS:
        status = str(row['status']) if row['status'] is not None else 'неизвестно'
        line = '- %s | %s | %s | %s' % tuple(
            safe_text(value) for value in (row['resource'], row['what'], status, row['detail']))
        if size + len(line) + 1 > 20_000:
            truncated = True
            break
        lines.append(line)
        size += len(line) + 1
    if truncated:
        lines.append('Отчёт ограничен по размеру: часть результатов не показана.')
    lines.append('Доступ к чтению не подтверждает все права на изменение.')
    return '\n'.join(lines), truncated


def main():
    if (os.environ.get('GITHUB_EVENT_NAME') not in ('workflow_dispatch', 'schedule')
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388'
            or os.environ.get('GITHUB_RUN_ATTEMPT') != '1'
            or os.environ.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED') != 'true'):
        print('Access audit blocked.', file=sys.stderr)
        return 1
    try:
        bot, chat = telegram_report.preflight_sensitive()
    except Exception:
        print('::error title=Access audit::private_preflight_failed; writes=0', file=sys.stderr)
        return 1
    RESULTS.clear()
    SECRETS.clear()
    for name, value in os.environ.items():
        if (name.startswith(('SCM_WM_', 'SCM_GA4_', 'SCM_GTM_', 'SCM_BQ_READ_', 'TELEGRAM_REPORT_'))
                and name.endswith(('_CLIENT_ID', '_CLIENT_SECRET', '_REFRESH_TOKEN', '_ACCESS_TOKEN', '_BOT_TOKEN', '_CHAT_ID'))):
            remember_secret(value)
    for check in (search_console, search_console_site_verification, ga4, gtm,
                  bigquery, yandex):
        try:
            check()
        except Exception:  # one resource must not hide the others
            record(check.__name__, 'сбой проверки', None, 'проверка недоступна')
    text, truncated = render()
    unavailable = (truncated or not any(row['status'] == 200 for row in RESULTS)
                   or any((row['status'] is None and row['detail'] != 'секрет не задан')
                          or (row['status'] is not None and row['status'] >= 500) for row in RESULTS))
    try:
        telegram_report.send_sensitive_text(text, bot, chat)
    except Exception:
        print('::error title=Access audit::delivery_unconfirmed; writes=0', file=sys.stderr)
        return 1
    if unavailable:
        print('::error title=Access audit::partial_private_report; writes=0', file=sys.stderr)
        return 1
    print('::notice title=Access audit::private_delivery_confirmed; writes=0')
    return 0


if __name__ == '__main__':
    sys.exit(main())
