#!/usr/bin/env python3
"""Owner-operated separate GTM container editing OAuth; no GTM modifications."""
import secrets,sys
import webmaster_google_connect as google
SCOPE='https://www.googleapis.com/auth/tagmanager.edit.containers'
SECRET_NAMES=('SCM_GTM_CLIENT_ID','SCM_GTM_CLIENT_SECRET','SCM_GTM_REFRESH_TOKEN')

def main(argv=None):
    args=sys.argv[1:] if argv is None else argv
    if len(args)!=1:
        print('Запуск: python google_tagmanager_connect.py ПУТЬ_К_DESKTOP_OAUTH_JSON');return 2
    print('Google Tag Manager: разрешение на просмотр и изменение контейнеров.')
    print('Разрешение не включает публикацию, удаление контейнеров и управление пользователями; права аккаунта также влияют на доступ.')
    print('Эта программа не изменяет теги, не публикует контейнеры и не включает платные услуги.')
    old_scope,old_names=google.SCOPE,google.SECRET_NAMES
    try:
        if input('Продолжить? Введите ДА: ').strip().upper()!='ДА':
            print('Отменено. Изменений нет.');return 0
        google.SCOPE=SCOPE;google.SECRET_NAMES=SECRET_NAMES
        cid,secret=google.load_desktop_client(args[0]);repo=google.gh_check()
        verifier,challenge=google.pkce();state=secrets.token_urlsafe(32)
        code,redirect=google.receive_code(cid,state,challenge)
        refresh=google.exchange(code,redirect,cid,secret,verifier)
        google.gh_store(repo,cid,secret,refresh)
        print('Разрешение сохранено отдельно. Контейнеры и фактические права ещё требуется проверить.');return 0
    except (google.SetupError,OSError,EOFError,KeyboardInterrupt):
        print('Подключение не завершено; часть секретов могла сохраниться. Сообщите результат до повтора.');return 1
    finally:google.SCOPE,google.SECRET_NAMES=old_scope,old_names
if __name__=='__main__':raise SystemExit(main())
