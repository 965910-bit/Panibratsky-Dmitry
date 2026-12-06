#!/usr/bin/env python3
"""Read-only connection, sitemap presence and recrawl-quota diagnostic."""
import os
import sys
import urllib.parse
import telegram_report
from webmaster_actions import ActionError, YANDEX_API, SITE, api, yandex_action


def inspect(token, *, request=api):
    if not token:
        raise ActionError('not configured')
    result=yandex_action(token, [], False, request=request)
    if result.get('sitemap') not in ('already_present','would_submit') or result.get('recrawl') != []:
        raise ActionError('invalid result')
    uid=request(YANDEX_API+'/user',token,'OAuth').get('user_id')
    if type(uid) is not int or uid < 1:
        raise ActionError('invalid user')
    root=YANDEX_API+'/user/'+str(uid)+'/hosts'
    hosts=request(root,token,'OAuth').get('hosts')
    if not isinstance(hosts,list):
        raise ActionError('invalid hosts')
    hosts=[h for h in hosts if isinstance(h,dict) and h.get('ascii_host_url')==SITE and h.get('verified') is True and isinstance(h.get('host_id'),str) and h['host_id']]
    if len(hosts)!=1:
        raise ActionError('verified exact host unavailable')
    quota=request(root+'/'+urllib.parse.quote(hosts[0]['host_id'],safe='')+'/recrawl/quota',token,'OAuth').get('quota_remainder')
    if type(quota) is not int or quota<0:
        raise ActionError('invalid quota')
    return {'verified':True,'sitemap':result['sitemap'],'quota_remaining':quota}


def main():
    if (os.environ.get('GITHUB_EVENT_NAME')!='workflow_dispatch' or os.environ.get('GITHUB_REF')!='refs/heads/main'
            or os.environ.get('GITHUB_REPOSITORY_ID')!='1102759388'
            or os.environ.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED')!='true'):
        print('Yandex diagnostic blocked.',file=sys.stderr);return 1
    try:
        bot,chat=telegram_report.preflight_sensitive()
        token=os.environ.pop('SCM_WM_YANDEX_ACCESS_TOKEN','')
        result=inspect(token)
        text=('Подтверждённый сайт найден. Sitemap: '+
              ('уже добавлен' if result['sitemap']=='already_present' else 'не найден в списке добавленных карт')+
              '. Остаток квоты переобхода: '+str(result['quota_remaining'])+
              '. Проверка только читает данные; отправка и индексация не подтверждены.')
        telegram_report.send_sensitive_text(text,bot,chat)
        print('::notice title=Yandex diagnostic::private_delivery_confirmed; writes=0')
        return 0
    except Exception:
        print('::error title=Yandex diagnostic::report_or_delivery_unconfirmed; writes=0',file=sys.stderr)
        return 1


if __name__=='__main__':sys.exit(main())
