#!/usr/bin/env python3
"""Temporary, bounded owner-requested inventory. No provider writes or messages.

Only fixed diagnostic categories are retained. Results are encrypted with a
one-time public key before entering the public Actions log/annotations. No raw
response, identifier, credential, exception, or URL is printed. Google refresh
creates only ephemeral access tokens; no consent or stored secret is changed.
"""
import base64
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import zlib

MAX_BODY = 1_048_576
BRANCH = 'refs/heads/arena/7898143a-panibratsky-dmitry'
REPO_ID = '1102759388'
PUBLIC_KEY = os.path.join(os.path.dirname(__file__), '_arena_inventory_public.pem')
ALLOWED_HOSTS = {'oauth2.googleapis.com', 'bigquery.googleapis.com',
                 'analyticsadmin.googleapis.com', 'api.cloudflare.com',
                 'api.webmaster.yandex.net', 'api.telegram.org'}
GOOGLE_PREFIX = 'https://www.googleapis.com/auth/'
BQ_BASE = 'https://bigquery.googleapis.com/bigquery/v2/projects/scm-news-lk/datasets/analytics_531336422'
YANDEX = 'https://api.webmaster.yandex.net/v4'
SITE = 'https://scm-news.ru/'


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def valid_secret(value):
    return isinstance(value, str) and 0 < len(value) <= 12000 and not any(c in value for c in '\r\n\x00')


def fetch(url, *, headers=None, data=None, method='GET', opener=None):
    """Fixed-host bounded JSON request. Never return error bodies or exceptions."""
    try:
        parts = urllib.parse.urlsplit(url)
        if (parts.scheme != 'https' or parts.hostname not in ALLOWED_HOSTS or
                parts.username is not None or parts.password is not None or parts.port is not None or
                parts.fragment or method not in ('GET', 'POST')):
            return 0, None
        # The only POSTs are token refresh and two documented read-only APIs.
        if method == 'POST':
            allowed_post = ((parts.hostname == 'oauth2.googleapis.com' and parts.path == '/token') or
                            (parts.hostname == 'bigquery.googleapis.com' and
                             parts.path.startswith('/bigquery/v2/projects/scm-news-lk/datasets/analytics_531336422/tables/events_') and
                             re.fullmatch(r'/bigquery/v2/projects/scm-news-lk/datasets/analytics_531336422/tables/events_[0-9]{8}:testIamPermissions', parts.path)) or
                            (parts.hostname == 'api.telegram.org' and
                             re.fullmatch(r'/bot[0-9]{1,20}:[A-Za-z0-9_-]{1,128}/(?:getMe|getChat|getChatMember)', parts.path)))
            if not allowed_post:
                return 0, None
        req = urllib.request.Request(url, headers=headers or {}, data=data, method=method)
        op = opener or urllib.request.build_opener(NoRedirect).open
        with op(req, timeout=20) as response:
            status = response.status
            raw = response.read(MAX_BODY + 1)
        if type(status) is not int or not 200 <= status < 300 or len(raw) > MAX_BODY:
            return 0, None
        obj = json.loads(raw)
        return status, obj if isinstance(obj, dict) else None
    except urllib.error.HTTPError as error:
        status = error.code if type(error.code) is int and 100 <= error.code <= 599 else 0
        error.close()
        return status, None
    except Exception:
        return 0, None


def status(code):
    if type(code) is int and 200 <= code <= 299:
        return 'invalid_response'
    return 'http_' + str(code) if type(code) is int and 100 <= code <= 599 else 'unavailable'


def auth_headers(token, scheme='Bearer'):
    return {'Authorization': scheme + ' ' + token, 'Accept': 'application/json'}


def cloudflare(env, request=fetch):
    token, account = env.get('CLOUDFLARE_API_TOKEN', ''), env.get('CLOUDFLARE_ACCOUNT_ID', '')
    out = {'provider': 'cloudflare'}
    if not valid_secret(token) or not re.fullmatch(r'[a-fA-F0-9]{32}', account or ''):
        out['configuration'] = 'missing_or_invalid'
        return out
    h = auth_headers(token)
    api = 'https://api.cloudflare.com/client/v4'
    a = '/accounts/' + account
    detail_url = ''
    for label, path in (('user_verify', '/user/tokens/verify'), ('account_verify', a + '/tokens/verify')):
        code, obj = request(api + path, headers=h)
        result = obj.get('result') if isinstance(obj, dict) and obj.get('success') is True else None
        ident = result.get('id') if isinstance(result, dict) else None
        state = result.get('status') if isinstance(result, dict) else None
        if code == 200 and state == 'active' and isinstance(ident, str) and re.fullmatch(r'[a-fA-F0-9]{32}', ident):
            out[label] = 'active'
            detail_url = api + (('/user/tokens/' if label == 'user_verify' else a + '/tokens/') + ident)
            break
        out[label] = status(code)
    if detail_url:
        code, obj = request(detail_url, headers=h)
        policies = obj.get('result', {}).get('policies') if isinstance(obj, dict) and isinstance(obj.get('result'), dict) and obj.get('success') is True else None
        if code == 200 and isinstance(policies, list) and len(policies) <= 50:
            names = set()
            valid = True
            classified_policies = []
            fixed_groups = {
                'D1 Read', 'D1 Write', 'D1 Edit', 'Workers Scripts Read', 'Workers Scripts Write', 'Workers Scripts Edit',
                'Workers Metadata Read-Only', 'Workers Content Read-Only', 'Workers Admin', 'Workers Editor',
                'Individual Workers Admin', 'Individual Workers Editor', 'Workers Routes Read', 'Workers Routes Write',
                'Workers Routes Edit', 'DNS Read', 'DNS Write', 'DNS Edit', 'Zone Read', 'Zone Write', 'Zone Edit',
                'Pages Read', 'Pages Write', 'Pages Edit', 'Workers Builds Configuration Read',
                'Workers Builds Configuration Write', 'Workers Builds Configuration Edit',
                'API Tokens Read', 'API Tokens Write', 'API Tokens Edit', 'Account API Tokens Read',
                'Account API Tokens Write', 'Account API Tokens Edit', 'Account Settings Read', 'Account Settings Write',
                'Account Settings Edit', 'Workers KV Storage Read', 'Workers KV Storage Write', 'Workers R2 Storage Read',
                'Workers R2 Storage Write', 'R2 Read', 'R2 Write', 'Queues Read', 'Queues Write', 'Workers Tail Read',
                'SSL and Certificates Read', 'SSL and Certificates Write', 'Zone Settings Read', 'Zone Settings Write',
                'Zone Settings Edit', 'Analytics Read', 'Logs Read', 'Firewall Services Read', 'Firewall Services Write',
                'Cache Purge', 'Billing Read', 'Billing Write', 'Memberships Read', 'Memberships Write',
            }
            out['policy_shape'] = []
            for policy in policies:
                if not isinstance(policy, dict):
                    out['policy_shape'].append({'kind': 'not_object'})
                    valid = False
                    break
                effect = policy.get('effect')
                pg = policy.get('permission_groups')
                out['policy_shape'].append({'effect': effect if effect in ('allow', 'deny') else 'other',
                                            'group_count': len(pg) if isinstance(pg, list) else 'not_list',
                                            'resources': 'object' if isinstance(policy.get('resources'), dict) else 'other'})
                if effect not in ('allow', 'deny') or not isinstance(pg, list) or len(pg) > 1000:
                    valid = False
                    break
                group_names = set()
                for group in pg:
                    name = group.get('name') if isinstance(group, dict) else None
                    if not isinstance(name, str) or len(name) > 300:
                        valid = False
                        break
                    if name in fixed_groups:
                        group_names.add(name)
                        if effect == 'allow':
                            names.add(name)
                scopes = set()
                resources = policy.get('resources')
                if isinstance(resources, dict):
                    for key, value in resources.items():
                        if key == 'com.cloudflare.api.account.' + account:
                            scopes.add('this_account_all' if value == '*' else 'this_account_nested')
                        elif key == 'com.cloudflare.api.account.*':
                            scopes.add('all_accounts' if value == '*' else 'all_accounts_nested')
                        elif isinstance(key, str) and key.startswith('com.cloudflare.api.account.zone.'):
                            scopes.add('zone_all' if key.endswith('.*') else 'zone_specific')
                        elif isinstance(key, str) and key.startswith('com.cloudflare.api.user.'):
                            scopes.add('user_scope')
                        else:
                            scopes.add('other_scope')
                if not scopes:
                    scopes.add('scope_unknown')
                classified_policies.append({'effect': policy['effect'], 'scopes': sorted(scopes),
                                            'known_groups': sorted(group_names),
                                            'other_groups_count': len(pg) - len(group_names)})
            if valid:
                groups = {
                    'd1_read': {'D1 Read'}, 'd1_write': {'D1 Write', 'D1 Edit'},
                    'workers_read': {'Workers Scripts Read', 'Workers Metadata Read-Only', 'Workers Content Read-Only'},
                    'workers_edit': {'Workers Scripts Write', 'Workers Scripts Edit', 'Workers Editor', 'Individual Workers Editor'},
                    'workers_product_admin': {'Workers Admin'}, 'workers_individual_admin': {'Individual Workers Admin'},
                    'workers_routes_write': {'Workers Routes Write', 'Workers Routes Edit'},
                    'dns_read': {'DNS Read'}, 'dns_write': {'DNS Write', 'DNS Edit'},
                    'pages_write': {'Pages Write', 'Pages Edit'},
                    'builds_write': {'Workers Builds Configuration Write', 'Workers Builds Configuration Edit'},
                    'user_tokens_read': {'API Tokens Read'}, 'user_tokens_write': {'API Tokens Write', 'API Tokens Edit'},
                    'account_tokens_read': {'Account API Tokens Read'},
                    'account_tokens_write': {'Account API Tokens Write', 'Account API Tokens Edit'},
                }
                out['token_policy'] = 'readable_names_only_not_effective_permissions'
                out['groups_listed'] = {label: bool(names & allowed) for label, allowed in groups.items()}
                out['policies'] = classified_policies
                detail = obj['result']
                out['expiry_configured'] = bool(detail.get('expires_on'))
                condition = detail.get('condition')
                out['condition_present'] = bool(condition) if condition is None or isinstance(condition, dict) else 'unknown'
            else:
                out['token_policy'] = 'unexpected_response'
        else:
            out['token_policy'] = status(code)
    else:
        out['token_policy'] = 'not_checked'
    for label, name in (('queue_db', 'scm-webmaster-queue'), ('review_db', 'scm-review'),
                        ('staging_db', 'scm-review-staging')):
        query = urllib.parse.urlencode({'name': name, 'fields': 'name', 'page': 1, 'per_page': 100})
        code, obj = request(api + a + '/d1/database?' + query, headers=h)
        items = obj.get('result') if isinstance(obj, dict) and obj.get('success') is True else None
        if code == 200 and isinstance(items, list):
            out[label] = 'seen' if any(isinstance(i, dict) and i.get('name') == name for i in items) else 'not_seen'
        else:
            out[label] = status(code)
    code, obj = request(api + a + '/workers/scripts', headers=h)
    workers = obj.get('result') if isinstance(obj, dict) and obj.get('success') is True else None
    if code == 200 and isinstance(workers, list):
        for label, name in (('review_worker', 'scm-telegram-review'), ('staging_worker', 'scm-telegram-review-staging')):
            out[label] = 'seen' if any(isinstance(i, dict) and i.get('id') == name for i in workers) else 'not_seen'
    else:
        out['workers_list'] = status(code)
    code, obj = request(api + '/zones?' + urllib.parse.urlencode({'name': 'scm-news.ru', 'per_page': 1}), headers=h)
    zones = obj.get('result') if isinstance(obj, dict) and obj.get('success') is True else None
    if code == 200 and isinstance(zones, list):
        out['site_zone'] = 'seen' if any(isinstance(i, dict) and i.get('name') == 'scm-news.ru' for i in zones) else 'not_seen'
    else:
        out['site_zone'] = status(code)
    return out


def google_refresh(env, prefix, request=fetch):
    creds = [env.get(prefix + suffix, '') for suffix in ('CLIENT_ID', 'CLIENT_SECRET', 'REFRESH_TOKEN')]
    if not all(valid_secret(c) for c in creds):
        return 'missing_or_invalid', None, None
    form = urllib.parse.urlencode({'client_id': creds[0], 'client_secret': creds[1],
                                   'refresh_token': creds[2], 'grant_type': 'refresh_token'}).encode()
    code, obj = request('https://oauth2.googleapis.com/token', method='POST', data=form,
                        headers={'Content-Type': 'application/x-www-form-urlencoded', 'Accept': 'application/json'})
    token = obj.get('access_token') if isinstance(obj, dict) else None
    scope = obj.get('scope') if isinstance(obj, dict) else None
    if code != 200 or not valid_secret(token):
        return status(code), None, None
    scopes = set(scope.split()) if isinstance(scope, str) and len(scope) <= 30000 else None
    return 'ok', token, scopes


def google(env, request=fetch):
    out = {'provider': 'google'}
    groups = {
        'users': ('SCM_GA4_USERS_', {'manage_users': 'analytics.manage.users', 'read_users': 'analytics.manage.users.readonly',
                                     'analytics_edit': 'analytics.edit', 'analytics_full': 'analytics'}),
        'bigquery': ('SCM_BQ_READ_', {'readonly': 'bigquery.readonly', 'full': 'bigquery',
                                      'cloud_platform': 'cloud-platform', 'cloud_platform_read': 'cloud-platform.read-only',
                                      'insertdata': 'bigquery.insertdata'}),
        'tagmanager': ('SCM_GTM_', {'read': 'tagmanager.readonly', 'edit': 'tagmanager.edit.containers',
                                    'delete': 'tagmanager.delete.containers', 'versions': 'tagmanager.edit.containerversions',
                                    'publish': 'tagmanager.publish', 'manage_users': 'tagmanager.manage.users',
                                    'manage_accounts': 'tagmanager.manage.accounts'}),
    }
    tokens = {}
    for label, (prefix, names) in groups.items():
        result, token, scopes = google_refresh(env, prefix, request=request)
        out[label] = {'refresh': result}
        if result == 'ok':
            tokens[label] = token
            if scopes is None:
                out[label]['scope_flags'] = 'not_returned'
            else:
                out[label]['scope_flags'] = {key: GOOGLE_PREFIX + name in scopes for key, name in names.items()}
    token = tokens.get('users')
    if token:
        params = urllib.parse.urlencode({'pageSize': 100, 'fields': 'accessBindings(roles),nextPageToken'})
        url = 'https://analyticsadmin.googleapis.com/v1alpha/properties/531336422/accessBindings?' + params
        code, obj = request(url, headers=auth_headers(token))
        bindings = obj.get('accessBindings', []) if isinstance(obj, dict) else None
        if (code == 200 and isinstance(obj, dict) and not (set(obj) - {'accessBindings', 'nextPageToken'})
                and isinstance(bindings, list) and len(bindings) <= 100
                and all(isinstance(b, dict) and not (set(b) - {'roles'}) and isinstance(b.get('roles', []), list)
                        and all(isinstance(r, str) for r in b.get('roles', [])) for b in bindings)):
            roles = {r for b in bindings for r in b.get('roles', [])}
            out['users']['property_bindings'] = {'status': 'first_page_read', 'any_admin': 'predefinedRoles/admin' in roles,
                'any_editor': 'predefinedRoles/editor' in roles, 'more_pages': bool(obj.get('nextPageToken')),
                'caller_identity_and_effective_role': 'unconfirmed'}
        else:
            out['users']['property_bindings'] = {'status': status(code)}
    token = tokens.get('bigquery')
    if token:
        params = urllib.parse.urlencode({'maxResults': 100, 'fields': 'tables(tableReference(projectId,datasetId,tableId))'})
        code, obj = request(BQ_BASE + '/tables?' + params, headers=auth_headers(token))
        tables = obj.get('tables', []) if isinstance(obj, dict) else None
        event = None
        if code == 200 and isinstance(obj, dict) and not (set(obj) - {'tables'}) and isinstance(tables, list) and len(tables) <= 100:
            for table in tables:
                ref = table.get('tableReference') if isinstance(table, dict) and set(table) == {'tableReference'} else None
                if (not isinstance(ref, dict) or set(ref) != {'projectId', 'datasetId', 'tableId'} or
                        ref.get('projectId') != 'scm-news-lk' or ref.get('datasetId') != 'analytics_531336422' or
                        not isinstance(ref.get('tableId'), str)):
                    event = None
                    break
                if re.fullmatch(r'events_[0-9]{8}', ref['tableId']) and event is None:
                    event = ref['tableId']
        if event:
            perms = ['bigquery.tables.get', 'bigquery.tables.getData', 'bigquery.tables.update',
                     'bigquery.tables.updateData', 'bigquery.tables.delete',
                     'bigquery.tables.getIamPolicy', 'bigquery.tables.setIamPolicy']
            body = json.dumps({'permissions': perms}, separators=(',', ':')).encode()
            h = dict(auth_headers(token), **{'Content-Type': 'application/json'})
            code, obj = request(BQ_BASE + '/tables/' + event + ':testIamPermissions', method='POST', data=body, headers=h)
            got = obj.get('permissions', []) if isinstance(obj, dict) else None
            if code == 200 and isinstance(obj, dict) and not (set(obj) - {'permissions'}) and isinstance(got, list) and all(p in perms for p in got):
                out['bigquery']['table_iam_test'] = {'status': 'first_existing_event_table',
                    'permissions_reported': {p.removeprefix('bigquery.tables.'): p in got for p in perms},
                    'not_an_authorization_or_write_test': True}
            else:
                out['bigquery']['table_iam_test'] = {'status': status(code)}
        else:
            out['bigquery']['table_iam_test'] = {'status': 'no_valid_event_table_first_page' if code == 200 else status(code)}
    return out


def yandex(env, request=fetch):
    out = {'provider': 'yandex'}
    token = env.get('SCM_WM_YANDEX_ACCESS_TOKEN', '')
    if not valid_secret(token):
        out['configuration'] = 'missing_or_invalid'
        return out
    h = auth_headers(token, 'OAuth')
    code, obj = request(YANDEX + '/user', headers=h)
    uid = obj.get('user_id') if isinstance(obj, dict) else None
    if code != 200 or type(uid) is not int or uid < 1:
        out['identity'] = status(code)
        return out
    out['identity'] = 'ok'
    base = YANDEX + '/user/' + str(uid) + '/hosts'
    code, obj = request(base, headers=h)
    hosts = obj.get('hosts') if isinstance(obj, dict) else None
    if code != 200 or not isinstance(hosts, list):
        out['sites'] = status(code)
        return out
    matches = [host for host in hosts if isinstance(host, dict) and host.get('ascii_host_url') == SITE]
    if len(matches) != 1:
        out['exact_site'] = 'not_unique_or_not_seen'
        return out
    host = matches[0]
    hid = host.get('host_id')
    if not isinstance(hid, str) or not 1 <= len(hid) <= 500 or not hid.isprintable():
        out['exact_site'] = 'invalid_response'
        return out
    out['exact_site'] = 'verified' if host.get('verified') is True else 'not_confirmed'
    base += '/' + urllib.parse.quote(hid, safe='')
    for label, path in (('verification', '/verification'), ('owners', '/owners'), ('summary', '/summary'),
                        ('sitemaps', '/user-added-sitemaps'), ('recrawl_quota', '/recrawl/quota')):
        code, obj = request(base + path, headers=h)
        out[label] = 'ok' if code == 200 and isinstance(obj, dict) else status(code)
        if label == 'verification' and code == 200 and isinstance(obj, dict):
            out['verification_confirmed'] = obj.get('verification_state') == 'VERIFIED'
    return out


def telegram_call(token, method, body, request=fetch):
    if (not re.fullmatch(r'[0-9]{1,20}:[A-Za-z0-9_-]{1,128}', token or '')
            or method not in ('getMe', 'getChat', 'getChatMember')):
        return 0, None
    data = json.dumps(body, separators=(',', ':')).encode()
    code, obj = request('https://api.telegram.org/bot' + token + '/' + method, method='POST', data=data,
                        headers={'Content-Type': 'application/json', 'Accept': 'application/json'})
    result = obj.get('result') if isinstance(obj, dict) and obj.get('ok') is True else None
    return code, result if isinstance(result, dict) else None


def telegram_one(token, chat, request=fetch):
    out = {}
    if (not re.fullmatch(r'[0-9]{1,20}:[A-Za-z0-9_-]{1,128}', token or '') or
            not re.fullmatch(r'(?:-?[1-9][0-9]{0,19}|@[A-Za-z][A-Za-z0-9_]{4,31})', chat or '')):
        return {'configuration': 'missing_or_invalid'}
    code, me = telegram_call(token, 'getMe', {}, request=request)
    bot_id = me.get('id') if isinstance(me, dict) else None
    if code != 200 or type(bot_id) is not int or bot_id < 1 or me.get('is_bot') is not True:
        return {'bot': status(code)}
    out['bot'] = 'ok'
    code, target = telegram_call(token, 'getChat', {'chat_id': chat}, request=request)
    chat_type = target.get('type') if isinstance(target, dict) else None
    if code != 200 or chat_type not in ('private', 'group', 'supergroup', 'channel'):
        out['target'] = status(code)
        return out
    out['target'] = chat_type
    if chat_type != 'private':
        code, member = telegram_call(token, 'getChatMember', {'chat_id': chat, 'user_id': bot_id}, request=request)
        member_status = member.get('status') if isinstance(member, dict) else None
        if code == 200 and member_status in ('creator', 'administrator', 'member', 'restricted', 'left', 'kicked'):
            out['bot_membership'] = member_status
            if member_status == 'administrator':
                names = ('can_post_messages', 'can_edit_messages', 'can_delete_messages',
                         'can_manage_chat', 'can_promote_members')
                out['rights_returned'] = {name: member[name] if type(member.get(name)) is bool else 'not_returned' for name in names}
        else:
            out['bot_membership'] = status(code)
    return out


def telegram(env, request=fetch):
    return {'provider': 'telegram',
            'report_bot': telegram_one(env.get('TELEGRAM_REPORT_BOT_TOKEN', ''), env.get('TELEGRAM_REPORT_CHAT_ID', ''), request=request),
            'legacy_digest_bot': telegram_one(env.get('TELEGRAM_BOT_TOKEN', ''), env.get('TELEGRAM_CHAT_ID', ''), request=request),
            'worker_bot': 'not_accessible_with_these_secrets', 'no_messages_sent': True}


def encrypted_output(group, data):
    payload = zlib.compress(json.dumps(data, separators=(',', ':'), sort_keys=True).encode(), level=9)
    parts = [payload[i:i + 350] for i in range(0, len(payload), 350)]
    if not parts or len(parts) > 8:
        return False
    encrypted = []
    for part in parts:
        proc = subprocess.run(['openssl', 'pkeyutl', '-encrypt', '-pubin', '-inkey', PUBLIC_KEY,
                               '-pkeyopt', 'rsa_padding_mode:oaep', '-pkeyopt', 'rsa_oaep_md:sha256'],
                              input=part, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
        if proc.returncode != 0 or len(proc.stdout) != 512:
            return False
        encrypted.append(base64.b64encode(proc.stdout).decode('ascii'))
    for i, value in enumerate(encrypted, 1):
        print('::notice title=Encrypted inventory::group=' + group + '; part=' + str(i) + '/' + str(len(parts)) + '; data=' + value)
    return True


def main():
    if (os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch' or os.environ.get('GITHUB_REF') != BRANCH or
            os.environ.get('GITHUB_REPOSITORY_ID') != REPO_ID or os.environ.get('GITHUB_RUN_ATTEMPT') != '1'):
        print('Inventory context blocked.', file=sys.stderr)
        return 1
    providers = {'1': cloudflare, '2': google, '3': yandex, '4': telegram}
    if len(sys.argv) != 2 or sys.argv[1] not in providers:
        return 1
    try:
        result = providers[sys.argv[1]](os.environ)
        return 0 if encrypted_output(sys.argv[1], result) else 1
    except Exception:
        # Never include exception details, values, URLs, responses or tokens.
        print('Encrypted inventory unavailable.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
