#!/usr/bin/env python3
"""Check report-gate configuration without collecting or sending reports.

A private Telegram chat type is not proof of its owner's identity. A successful
check does not prove data-source access, delivery, or possession of a matching
private key. No token, identifier, provider response, or account data is logged.
"""
import os
import sys

import telegram_report


def evaluate(env, *, verify=None):
    """Return fixed categories only; getChat is the only external request."""
    verify = verify or telegram_report.verify_private
    token = env.get('TELEGRAM_REPORT_BOT_TOKEN', '')
    chat = env.get('TELEGRAM_REPORT_CHAT_ID', '')
    try:
        token, chat = telegram_report.credentials(token, chat)
    except telegram_report.TelegramError:
        return {'chat': 'not_configured', 'private_gate': 'blocked', 'demand_gate': 'blocked'}

    def approved(check):
        try:
            check(token, chat, env=env)
            return True
        except telegram_report.TelegramError:
            return False

    private = approved(telegram_report.verify_sensitive_approval)
    demand = approved(telegram_report.verify_demand_approval)
    if not private and not demand:
        return {'chat': 'not_checked', 'private_gate': 'blocked', 'demand_gate': 'blocked'}
    try:
        verify(token, chat)
    except Exception:
        return {'chat': 'unconfirmed', 'private_gate': 'blocked', 'demand_gate': 'blocked'}
    return {'chat': 'private_type_confirmed',
            'private_gate': 'configured' if private else 'blocked',
            'demand_gate': 'configured' if demand else 'blocked'}


def main():
    if (os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388'
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_EVENT_NAME') not in ('schedule', 'workflow_dispatch')):
        print('Automation readiness blocked.', file=sys.stderr)
        return 1
    try:
        state = evaluate(os.environ)
    except Exception:
        print('::error title=Automation readiness::configuration_check_failed', file=sys.stderr)
        return 1
    print('::notice title=Automation readiness::chat=%s; private_gate=%s; demand_gate=%s; '
          'delivery_and_key_not_tested' % (state['chat'], state['private_gate'], state['demand_gate']))
    if state['private_gate'] != 'configured' or state['demand_gate'] != 'configured':
        print('::warning title=Automatic reports::one or more report gates are not confirmed; '
              'no report was collected or sent')
    return 0


if __name__ == '__main__':
    sys.exit(main())
