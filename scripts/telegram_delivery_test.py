#!/usr/bin/env python3
"""Send one neutral, owner-approved connectivity test to the existing private chat.

This is an explicit manual test, not an analytics or search report. It never
prints credentials or provider responses. An error after sending is ambiguous:
reconcile with the recipient before any new test; never automatically retry.
"""
import hashlib
import hmac
import os
import re
import sys

import telegram_report

REPOSITORY_ID = '1102759388'
MESSAGE = 'SCM News: проверка связи. Это тестовое сообщение без отчётов и секретов.'


def recipient_binding(token, chat, run_id):
    """A run-specific, keyed commitment; never publish the ID or token itself."""
    token, chat = telegram_report.credentials(token, chat)
    if not isinstance(run_id, str) or not re.fullmatch(r'[1-9][0-9]{0,19}', run_id):
        raise ValueError('invalid run identity')
    message = b'scm-private-recipient-test-v1\0' + run_id.encode('ascii') + b'\0' + chat.encode('ascii')
    return hmac.new(token.encode('utf-8'), message, hashlib.sha256).hexdigest()


def main():
    if (os.environ.get('GITHUB_REPOSITORY_ID') != REPOSITORY_ID
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or os.environ.get('GITHUB_RUN_ATTEMPT') != '1'
            or os.environ.get('DELIVERY_TEST_AUTHORIZED') != 'true'):
        print('Telegram delivery test blocked.', file=sys.stderr)
        return 1
    try:
        # A short fixed message guarantees a single sendMessage call. send()
        # first verifies that the existing configured destination is private.
        if len(telegram_report.chunks(MESSAGE)) != 1:
            raise ValueError('test message must fit in one part')
        token, chat = telegram_report.credentials()
        binding = recipient_binding(token, chat, os.environ.get('GITHUB_RUN_ID', ''))
        count = telegram_report.send(MESSAGE, token=token, chat=chat)
        if type(count) is not int or count != 1:
            raise ValueError('delivery not confirmed')
    except Exception:
        print('::error title=Telegram delivery test::delivery_unconfirmed; '
              'reconcile_before_any_new_test', file=sys.stderr)
        return 1
    print('::notice title=Telegram delivery test::telegram_accepted_one_test_message; '
          'owner_receipt_not_verified; no_reports_collected; recipient_binding=' + binding)
    return 0


if __name__ == '__main__':
    sys.exit(main())
