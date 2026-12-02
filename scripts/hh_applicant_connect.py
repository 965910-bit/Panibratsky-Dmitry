#!/usr/bin/env python3
"""Owner-run HH OAuth setup. Saves applicant tokens to GitHub Secrets, not the repo."""
import base64
import getpass
import hashlib
import hmac
import json
import re
import secrets
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

REPO_ID = 1102759388
CALLBACK = 'https://scm-news.ru/hh-oauth-callback.html'

def redirect_for_repo(repo):
    owner, name = repo.split('/')
    return f'https://{owner}.github.io/{name}/hh-oauth-callback.html'
TOKEN_URL = 'https://api.hh.ru/token'
AUTH_URL = 'https://hh.ru/oauth/authorize'
NAMES = ('HH_APPLICANT_ACCESS_TOKEN', 'HH_APPLICANT_REFRESH_TOKEN')

class SetupError(Exception): pass
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl): return None


def pkce():
    verifier = secrets.token_urlsafe(48)
    return verifier, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')


def authorization_url(client_id, state, challenge, redirect):
    return AUTH_URL + '?' + urllib.parse.urlencode({'response_type':'code', 'client_id':client_id,
        'redirect_uri':redirect, 'state':state, 'code_challenge':challenge, 'code_challenge_method':'S256'})


def parse_callback(url, state):
    if not isinstance(url, str) or len(url) > 8192: raise SetupError('Некорректный адрес возврата.')
    u = urllib.parse.urlsplit(url)
    expected = urllib.parse.urlsplit(CALLBACK)
    if (u.scheme, u.netloc, u.path, u.fragment) != (expected.scheme, expected.netloc, expected.path, ''):
        raise SetupError('Адрес возврата не совпадает с адресом настройки.')
    args = urllib.parse.parse_qs(u.query, keep_blank_values=True)
    if len(args.get('state', [])) != 1 or not hmac.compare_digest(args['state'][0], state):
        raise SetupError('Не совпали параметры авторизации; запустите настройку заново.')
    if args.get('error'): raise SetupError('hh.ru не подтвердил разрешение.')
    code = args.get('code', [])
    if len(code) != 1 or not re.fullmatch(r'[A-Za-z0-9._~+/-]{1,2048}={0,2}', code[0]):
        raise SetupError('В ответе нет корректного кода авторизации.')
    return code[0]


def exchange(client_id, client_secret, code, verifier, redirect, opener=None):
    body = urllib.parse.urlencode({'grant_type':'authorization_code', 'client_id':client_id,
        'client_secret':client_secret, 'code':code, 'redirect_uri':redirect, 'code_verifier':verifier}).encode('utf-8')
    req = urllib.request.Request(TOKEN_URL, data=body, method='POST', headers={
        'Content-Type':'application/x-www-form-urlencoded', 'Accept':'application/json',
        'User-Agent':'DmitryGerasimovBot/1.0 (dmitry.gerasimov.2026@yandex.ru)'})
    try:
        with (opener or urllib.request.build_opener(NoRedirect)).open(req, timeout=25) as response:
            raw = response.read(16385)
        if len(raw) > 16384: raise SetupError('Некорректный ответ hh.ru.')
        data = json.loads(raw)
        if not isinstance(data, dict): raise SetupError('Некорректный ответ hh.ru.')
        access, refresh = data.get('access_token'), data.get('refresh_token')
        for value in (access, refresh):
            if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9._~+/-]{1,2048}={0,2}', value):
                raise SetupError('hh.ru не вернул пару пользовательских токенов.')
        return access, refresh
    except (urllib.error.URLError, OSError, TimeoutError, ValueError, UnicodeError):
        raise SetupError('Обмен кода не подтвердился; повторно не используйте этот код.') from None


def github_preflight():
    try:
        result = subprocess.run(['gh','api',f'repositories/{REPO_ID}','--jq','.full_name'], check=True, capture_output=True, text=True, timeout=30)
        repo = result.stdout.strip()
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo): raise SetupError('Не удалось определить репозиторий GitHub.')
        result = subprocess.run(['gh','secret','list','--repo',repo], check=True, capture_output=True, text=True, timeout=30)
        names = {line.split('\t', 1)[0].strip() for line in result.stdout.splitlines()}
        if names.intersection(NAMES): raise SetupError('Секреты соискателя уже существуют; автоматическая перезапись отключена.')
        return repo
    except (OSError, subprocess.SubprocessError):
        raise SetupError('Не удалось проверить GitHub CLI и права управления секретами.') from None


def ensure_pages_https(repo):
    """Ensure GitHub Pages sends the OAuth callback to HTTPS; preserve all other settings."""
    path = 'repos/' + repo + '/pages'
    def read():
        proc = subprocess.run(['gh','api',path], check=True, capture_output=True, text=True, timeout=30)
        data = json.loads(proc.stdout)
        if not isinstance(data, dict) or data.get('cname') != 'scm-news.ru' or (data.get('https_certificate') or {}).get('state') != 'approved':
            raise SetupError('Нельзя подтвердить настройки сайта или HTTPS-сертификат.')
        return data
    try:
        data = read()
        if data.get('https_enforced') is not True:
            print('Для возврата hh.ru сайт должен всегда использовать HTTPS. Будет включён Enforce HTTPS в GitHub Pages; адрес и содержимое сайта не меняются.')
            if input('Включить HTTPS и продолжить? Введите ДА: ').strip().upper() != 'ДА':
                raise SetupError('Изменение отменено; подключение не запущено.')
            subprocess.run(['gh','api','--method','PUT',path,'-F','https_enforced=true'], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            if read().get('https_enforced') is not True: raise SetupError('Включение HTTPS ещё не подтверждено.')
    except (OSError, subprocess.SubprocessError, ValueError):
        raise SetupError('Не удалось настроить HTTPS через GitHub CLI. Включите Enforce HTTPS в настройках Pages и повторите запуск.') from None


def verify_callback_redirect(redirect, opener=None):
    # Synthetic values test the real redirect before any user authorization occurs.
    url = redirect + '?code=TESTVALUE&state=TESTSTATE'
    req = urllib.request.Request(url, method='GET', headers={'User-Agent':'SCM-HH-connect/1.0'})
    try:
        with (opener or urllib.request.build_opener(NoRedirect)).open(req, timeout=20) as response:
            location, status = response.headers.get('Location'), response.status
    except urllib.error.HTTPError as exc:
        location, status = exc.headers.get('Location'), exc.code
    except (urllib.error.URLError, OSError, TimeoutError):
        raise SetupError('Не удалось проверить перенаправление страницы.') from None
    if status not in (301, 302, 307, 308) or not location:
        raise SetupError('Перенаправление страницы не подтверждено.')
    u = urllib.parse.urlsplit(location); expected = urllib.parse.urlsplit(CALLBACK)
    args = urllib.parse.parse_qs(u.query)
    if ((u.scheme, u.netloc, u.path, u.fragment) != (expected.scheme, expected.netloc, expected.path, '')
            or args.get('code') != ['TESTVALUE'] or args.get('state') != ['TESTSTATE']):
        raise SetupError('Перенаправление ещё не подтверждено. После включения HTTPS подождите немного и запустите программу повторно.')


def save_tokens(repo, tokens):
    # Store the single-use refresh token first so a later access-token write failure does not lose it.
    for name, value in ((NAMES[1], tokens[1]), (NAMES[0], tokens[0])):
        try:
            subprocess.run(['gh','secret','set',name,'--repo',repo], input=value.encode(), check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        except (OSError, subprocess.SubprocessError):
            raise SetupError('Не все секреты удалось сохранить; проверьте список секретов перед повтором.') from None


def read_copied_value(prompt):
    """On Windows, read the value just copied by the owner from the clipboard."""
    if sys.platform != 'win32':
        return getpass.getpass(prompt + ' Вставьте значение и нажмите Enter: ').strip()
    input(prompt + ' Скопируйте значение, вернитесь сюда и нажмите Enter: ')
    try:
        result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
            '[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; Get-Clipboard -Raw'],
            check=True, capture_output=True, timeout=15)
        if len(result.stdout) > 16384:
            raise SetupError('Скопированное значение слишком длинное.')
        return result.stdout.decode('utf-8-sig').strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise SetupError('Не удалось прочитать скопированное значение. Скопируйте его ещё раз и повторите запуск.') from None


def main():
    print('Подключение hh.ru соискателя. Для этого нужны Python 3 и GitHub CLI, авторизованный в аккаунте владельца.')
    print('Используется уже зарегистрированный адрес приложения hh.ru и существующее приложение.')
    print('Программа запросит доступ от вашего имени; она не отправляет отклики и не меняет резюме.')
    try:
        repo = github_preflight()
        if input('Продолжить? Введите ДА: ').strip().upper() != 'ДА': return 0
        ensure_pages_https(repo)
        redirect = redirect_for_repo(repo)
        verify_callback_redirect(redirect)
        client_id = input('Client ID приложения hh.ru: ').strip()
        if not re.fullmatch(r'[A-Za-z0-9._~+/-]{1,2048}={0,2}', client_id):
            raise SetupError('Client ID не распознан. Скопируйте только значение в строке Client Id.')
        client_secret = read_copied_value('Client Secret в кабинете hh.ru.')
        if not re.fullmatch(r'[A-Za-z0-9._~+/-]{1,2048}={0,2}', client_secret):
            raise SetupError('Client Secret не распознан. Скопируйте только значение в строке Client Secret.')
        verifier, challenge = pkce(); state = secrets.token_urlsafe(32)
        url = authorization_url(client_id, state, challenge, redirect)
        print('Откроется hh.ru. Подтвердите доступ; на странице возврата скопируйте адрес кнопкой.')
        if not webbrowser.open(url): print('Откройте ссылку вручную: ' + url)
        returned = read_copied_value('Адрес с открывшейся страницы после разрешения hh.ru.')
        code = parse_callback(returned, state)
        tokens = exchange(client_id, client_secret, code, verifier, redirect)
        save_tokens(repo, tokens)
        print('Готово: пара токенов сохранена в GitHub Secrets. Проверка пользователя и обновление токенов ещё не выполнены.')
        return 0
    except (SetupError, EOFError, KeyboardInterrupt) as exc:
        print('\nНастройка не завершена: ' + (str(exc) if isinstance(exc, SetupError) else 'отменена'))
        return 1

if __name__ == '__main__': sys.exit(main())
