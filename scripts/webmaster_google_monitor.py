#!/usr/bin/env python3
"""Daily read-only Google Search Console monitoring, delivered privately."""
import os
import sys
import telegram_report
from webmaster_google_diagnostic import inspect


def monitor(creds, *, read=inspect):
    """Unavailable data stays unknown; no GitHub issues are created or closed."""
    try:
        result = read(*creds)
        if result.get('status') != 'connected':
            raise ValueError('access unavailable')
        health = result.get('sitemap_health')
        if health not in ('healthy', 'missing', 'error', 'pending', 'unknown'):
            raise ValueError('invalid health')
        return 'success', health
    except Exception:
        return 'failure', 'unknown'


def main():
    if (os.environ.get('GITHUB_EVENT_NAME') not in ('schedule', 'workflow_dispatch')
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388'
            or os.environ.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED') != 'true'):
        print('Google monitor blocked.', file=sys.stderr)
        return 1
    try:
        token, chat = telegram_report.preflight_sensitive()
        creds = [os.environ.pop(key, '') for key in
                 ('SCM_WM_GOOGLE_CLIENT_ID', 'SCM_WM_GOOGLE_CLIENT_SECRET', 'SCM_WM_GOOGLE_REFRESH_TOKEN')]
        connection, health = monitor(creds)
        descriptions = {
            'healthy': 'по доступным данным обработана без ошибок',
            'missing': 'целевая карта не найдена в списке выбранного ресурса',
            'error': 'API сообщает об ошибках обработки',
            'pending': 'обработка ожидается',
            'unknown': 'состояние неизвестно',
        }
        text = ('Google Search Console: чтение ' + ('выполнено' if connection == 'success' else 'не удалось') +
                '; sitemap: ' + descriptions[health] + '. Сведения могут запаздывать; '
                'эта проверка не подтверждает индексацию и не изменяет Google.')
        telegram_report.send_sensitive_text(text, token, chat)
        if connection != 'success':
            print('::error title=Google Search Console monitor::source_unavailable; private_notice_confirmed', file=sys.stderr)
            return 1
        print('::notice title=Google Search Console monitor::private_delivery_confirmed; google_writes=0')
        return 0
    except Exception:
        print('::error title=Google Search Console monitor::report_or_delivery_unconfirmed', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
