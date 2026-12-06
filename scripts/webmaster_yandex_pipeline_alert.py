#!/usr/bin/env python3
"""Legacy stage-outcome check; notify failures only in an approved private chat.

The current Yandex monitor sends its own partial report; no workflow invokes
this compatibility entry point or updates old GitHub issues.
"""
import os
import sys
import telegram_report

KEYS = ('ACCESS_OUTCOME', 'SITEMAP_OUTCOME', 'DIAGNOSTICS_OUTCOME', 'ISSUES_OUTCOME')
MESSAGE = ('Мониторинг Яндекс Вебмастера выполнен не полностью. Данные могут быть '
           'неполными; причина не установлена. Проверка не запрашивала индексацию.')


def classify(values):
    if len(values) != len(KEYS) or any(v not in ('success', 'failure', 'skipped', 'cancelled', '') for v in values):
        raise ValueError('invalid stage outcomes')
    return 'success' if all(v == 'success' for v in values) else 'failure'


def main():
    if (os.environ.get('GITHUB_EVENT_NAME') not in ('schedule', 'workflow_dispatch')
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388'
            or os.environ.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED') != 'true'):
        print('Yandex pipeline notice blocked.', file=sys.stderr)
        return 1
    try:
        outcome = classify([os.environ.get(key, '') for key in KEYS])
        if outcome == 'failure':
            telegram_report.send_sensitive_text(MESSAGE)
        print('::notice title=Yandex pipeline::check_completed')
        return 0
    except Exception:
        print('Yandex pipeline notice unconfirmed.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
