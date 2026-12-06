#!/usr/bin/env python3
"""Send plain-text reports only to the explicitly configured private Telegram chat.

The report-specific bot and numeric chat ID are required. Before any report is
sent, Telegram must confirm that the configured ID is a private chat; a group,
channel, username, missing secret, or unverifiable response fails closed. This
checks chat type, not who owns the account. No token, chat ID, or API response is
printed. Delivery can be uncertain if the connection fails after a send.
"""
import base64
import binascii
import hmac
import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.request

import demand_exports
import report_recipient

API = 'https://api.telegram.org/bot{token}/{method}'
LIMIT = 3900
MAX_RESPONSE = 65536
MAX_DOCUMENT = demand_exports.MAX_EXPORT_BYTES
MAX_SENSITIVE_BUNDLE = 128000


class TelegramError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def chunks(text, limit=LIMIT):
    """Split without losing text; conservatively count UTF-16 code units.

    Telegram uses UTF-16 units in its message entities. Counting them here also
    keeps emoji-heavy plain text within the limit. Prefer line boundaries but
    split a single oversized line if necessary.
    """
    if not isinstance(text, str) or type(limit) is not int or limit < 1:
        raise ValueError('invalid text or limit')
    if not text:
        return ['']
    result = []
    start = 0
    while start < len(text):
        end = start
        units = 0
        while end < len(text):
            width = 2 if ord(text[end]) > 0xFFFF else 1
            if units + width > limit:
                break
            units += width
            end += 1
        if end == start:
            raise ValueError('limit too small for a character')
        if end < len(text):
            boundary = text.rfind('\n', start, end)
            if boundary > start:
                end = boundary + 1
        result.append(text[start:end])
        start = end
    return result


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


def _verify_approved_chat(kind, token=None, chat=None, *, env=None):
    token, chat = credentials(token, chat)
    if not report_recipient.approved(kind, token, chat, env=env):
        raise TelegramError('личный адресат отчётов не подтверждён владельцем')


def verify_demand_approval(token=None, chat=None, *, env=None):
    """Require the owner's separate, tested-recipient approval for query exports."""
    _verify_approved_chat('demand', token, chat, env=env)


def verify_sensitive_approval(token=None, chat=None, *, env=None):
    """Require owner approval bound to the tested chat, not just a chat type."""
    _verify_approved_chat('sensitive', token, chat, env=env)


def preflight_sensitive(token=None, chat=None, *, opener=None):
    """Check approval and private chat before collecting any sensitive report."""
    token, chat = credentials(token, chat)
    verify_sensitive_approval(token, chat)
    verify_private(token, chat, opener=opener)
    return token, chat


def preflight_demand(token=None, chat=None, *, opener=None):
    """Check demand-specific approval and chat type before collecting queries."""
    token, chat = credentials(token, chat)
    verify_demand_approval(token, chat)
    verify_private(token, chat, opener=opener)
    return token, chat


def preflight_existing_provider_action(token=None, chat=None, *, opener=None):
    """Preserve the previous independent gate for workflows that can write.

    Approval for private reports does not itself authorize submissions or other
    changes in a provider account. Those workflows still require the original
    explicit flag and separately configured approved ID, as well as the newer
    binding and private-chat check. Their own action-specific switches also apply.
    """
    token, chat = credentials(token, chat)
    approved_id = os.environ.get('PRIVATE_REPORT_APPROVED_CHAT_ID', '')
    if (os.environ.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED') != 'true'
            or not isinstance(approved_id, str)
            or not re.fullmatch(r'[1-9][0-9]{0,19}', approved_id)
            or not hmac.compare_digest(approved_id, chat)):
        raise TelegramError('нет отдельного подтверждения для действий в кабинете')
    return preflight_sensitive(token, chat, opener=opener)


def _request(method, token, body, opener=None, *, multipart_boundary=None):
    if method not in ('getChat', 'sendMessage', 'sendDocument'):
        raise TelegramError('неподдерживаемый запрос Telegram')
    if multipart_boundary is None:
        data = json.dumps(body, ensure_ascii=False).encode('utf-8')
        content_type = 'application/json'
    else:
        if method != 'sendDocument' or not isinstance(body, bytes):
            raise TelegramError('неверный формат документа')
        data = body
        content_type = 'multipart/form-data; boundary=' + multipart_boundary
    request = urllib.request.Request(
        API.format(token=token, method=method), data=data, method='POST',
        headers={'Content-Type': content_type})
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


def _confirm_message(result, chat):
    if (not isinstance(result, dict) or type(result.get('message_id')) is not int
            or result['message_id'] < 1 or not _is_private_chat(result.get('chat'), chat)):
        raise TelegramError('доставка в личный чат не подтверждена')


def send(text, token=None, chat=None, *, opener=None):
    token, chat = credentials(token, chat)
    if not isinstance(text, str) or not text.strip():
        raise TelegramError('пустое сообщение')
    verify_private(token, chat, opener=opener)
    sent = 0
    for part in chunks(text):
        result = _request('sendMessage', token,
                          {'chat_id': chat, 'text': part, 'disable_web_page_preview': True}, opener)
        _confirm_message(result, chat)
        sent += 1
    return sent


def send_sensitive_text(text, token=None, chat=None, *, opener=None):
    """Send sensitive report text only to the independently approved chat."""
    token, chat = credentials(token, chat)
    verify_sensitive_approval(token, chat)
    return send(text, token, chat, opener=opener)


def _send_json_bytes(content, filename, token, chat, *, opener=None):
    """Common multipart transport; callers validate content and approval first."""
    verify_private(token, chat, opener=opener)
    boundary = 'scm-' + secrets.token_hex(24)
    marker = boundary.encode('ascii')
    if marker in content:
        raise TelegramError('не удалось подготовить документ')
    body = (b'--' + marker + b'\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n'
            + chat.encode('ascii') + b'\r\n--' + marker
            + b'\r\nContent-Disposition: form-data; name="document"; filename="'
            + filename.encode('ascii') + b'"\r\nContent-Type: application/json; charset=utf-8\r\n\r\n'
            + content + b'\r\n--' + marker + b'--\r\n')
    result = _request('sendDocument', token, body, opener, multipart_boundary=boundary)
    _confirm_message(result, chat)
    return 1


def send_document(path, filename, token=None, chat=None, *, opener=None):
    """Send only an approved, validated search export to the private chat."""
    token, chat = credentials(token, chat)
    # The direct Python API must not bypass the CLI's owner-approval check.
    verify_demand_approval(token, chat)
    sources = {'yandex-queries.json': 'yandex', 'google-queries.json': 'google'}
    if filename not in sources:
        raise TelegramError('недопустимое имя документа')
    try:
        payload = demand_exports.read(path, expected_source=sources[filename])
        content = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        if len(content) > MAX_DOCUMENT:
            raise TelegramError('документ слишком велик')
    except (demand_exports.ExportError, UnicodeError, TypeError, ValueError):
        raise TelegramError('не удалось безопасно прочитать документ') from None
    return _send_json_bytes(content, filename, token, chat, opener=opener)


def _valid_envelope(envelope):
    """Accept the exact bounded encryption envelope produced by encrypt()."""
    if (not isinstance(envelope, dict)
            or set(envelope) != {'version', 'cipher', 'key', 'nonce', 'ciphertext'}
            or type(envelope['version']) is not int or envelope['version'] != 1
            or envelope['cipher'] != 'AES-256-GCM+RSA-OAEP-SHA256'):
        return False
    try:
        encoded = [envelope[key] for key in ('key', 'nonce', 'ciphertext')]
        if any(not isinstance(value, str) or len(value) > 90000 for value in encoded):
            return False
        decoded = [base64.b64decode(value, validate=True) for value in encoded]
    except (ValueError, binascii.Error):
        return False
    key, nonce, ciphertext = decoded
    return 384 <= len(key) <= 1024 and len(nonce) == 12 and 16 <= len(ciphertext) <= 65552


def send_encrypted_bundle(kind, envelopes, token=None, chat=None, *, opener=None):
    """Send only the fixed encrypted backup/report formats to an approved chat.

    The envelope validator checks structure and bounds; it cannot prove that an
    arbitrary caller really encrypted its data. Callers must use encrypt().
    """
    token, chat = credentials(token, chat)
    verify_sensitive_approval(token, chat)
    formats = {
        'promotion_snapshot': ('promotion-snapshot-encrypted.json', {'snapshot', 'workbook'}),
        'ga4_config_backup': ('ga4-config-backup-encrypted.json', {'backup'}),
    }
    if kind not in formats or not isinstance(envelopes, dict):
        raise TelegramError('неподдерживаемый тип документа')
    filename, required = formats[kind]
    if set(envelopes) != required or not all(_valid_envelope(value) for value in envelopes.values()):
        raise TelegramError('неверный формат зашифрованного документа')
    content = json.dumps({'schema': 1, 'kind': kind, **envelopes},
                         ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(content) > MAX_SENSITIVE_BUNDLE:
        raise TelegramError('документ слишком велик')
    return _send_json_bytes(content, filename, token, chat, opener=opener)


def main(argv):
    from pathlib import Path
    try:
        if argv == ['--check-demand-approval']:
            preflight_demand()
            print('Тип личного чата и подтверждение адресата проверены; сообщение не отправлялось.')
            return 0
        sensitive = bool(argv and argv[0] == '--require-sensitive-approval')
        if sensitive:
            verify_sensitive_approval()
            argv = argv[1:]
        elif argv and argv[0] == '--require-demand-approval':
            verify_demand_approval()
            argv = argv[1:]
        is_document = len(argv) == 3 and argv[0] == '--document'
        if not (len(argv) == 1 or (is_document and not sensitive)):
            print('usage: telegram_report.py [--require-demand-approval|--require-sensitive-approval] message.txt | --document file.json name.json',
                  file=sys.stderr)
            return 2
        if is_document:
            count = send_document(argv[1], argv[2])
        else:
            text = Path(argv[0]).read_text(encoding='utf-8')
            count = send_sensitive_text(text) if sensitive else send(text)
    except (TelegramError, OSError, UnicodeError):
        # Never echo the file path or provider response into a public run log.
        print('Отчёт не отправлен или доставка не подтверждена.', file=sys.stderr)
        return 1
    print('Подтверждено сообщений: %d' % count)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
