#!/usr/bin/env python3
"""Send a generic snapshot failure notice only to the approved private chat."""
import os
import sys
import telegram_report

MESSAGE = ('Не удалось подтвердить создание или доставку приватного отчёта. '
           'Если ошибка произошла во время отправки, доставка может быть неизвестна; '
           'перед повтором проверьте личный чат. Настройки Google не изменялись.')


def main():
    if (os.environ.get('GITHUB_EVENT_NAME') not in ('workflow_dispatch', 'schedule') or
            os.environ.get('GITHUB_REF') != 'refs/heads/main' or
            os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388' or
            os.environ.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED') != 'true'):
        print('Snapshot alert blocked.', file=sys.stderr)
        return 1
    try:
        telegram_report.send_sensitive_text(MESSAGE)
        print('::notice title=Private snapshot alert::private_notice_confirmed; report_delivery_uncertain')
        return 0
    except Exception:
        print('::error title=Private snapshot alert::private_notice_unconfirmed', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
