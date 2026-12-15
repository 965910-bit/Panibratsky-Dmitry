#!/usr/bin/env python3
"""Напоминание о незакрытых пунктах в приватный отчётный чат Telegram.

Читает audit/ОТКРЫТЫЕ-ПУНКТЫ.csv и при наличии строк со статусом «открыто»
отправляет короткое напоминание через telegram_report.send — только в
подтверждённый личный чат владельца. Если незакрытых пунктов нет, сообщение
не отправляется и сеть Telegram не используется.

Числа открытых PR и issues дополнительно берутся из GitHub API, когда задан
GITHUB_TOKEN; ошибка чтения API не считается сбоем доставки и просто
опускает строку со счётчиками.

Переменные окружения:
  OPEN_ITEMS_CSV   — путь к CSV (по умолчанию audit/ОТКРЫТЫЕ-ПУНКТЫ.csv);
  GITHUB_TOKEN, GITHUB_REPOSITORY — необязательные счётчики PR/issues.
"""
import csv
import datetime
import os
import pathlib
import re
import sys
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import telegram_report

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_CSV = ROOT / 'audit' / 'ОТКРЫТЫЕ-ПУНКТЫ.csv'
OPEN_STATUS = 'открыто'
MAX_ITEMS = 20
COLUMNS = ('status', 'item', 'owner_action', 'added')


def load_open_items(path=None):
    """Return open items as dicts; a missing or malformed file fails closed."""
    csv_path = pathlib.Path(path or os.environ.get('OPEN_ITEMS_CSV') or DEFAULT_CSV)
    try:
        with csv_path.open(encoding='utf-8', newline='') as handle:
            rows = list(csv.DictReader(handle, delimiter=';'))
    except (OSError, UnicodeError, csv.Error) as error:
        raise SystemExit(f'не удалось прочитать {csv_path.name}: {error}') from None
    items = []
    for number, row in enumerate(rows, 2):
        if not row or any(key not in row for key in COLUMNS):
            raise SystemExit(f'{csv_path.name}: строка {number} без обязательных полей')
        status = (row['status'] or '').strip().casefold()
        if not status:
            continue
        if status == OPEN_STATUS:
            item = (row['item'] or '').strip()
            if item:
                items.append({'item': item,
                              'owner_action': (row['owner_action'] or '').strip(),
                              'added': (row['added'] or '').strip()})
        elif status != 'закрыто':
            raise SystemExit(f'{csv_path.name}: строка {number} — неизвестный статус')
    return items


def github_open_counts(token, repository):
    """Return (open_prs, open_issues) or None; never raises, never logs secrets."""
    if not token or not repository or not re.fullmatch(r'[\w.-]+/[\w.-]+', repository):
        return None
    headers = {'Authorization': f'Bearer {token}',
               'Accept': 'application/vnd.github+json',
               'User-Agent': 'scm-open-items-reminder'}
    try:
        def fetch(path):
            request = urllib.request.Request(
                f'https://api.github.com/repos/{repository}{path}', headers=headers)
            with urllib.request.urlopen(request, timeout=15) as response:
                import json
                payload = json.loads(response.read(65536))
            if not isinstance(payload, list):
                raise ValueError('unexpected payload')
            return payload

        pulls = fetch('/pulls?state=open&per_page=100')
        issues = [entry for entry in fetch('/issues?state=open&per_page=100')
                  if 'pull_request' not in entry]
        return len(pulls), len(issues)
    except Exception:  # noqa: BLE001 - счётчики не должны ломать доставку
        return None


def build_message(items, counts, today=None):
    """Compose the reminder; items is non-empty (caller guarantees it)."""
    stamp = (today or datetime.date.today()).strftime('%d.%m.%Y')
    lines = [f'🔔 Напоминание: незакрытые пункты на {stamp}', '',
             f'Открыто пунктов: {len(items)}']
    for number, entry in enumerate(items[:MAX_ITEMS], 1):
        action = f" — {entry['owner_action']}" if entry['owner_action'] else ''
        lines.append(f"{number}. {entry['item']}{action}")
    if len(items) > MAX_ITEMS:
        lines.append(f'… и ещё {len(items) - MAX_ITEMS} (см. audit/ОТКРЫТЫЕ-ПУНКТЫ.csv)')
    if counts is not None:
        pulls, issues = counts
        lines += ['', f'Открытых PR: {pulls}; открытых issues: {issues} (внешние мониторы).']
    lines += ['', 'Свод-файл: ЕДИНЫЙ-СПИСОК-ЗАДАЧ-2026-12-15.xlsx (в этом чате).',
              'Закрытый пункт помечать статусом «закрыто» в audit/ОТКРЫТЫЕ-ПУНКТЫ.csv.']
    return '\n'.join(lines)


def main():
    items = load_open_items()
    counts = github_open_counts(os.environ.get('GITHUB_TOKEN', ''),
                                os.environ.get('GITHUB_REPOSITORY', ''))
    if not items and not counts:
        print('незакрытых пунктов и открытых PR нет — напоминание не отправляется')
        return 0
    if not items and counts and counts[0] == 0:
        print('незакрытых пунктов нет — напоминание не отправляется')
        return 0
    message = build_message(items, counts)
    telegram_report.send(message)
    print(f'напоминание отправлено: пунктов {len(items)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
