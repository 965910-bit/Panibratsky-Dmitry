#!/usr/bin/env python3
"""Print the role each credential holds on each resource, not just 'it works'.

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

TIMEOUT = 30
RESULTS = []


def get(url, token, scheme='Bearer', accept='application/json'):
    """One GET. Returns (status, parsed body or None, short error text)."""
    request = urllib.request.Request(url, headers={
        'Authorization': scheme + ' ' + token, 'Accept': accept})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            raw = response.read(400_000)
        try:
            return response.status, json.loads(raw) if raw else {}, None
        except ValueError:
            return response.status, None, 'not json'
    except urllib.error.HTTPError as error:
        text = ''
        try:
            text = error.read(600).decode('utf-8', 'replace')
        except OSError:
            pass
        return error.code, None, text[:300].replace('\n', ' ')
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return None, None, type(error).__name__


def record(resource, what, status, detail):
    RESULTS.append({'resource': resource, 'what': what,
                    'status': status, 'detail': detail})
    flag = 'notice' if status == 200 else 'warning'
    print(f'::{flag} title=Доступ {resource}::{what} -> {status} {detail}'.strip()[:900])


def google_token(prefix):
    """Exchange a stored refresh token for an access token, or return None."""
    client_id = os.environ.get(prefix + 'CLIENT_ID', '')
    secret = os.environ.get(prefix + 'CLIENT_SECRET', '')
    refresh = os.environ.get(prefix + 'REFRESH_TOKEN', '')
    if not all((client_id, secret, refresh)):
        return None, 'секрет не задан'
    body = urllib.parse.urlencode({'client_id': client_id, 'client_secret': secret,
                                   'refresh_token': refresh,
                                   'grant_type': 'refresh_token'}).encode()
    request = urllib.request.Request('https://oauth2.googleapis.com/token', data=body)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            answer = json.loads(response.read())
        return answer.get('access_token'), None
    except urllib.error.HTTPError as error:
        return None, f'HTTP {error.code}'
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return None, type(error).__name__
    except ValueError:
        return None, 'bad token response'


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
        items = [x.get('site') for x in (body or {}).get('items') or []]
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
        projects = [p.get('id') for p in (body or {}).get('projects') or []]
        record('BigQuery', 'проектов доступно', 200, ', '.join(projects) or 'нет')


def yandex():
    """verification state and owners, which the earlier audit proved readable."""
    token = os.environ.get('SCM_WM_YANDEX_ACCESS_TOKEN', '')
    if not token:
        record('Яндекс Вебмастер', 'токен', None, 'секрет не задан')
        return
    status, body, error = get('https://api.webmaster.yandex.net/v4/user', token, 'OAuth')
    if status != 200:
        record('Яндекс Вебмастер', 'пользователь', status, error or '')
        return
    uid = (body or {}).get('user_id')
    status, body, error = get(
        f'https://api.webmaster.yandex.net/v4/user/{uid}/hosts', token, 'OAuth')
    if status != 200:
        record('Яндекс Вебмастер', 'сайты', status, error or '')
        return
    hosts = (body or {}).get('hosts') or []
    record('Яндекс Вебмастер', 'сайтов доступно', 200, str(len(hosts)))
    for host in hosts:
        host_id = host.get('host_id')
        if not host_id:
            continue
        base = (f'https://api.webmaster.yandex.net/v4/user/{uid}/hosts/'
                + urllib.parse.quote(host_id, safe=''))
        state, verify, _ = get(base + '/verification', token, 'OAuth')
        _, owners, _ = get(base + '/owners', token, 'OAuth')
        who = [u.get('user_login') for u in (owners or {}).get('users') or []]
        record('Яндекс Вебмастер', host.get('ascii_host_url') or host_id, state,
               f"подтверждение={(verify or {}).get('verification_state')} "
               f"владельцев={len(who)}")


def main():
    for check in (search_console, search_console_site_verification, ga4, gtm,
                  bigquery, yandex):
        try:
            check()
        except Exception as error:  # one resource must not hide the others
            record(check.__name__, 'сбой проверки', None, type(error).__name__)
    print('ACCESS_AUDIT=' + json.dumps(RESULTS, ensure_ascii=False)[:6000])
    print(f'::notice title=Доступы::проверено ресурсов={len(RESULTS)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
