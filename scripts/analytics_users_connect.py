#!/usr/bin/env python3
"""Owner-operated separate GA4 user-management OAuth; no settings are changed."""
import secrets, sys
import webmaster_google_connect as google
SCOPE = 'https://www.googleapis.com/auth/analytics.manage.users'
SECRET_NAMES = ('SCM_GA4_USERS_CLIENT_ID', 'SCM_GA4_USERS_CLIENT_SECRET', 'SCM_GA4_USERS_REFRESH_TOKEN')

def main(argv=None):
    args=sys.argv[1:] if argv is None else argv
    if len(args)!=1:
        print('Запуск: python analytics_users_connect.py ПУТЬ_К_DESKTOP_OAUTH_JSON'); return 2
    print('Google Analytics: отдельное подключение управления пользователями.')
    print('Это разрешение позволяет просматривать, добавлять, изменять и удалять доступы пользователей Analytics, если роль аккаунта позволяет.')
    print('Подключение не изменяет доступы, настройки или биллинг. Проверка после подключения будет только на чтение.')
    old_scope,old_names=google.SCOPE,google.SECRET_NAMES
    try:
        if input('Продолжить? Введите ДА: ').strip().upper()!='ДА':
            print('Отменено. Изменений нет.'); return 0
        google.SCOPE=SCOPE; google.SECRET_NAMES=SECRET_NAMES
        cid,secret=google.load_desktop_client(args[0]); repo=google.gh_check()
        verifier,challenge=google.pkce(); state=secrets.token_urlsafe(32)
        code,redirect=google.receive_code(cid,state,challenge)
        token=google.exchange(code,redirect,cid,secret,verifier)
        google.gh_store(repo,cid,secret,token)
        print('Отдельное разрешение сохранено. Фактические права администратора ещё необходимо проверить.')
        return 0
    except (google.SetupError,OSError,EOFError,KeyboardInterrupt):
        print('Подключение не завершено; часть секретов могла сохраниться. Сообщите результат до повторного запуска.')
        return 1
    finally:
        google.SCOPE,google.SECRET_NAMES=old_scope,old_names
if __name__=='__main__': raise SystemExit(main())
