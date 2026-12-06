#!/usr/bin/env python3
"""Owner-operated, staged Search Console reporting OAuth; no site changes.

Run on the owner's computer, not in Actions. Request only webmasters.readonly,
verify the exact site's access, then optionally store a separate credential set
via gh stdin. Existing credentials and reporting schedules are not changed. The
new credentials are NOT used by reports until a separately reviewed activation.
"""
import json
import os
import re
import secrets
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

import webmaster_google_connect as google
from google_report_credentials import READONLY_SCOPE, REPORT_SECRET_NAMES
from webmaster_readonly import DOMAIN_PROPERTY, GOOGLE_API, SITE, request_json
MAX_RESPONSE = 16384
MAX_VALUE = 8192


def _valid_value(value):
    return (isinstance(value, str) and 0 < len(value) <= MAX_VALUE and value.strip() == value
            and '\r' not in value and '\n' not in value)


def exchange_readonly(code, redirect, client_id, client_secret, verifier, *, opener=None):
    """Exchange one code; refuse an unconfirmed or broader granted scope."""
    if not all(_valid_value(value) for value in (code, redirect, client_id, client_secret, verifier)):
        raise google.SetupError('invalid OAuth inputs')
    body = urllib.parse.urlencode({'code': code, 'client_id': client_id, 'client_secret': client_secret,
                                   'redirect_uri': redirect, 'grant_type': 'authorization_code',
                                   'code_verifier': verifier}).encode('utf-8')
    request = urllib.request.Request(google.TOKEN, data=body, method='POST', headers={
        'Content-Type': 'application/x-www-form-urlencoded', 'Accept': 'application/json'})
    open_request = opener or urllib.request.build_opener(google.NoRedirect).open
    try:
        with open_request(request, timeout=20) as response:
            raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise google.SetupError('invalid OAuth response')
        payload = json.loads(raw)
    except (urllib.error.URLError, TimeoutError, OSError, UnicodeError, ValueError):
        raise google.SetupError('OAuth unavailable') from None
    scope = payload.get('scope') if isinstance(payload, dict) else None
    token_type = payload.get('token_type') if isinstance(payload, dict) else None
    access = payload.get('access_token') if isinstance(payload, dict) else None
    refresh = payload.get('refresh_token') if isinstance(payload, dict) else None
    if (not isinstance(scope, str) or set(scope.split()) != {READONLY_SCOPE}
            or not isinstance(token_type, str) or token_type.lower() != 'bearer'
            or not _valid_value(access) or not _valid_value(refresh)):
        raise google.SetupError('read-only scope or token unconfirmed')
    return access, refresh


def verify_site(access, *, request=request_json):
    """Check the fixed site in memory; return whether the domain GET is verified."""
    if not _valid_value(access):
        raise google.SetupError('invalid access token')
    try:
        payload = request(GOOGLE_API + '/sites', access, 'Bearer')
        entries = payload.get('siteEntry', []) if isinstance(payload, dict) else None
        if (not isinstance(entries, list)
                or any(not isinstance(entry, dict) or not isinstance(entry.get('siteUrl'), str)
                       for entry in entries)):
            raise google.SetupError('invalid site list')
        matches = [entry for entry in entries if entry['siteUrl'] in (SITE, DOMAIN_PROPERTY)]
        if len({entry['siteUrl'] for entry in matches}) != len(matches):
            raise google.SetupError('ambiguous site list')
        verified = {'siteOwner', 'siteFullUser', 'siteRestrictedUser'}
        if not any(entry.get('permissionLevel') in verified for entry in matches):
            raise google.SetupError('site access unconfirmed')
        if not any(entry['siteUrl'] == DOMAIN_PROPERTY and entry.get('permissionLevel') in verified
                   for entry in matches):
            return False
        url = GOOGLE_API + '/sites/' + urllib.parse.quote(DOMAIN_PROPERTY, safe='')
        try:
            detail = request(url, access, 'Bearer')
        except Exception:
            return False
        return (isinstance(detail, dict) and detail.get('siteUrl') == DOMAIN_PROPERTY
                and detail.get('permissionLevel') in verified)
    except google.SetupError:
        raise
    except Exception:
        raise google.SetupError('site access unconfirmed') from None


def check_destination():
    """Refuse existing repo or shared organization secrets with these names."""
    repo = google.gh_check()  # Also resolves the immutable target repository ID.
    if not isinstance(repo, str) or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
        raise google.SetupError('invalid repository')
    try:
        # Enumerate every page rather than assuming the CLI's display limit.
        existing = subprocess.run(['gh', 'api', '--paginate',
                                   'repos/' + repo + '/actions/secrets?per_page=100',
                                   '--jq', '.secrets[].name'], capture_output=True, text=True,
                                  timeout=30, check=True)
        if {name.strip().upper() for name in existing.stdout.splitlines()}.intersection(REPORT_SECRET_NAMES):
            raise google.SetupError('repository secret already exists')
        owner = subprocess.run(['gh', 'api', 'repos/' + repo, '--jq', '.owner.type'],
                               capture_output=True, text=True, timeout=30, check=True).stdout.strip()
        if owner == 'Organization':
            response = subprocess.run(['gh', 'api', '--paginate',
                                       'repos/' + repo + '/actions/organization-secrets?per_page=100',
                                       '--jq', '.secrets[].name'], capture_output=True, text=True,
                                      timeout=30, check=True)
            if {name.strip().upper() for name in response.stdout.splitlines()}.intersection(REPORT_SECRET_NAMES):
                raise google.SetupError('shared secret already exists')
        elif owner != 'User':
            raise google.SetupError('repository owner type unconfirmed')
    except (OSError, subprocess.SubprocessError):
        raise google.SetupError('GitHub secret names unconfirmed') from None
    return repo


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if os.environ.get('GITHUB_ACTIONS') == 'true':
        print('Этот помощник разрешён только на компьютере владельца.', file=sys.stderr)
        return 1
    if len(args) != 1:
        print('Запуск: python scripts/webmaster_google_reports_connect.py ПУТЬ_К_DESKTOP_OAUTH_JSON')
        return 2
    print('Отдельный доступ Google Search Console только для чтения отчётов scm-news.ru.')
    print('Запрашивается только webmasters.readonly. Настройки сайта и прежние секреты не меняются.')
    print('Три новых секрета будут записаны только после отдельного подтверждения; отчёты на них пока не переключаются.')
    print('Не присылайте в чат файл OAuth, токены, коды или адреса перенаправления.')
    try:
        if input('Начать авторизацию? Введите ДА: ').strip().upper() != 'ДА':
            print('Отменено до авторизации; изменений нет.')
            return 0
    except (EOFError, KeyboardInterrupt):
        print('Отменено до авторизации; изменений нет.')
        return 0

    old_scope, old_names = google.SCOPE, google.SECRET_NAMES
    stage = 'client_file'
    grant_may_exist = False
    secrets_may_be_partial = False
    try:
        google.SCOPE = READONLY_SCOPE
        google.SECRET_NAMES = REPORT_SECRET_NAMES
        client_id, client_secret = google.load_desktop_client(args[0])
        if not _valid_value(client_id) or not _valid_value(client_secret):
            raise google.SetupError('invalid client')
        stage = 'github_check'
        repo = check_destination()  # Refuses existing repository or shared secrets.
        verifier, challenge = google.pkce()
        state = secrets.token_urlsafe(32)
        stage = 'google_authorization'
        grant_may_exist = True
        print('Откроется официальный вход Google. Выберите аккаунт с доступом к Search Console сайта.')
        code, redirect = google.receive_code(client_id, state, challenge)
        stage = 'oauth_exchange'
        access, refresh = exchange_readonly(code, redirect, client_id, client_secret, verifier)
        stage = 'site_check'
        domain_confirmed = verify_site(access)
        if domain_confirmed:
            print('Доступ к доменному ресурсу подтверждён без чтения поисковых запросов.')
        else:
            print('Нужный сайт найден, но доменный ресурс не подтверждён; engine snapshot может оставаться частичным.')
        print('Новые секреты пока не используются отчётами. Существующие секреты и паузы не меняются.')
        if input('Сохранить три отдельных секрета GitHub? Введите СОХРАНИТЬ: ').strip().upper() != 'СОХРАНИТЬ':
            print('Секреты GitHub не менялись; выданное разрешение Google могло сохраниться.')
            return 0
        stage = 'github_recheck'
        if check_destination() != repo:  # Reduce, but cannot eliminate, a concurrent-creation race.
            raise google.SetupError('repository changed')
        stage = 'secret_write'
        secrets_may_be_partial = True
        google.gh_store(repo, client_id, client_secret, refresh)
        print('Три отдельных секрета сохранены. Отчёты и действия у провайдера пока не переключались.')
        print('Сообщите только «готово»: затем можно проверить новый доступ без отправки отчёта.')
        return 0
    except (google.SetupError, OSError, EOFError, KeyboardInterrupt):
        print('Подключение не завершено; этап=' + stage + '.')
        if grant_may_exist:
            print('Разрешение Google могло сохраниться; значения и ответы не выводятся.')
        if secrets_may_be_partial:
            print('Часть новых секретов могла сохраниться. Не повторяйте до проверки имён в настройках GitHub.')
        else:
            print('Эта программа не начинала запись секретов GitHub.')
        return 1
    finally:
        google.SCOPE, google.SECRET_NAMES = old_scope, old_names


if __name__ == '__main__':
    sys.exit(main())
