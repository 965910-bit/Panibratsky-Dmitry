#!/usr/bin/env python3
"""Send a plain-text report to Telegram, safely.

No parse_mode: the message carries query text typed by strangers, and every
formatting mode turns some of that text into markup or a command. Plain text
cannot be injected into.

Telegram caps a message at 4096 characters; longer reports are split at line
boundaries and sent in order.
"""
import json
import os
import sys
import urllib.error
import urllib.request

API = 'https://api.telegram.org/bot{token}/sendMessage'
LIMIT = 3900  # a little under 4096 so a split never lands mid-tag


class TelegramError(Exception):
    pass


def chunks(text, limit=LIMIT):
    """Split on line boundaries, never inside a line."""
    out, current = [], ''
    for line in text.splitlines():
        candidate = (current + '\n' + line) if current else line
        if len(candidate) > limit:
            if current:
                out.append(current)
            current = line[:limit]
        else:
            current = candidate
    if current:
        out.append(current)
    return out or ['']


def send(text, token=None, chat=None, *, opener=urllib.request.urlopen):
    token = (
        token
        or os.environ.get('TELEGRAM_REPORT_BOT_TOKEN')
        or os.environ.get('TELEGRAM_BOT_TOKEN', '')
    )
    chat = (
        chat
        or os.environ.get('TELEGRAM_REPORT_CHAT_ID')
        or os.environ.get('TELEGRAM_CHAT_ID', '')
    )
    if not token or not chat:
        raise TelegramError('нет TELEGRAM_REPORT_BOT_TOKEN или TELEGRAM_REPORT_CHAT_ID')
    if not isinstance(text, str) or not text.strip():
        raise TelegramError('пустое сообщение')
    sent = 0
    for part in chunks(text):
        body = json.dumps({'chat_id': chat, 'text': part,
                           'disable_web_page_preview': True}).encode('utf-8')
        request = urllib.request.Request(
            API.format(token=token), data=body, method='POST',
            headers={'Content-Type': 'application/json'})
        try:
            with opener(request, timeout=20) as response:
                payload = json.loads(response.read(65536))
        except urllib.error.HTTPError as error:
            # Never echo the URL: it contains the token.
            raise TelegramError('Telegram ответил HTTP %d' % error.code) from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            raise TelegramError('не удалось связаться с Telegram') from None
        if not isinstance(payload, dict) or payload.get('ok') is not True:
            raise TelegramError('Telegram отклонил сообщение')
        sent += 1
    return sent


def main(argv):
    if len(argv) != 1:
        print('usage: telegram_report.py message.txt', file=sys.stderr)
        return 2
    from pathlib import Path
    path = Path(argv[0])
    if not path.exists():
        print('нет файла: ' + str(path), file=sys.stderr)
        return 2
    try:
        count = send(path.read_text(encoding='utf-8'))
    except TelegramError as error:
        print('Отчёт не отправлен: ' + str(error), file=sys.stderr)
        return 1
    print('Отправлено сообщений: %d' % count)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
