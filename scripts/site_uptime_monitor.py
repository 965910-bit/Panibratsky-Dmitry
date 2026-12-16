#!/usr/bin/env python3
"""Probe the homepage from one region and notify only a verified private chat."""
import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from live_seo_issue import REPOSITORY_ID
import telegram_report

URL = 'https://scm-news.ru/'
CABINET_URL = URL.rstrip('/') + '/cabinet.html'
STATE_NAME = 'homepage-uptime-state.json'
OUTAGE = ('SCM News: три проверки главной страницы из одного региона GitHub Actions '
          'не получили ожидаемый ответ. Это не доказывает глобальную недоступность. '
          'Следующая проверка запланирована примерно через 15 минут.')
RECOVERED = ('SCM News: главная страница снова отвечает из региона GitHub Actions. '
             'Эта проверка не подтверждает доступность во всех регионах.')


class MonitorError(Exception):
    pass


def _probe_one(url):
    # Probe with the same compression header browsers send, because a worker
    # bug that wrapped decoded bodies in origin content-encoding headers
    # blanked pages while identity probes still passed.
    req = urllib.request.Request(
        url, headers={'User-Agent': 'SCM-News-Availability-Monitor/1.0',
                      'Accept': 'text/html', 'Accept-Encoding': 'gzip'})
    name = url.rsplit('/', 1)[-1] or 'home'
    try:
        with urllib.request.build_opener(telegram_report.NoRedirect).open(req, timeout=15) as response:
            if response.status != 200 or response.headers.get_content_type() != 'text/html':
                print(f'::notice title=Probe {name}::status={response.status}; not_html')
                return False
            raw = response.read(1048576)
            # A browser stops reading at content-length: a mismatch with the
            # bytes on the wire truncates the page (the blank-screen bug).
            cl = response.headers.get('content-length')
            wire_ok = True
            if cl is not None:
                try:
                    wire_ok = int(cl) == len(raw)
                except ValueError:
                    wire_ok = False
            enc = (response.headers.get('content-encoding') or '').lower()
            body = raw
            if enc in ('gzip', 'x-gzip'):
                import gzip as _gzip
                try:
                    body = _gzip.decompress(raw)
                except Exception:
                    print(f'::notice title=Probe {name}::enc=gzip; undecodable; wire={len(raw)}')
                    return False
            content = body.lower()
            ok = wire_ok and (b'<html' in content or b'<!doctype html' in content)
            print(f'::notice title=Probe {name}::enc={enc or "none"}; cl={cl or "none"}; '
                  f'wire={len(raw)}; body={len(body)}; wire_ok={str(wire_ok).lower()}; '
                  f'cf={response.headers.get("cf-cache-status", "-")}; '
                  f'age={response.headers.get("age", "-")}; ok={str(ok).lower()}')
            return ok
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        print(f'::notice title=Probe {name}::error={type(exc).__name__}')
        return False


def probe():
    # The cabinet loads as often as the homepage and used to fail unnoticed:
    # both URLs must answer, or the visitor experience is "opens every other time".
    return all(_probe_one(url) for url in (URL, CABINET_URL))


def availability(*, check=probe, wait=time.sleep):
    for attempt in range(3):
        if check():
            return True
        if attempt < 2:
            wait(8)
    return False


def recipient_fingerprint(token, chat):
    """Cache no bot token or chat ID, even in a public repository's cache."""
    return hmac.new(token.encode('utf-8'), b'scm-uptime-v1\0' + chat.encode('ascii'),
                    hashlib.sha256).hexdigest()


def read_state(path, fingerprint):
    try:
        if not path.exists():
            return False, 'missing'
        raw = path.read_bytes()
        if len(raw) > 512:
            return False, 'invalid'
        data = json.loads(raw)
        if (not isinstance(data, dict) or set(data) != {'version', 'recipient', 'alerted'}
                or type(data['version']) is not int or data['version'] != 1
                or type(data['alerted']) is not bool
                or not isinstance(data['recipient'], str) or len(data['recipient']) != 64
                or any(c not in '0123456789abcdef' for c in data['recipient'])):
            return False, 'invalid'
        if not hmac.compare_digest(data['recipient'], fingerprint):
            return False, 'recipient_changed'
        return data['alerted'], 'restored'
    except (OSError, ValueError, UnicodeError):
        return False, 'invalid'


def write_state(path, fingerprint, alerted):
    body = (json.dumps({'version': 1, 'recipient': fingerprint, 'alerted': alerted},
                       separators=(',', ':')) + '\n').encode('utf-8')
    try:
        if path.exists() and path.read_bytes() == body:
            return False
    except OSError:
        pass
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
            temporary = file.name
            file.write(body)
        os.replace(temporary, path)
        return True
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def sync_alert(available, path, token, chat, *, verify, send):
    if type(available) is not bool:
        raise MonitorError('uncertain availability')
    token, chat = telegram_report.credentials(token, chat)
    fingerprint = recipient_fingerprint(token, chat)
    previously_alerted, state_status = read_state(path, fingerprint)
    if not available and not previously_alerted:
        if send(OUTAGE, token=token, chat=chat) != 1:
            raise MonitorError('alert delivery not confirmed')
        action, alerted = 'sent', True
    elif available and previously_alerted:
        if send(RECOVERED, token=token, chat=chat) != 1:
            raise MonitorError('recovery delivery not confirmed')
        action, alerted = 'recovered', False
    else:
        # Read-only preflight, including on healthy runs: no test message.
        verify(token, chat)
        action, alerted = ('ready', False) if available else ('already_alerted', True)
    changed = write_state(path, fingerprint, alerted)
    return action, state_status, changed


def main():
    if (os.environ.get('GITHUB_EVENT_NAME') not in ('workflow_dispatch', 'schedule')
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_REPOSITORY_ID') != str(REPOSITORY_ID)):
        print('Blocked.', file=sys.stderr)
        return 1
    up = None
    try:
        up = availability()
        runner_temp = os.environ.get('RUNNER_TEMP', '')
        if not runner_temp or not Path(runner_temp).is_dir():
            raise MonitorError('temporary state directory is unavailable')
        token, chat = telegram_report.credentials()
        action, state_status, changed = sync_alert(
            up, Path(runner_temp) / STATE_NAME, token, chat,
            verify=telegram_report.verify_private, send=telegram_report.send)
        if changed and os.environ.get('GITHUB_OUTPUT'):
            with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
                output.write('state_changed=true\n')
        print('::notice title=Site availability (home+cabinet)::reachable=' + str(up).lower()
              + '; private_notification=' + action + '; state=' + state_status
              + '; single_region_periodic; not_sla')
        return 0 if up else 1
    except Exception:
        # A failed alert is not evidence that the homepage probe also failed.
        detail = ('probe_failed; availability_unknown' if up is None
                  else 'private_notification_failed; reachable=' + str(up).lower())
        print('::error title=Homepage availability::' + detail, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
