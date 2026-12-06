#!/usr/bin/env python3
"""Read Yandex health in bounded stages and report only to an approved private chat."""
import os
import sys
import telegram_report
from webmaster_yandex_diagnostic import inspect as read_access
from webmaster_yandex_discovered import inspect as read_sitemap
from webmaster_yandex_site_problems import CODES, inspect as read_problems
from webmaster_yandex_issue_health import classify_health

STATES = {'PRESENT', 'ABSENT', 'UNDEFINED', 'UNKNOWN_STATE', 'NOT_REPORTED'}


def gather(token, *, access=read_access, sitemap=read_sitemap, problems=read_problems):
    """Read each stage independently, preserving unavailable stages as None."""
    result = {'access': None, 'sitemap': None, 'diagnostics': None}
    try:
        item = access(token)
        if (not isinstance(item, dict) or item.get('verified') is not True
                or item.get('sitemap') not in ('already_present', 'would_submit')
                or type(item.get('quota_remaining')) is not int or item['quota_remaining'] < 0):
            raise ValueError('invalid access')
        result['access'] = item
    except Exception:
        pass
    try:
        item = sitemap(token)
        if not isinstance(item, dict) or item.get('state') not in ('found', 'not_found_in_first_page'):
            raise ValueError('invalid sitemap')
        if item['state'] == 'found' and (
                type(item.get('errors')) is not int or item['errors'] < 0
                or type(item.get('urls')) is not int or item['urls'] < 0
                or not isinstance(item.get('sources'), list)
                or any(s not in ('ROBOTS_TXT', 'WEBMASTER', 'INDEX_SITEMAP') for s in item['sources'])
                or not isinstance(item.get('access_date'), str)):
            raise ValueError('invalid sitemap details')
        result['sitemap'] = item
    except Exception:
        pass
    try:
        item = problems(token)
        if (not isinstance(item, dict) or set(item) != set(CODES)
                or any(item[code] not in STATES for code in CODES)):
            raise ValueError('invalid diagnostics')
        result['diagnostics'] = item
    except Exception:
        pass
    return result


def summary(result):
    lines = ['Яндекс Вебмастер: приватный read-only мониторинг.']
    access = result['access']
    if access is None:
        lines.append('Доступ и квота: не удалось получить данные.')
    else:
        state = ('карта есть в списке добавленных' if access['sitemap'] == 'already_present'
                 else 'карта не найдена в списке добавленных; отправка не выполнялась')
        lines.append('Доступ подтверждён; ' + state + '; квота переобхода: ' + str(access['quota_remaining']) + '.')
    sitemap = result['sitemap']
    if sitemap is None:
        lines.append('Карта у робота: данные недоступны.')
    elif sitemap['state'] == 'found':
        lines.append(f"Карта у робота: адресов {sitemap['urls']}, ошибок {sitemap['errors']}, "
                     f"последнее обращение {sitemap['access_date']}.")
    else:
        lines.append('Карта не найдена на первой странице ответа робота; это не доказывает её полного отсутствия.')
    diagnostics = result['diagnostics']
    if diagnostics is None:
        lines.append('Диагностика: данные недоступны.')
    else:
        present = [code for code in CODES if diagnostics[code] == 'PRESENT']
        unknown = [code for code in CODES if diagnostics[code] not in ('PRESENT', 'ABSENT')]
        lines.append('Сообщённые проблемы: ' + (', '.join(present) if present else 'нет сообщённых'))
        lines.append(f'Неизвестных или не сообщённых статусов: {len(unknown)}; отсутствие строки не доказывает отсутствие проблемы.')
        if sitemap is not None:
            sm_health, desc_health = classify_health(sitemap, diagnostics)
            lines.append(f'Оценка по данным API: карта {sm_health}; описания {desc_health}.')
    lines.append('Данные могут запаздывать; индексация и переобход этой проверкой не выполняются.')
    return '\n'.join(lines)


def main():
    if (os.environ.get('GITHUB_EVENT_NAME') not in ('schedule', 'workflow_dispatch')
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388'
            or os.environ.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED') != 'true'):
        print('Yandex monitor blocked.', file=sys.stderr)
        return 1
    try:
        bot, chat = telegram_report.preflight_sensitive()
        token = os.environ.pop('SCM_WM_YANDEX_ACCESS_TOKEN', '')
        result = gather(token)
        telegram_report.send_sensitive_text(summary(result), bot, chat)
        if any(value is None for value in result.values()):
            print('::error title=Yandex monitor::partial_private_report; no_search_writes', file=sys.stderr)
            return 1
        print('::notice title=Yandex monitor::private_delivery_confirmed; no_search_writes')
        return 0
    except Exception:
        print('::error title=Yandex monitor::report_or_delivery_unconfirmed', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
