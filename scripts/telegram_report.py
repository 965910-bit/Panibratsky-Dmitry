#!/usr/bin/env python3
"""Send plain-text reports only to the explicitly configured private Telegram chat.

The report-specific bot and numeric chat ID are required. Before any report is
sent, Telegram must confirm that the configured ID is a private chat; a group,
channel, username, missing secret, or unverifiable response fails closed. This
checks chat type, not who owns the account. No token, chat ID, or API response is
printed. Delivery can be uncertain if the connection fails after a send.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request

API = 'https://api.telegram.org/bot{token}/{method}'
LIMIT = 3900
MAX_RESPONSE = 65536


class TelegramError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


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


def credentials(token=None, chat=None):
    """Read dedicated report credentials; never fall back to a public channel."""
    if token is None:
        token = os.environ.get('TELEGRAM_REPORT_BOT_TOKEN', '')
    if chat is None:
        chat = os.environ.get('TELEGRAM_REPORT_CHAT_ID', '')
    # Besides catching missing values, these constraints prevent a credential
    # from changing the API host, path or query. Private user IDs are positive.
    if (not isinstance(token, str) or
            not re.fullmatch(r'[0-9]{1,20}:[A-Za-z0-9_-]{1,128}', token) or
            not isinstance(chat, str) or not re.fullmatch(r'[1-9][0-9]{0,19}', chat)):
        raise TelegramError('неверные или отсутствующие настройки личного Telegram')
    return token, chat


def _request(method, token, body, opener=None):
    if method not in ('getChat', 'sendMessage'):
        raise TelegramError('неподдерживаемый запрос Telegram')
    request = urllib.request.Request(
        API.format(token=token, method=method),
        data=json.dumps(body, ensure_ascii=False).encode('utf-8'), method='POST',
        headers={'Content-Type': 'application/json'})
    open_request = opener or urllib.request.build_opener(NoRedirect).open
    try:
        with open_request(request, timeout=20) as response:
            raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise TelegramError('ответ Telegram слишком велик')
        payload = json.loads(raw)
    except (urllib.error.URLError, TimeoutError, OSError, UnicodeError, ValueError):
        # The request URL contains the bot token. Never echo a URL, exception,
        # API response or chat ID; on a failed write delivery may be unknown.
        raise TelegramError('не удалось подтвердить ответ Telegram') from None
    if not isinstance(payload, dict) or payload.get('ok') is not True:
        raise TelegramError('Telegram отклонил запрос')
    return payload.get('result')


def _is_private_chat(value, chat):
    return (isinstance(value, dict) and value.get('type') == 'private'
            and type(value.get('id')) is int and str(value['id']) == chat)


def verify_private(token=None, chat=None, *, opener=None):
    """Check the configured destination without sending a message."""
    token, chat = credentials(token, chat)
    result = _request('getChat', token, {'chat_id': chat}, opener)
    if not _is_private_chat(result, chat):
        raise TelegramError('не подтверждён личный чат Telegram')


def send(text, token=None, chat=None, *, opener=None):
    token, chat = credentials(token, chat)
    if not isinstance(text, str) or not text.strip():
        raise TelegramError('пустое сообщение')
    verify_private(token, chat, opener=opener)
    sent = 0
    for part in chunks(text):
        result = _request('sendMessage', token,
                          {'chat_id': chat, 'text': part, 'disable_web_page_preview': True}, opener)
        if (not isinstance(result, dict) or type(result.get('message_id')) is not int
                or result['message_id'] < 1 or not _is_private_chat(result.get('chat'), chat)):
            raise TelegramError('доставка в личный чат не подтверждена')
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
        print('Отчёт не отправлен или доставка не подтверждена: ' + str(error), file=sys.stderr)
        return 1
    print('Подтверждено сообщений: %d' % count)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
