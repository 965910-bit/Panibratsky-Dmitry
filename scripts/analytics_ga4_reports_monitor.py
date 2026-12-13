#!/usr/bin/env python3
"""Weekly read-only GA4 report monitoring; send outcomes only privately."""
import os
import sys
import telegram_report
from analytics_ga4_reports_diagnostic import REPORT_GOALS, inspect, private_summary

FAILURE = ('Не удалось проверить отчёты GA4. Причина не установлена; '
           'данные отсутствуют или недоступны. Настройки GA4 не изменялись.')


def monitor(admin, report, *, read=inspect):
    try:
        result = read(admin, report)
        if (not isinstance(result, dict) or not isinstance(result.get('observed'), list)
                or any(name not in REPORT_GOALS for name in result['observed'])
                or any(type(result.get(key)) is not bool for key in ('page_view_observed', 'thresholded', 'sampled'))):
            raise ValueError('invalid report')
        return 'success', result
    except Exception:
        return 'failure', None


def main():
    if (os.environ.get('GITHUB_EVENT_NAME') not in ('workflow_dispatch', 'schedule')
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388'
            or os.environ.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED') != 'true'):
        print('Monitor blocked.', file=sys.stderr)
        return 1
    try:
        token, chat = telegram_report.preflight_sensitive()
        admin = [os.environ.pop(k, '') for k in ('SCM_GA4_CLIENT_ID', 'SCM_GA4_CLIENT_SECRET', 'SCM_GA4_REFRESH_TOKEN')]
        report = [os.environ.pop(k, '') for k in ('SCM_GA4_REPORT_CLIENT_ID', 'SCM_GA4_REPORT_CLIENT_SECRET', 'SCM_GA4_REPORT_REFRESH_TOKEN')]
        status, result = monitor(admin, report)
        telegram_report.send_sensitive_text(private_summary(result) if result is not None else FAILURE, token, chat)
        if status != 'success':
            print('::error title=GA4 weekly report::source_unavailable; private_notice_confirmed; ga4_writes=0', file=sys.stderr)
            return 1
        print('::notice title=GA4 weekly report::private_delivery_confirmed; ga4_writes=0')
        return 0
    except Exception:
        print('::error title=GA4 weekly report::report_or_delivery_unconfirmed; ga4_writes=0', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
