"""Promote site updates into the Telegram channel (opt-in audience only).

Modes:
  update — build one post per indexable page changed since a base commit;
  digest — build one post summarising pages changed over the last N days.

Sending requires TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID (bot must be an
administrator of the channel). Without them the run previews the posts and
exits 0 so CI stays green until the owner adds the secrets in GitHub settings.

Every outbound link carries utm_source=telegram so GA reports the channel as
the traffic source. State in data/sent_promo.json prevents duplicate posts.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE_FILE = ROOT / 'data' / 'sent_promo.json'
MAX_POSTS = 5
MAX_DIGEST_ITEMS = 10
TITLE_TAIL = re.compile(r'\s*[|—-]\s*(SCM News|Дмитрий Герасимов).*$')
ROBOTS_RE = re.compile(r'<meta name="robots" content="([^"]*)"', re.I)
TITLE_RE = re.compile(r'<title>([^<]+)</title>', re.I)
DESC_RE = re.compile(r'<meta name="description" content="([^"]*)"', re.I)


def run_git(*args: str) -> str:
    result = subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True, check=True)
    return result.stdout


def is_indexable(path: Path) -> bool:
    if not path.is_file():
        return False
    head = path.read_text(encoding='utf-8', errors='replace')[:8000]
    robots = ROBOTS_RE.search(head)
    if not robots:
        return False
    content = robots.group(1).lower()
    return 'noindex' not in content and 'index' in content


def changed_pages(base: str) -> list[Path]:
    out = run_git('diff', '--name-only', f'{base}..HEAD', '--', '*.html')
    pages = [ROOT / name for name in out.splitlines() if name]
    return [p for p in pages if is_indexable(p)]


def pages_last_days(days: int) -> list[Path]:
    out = run_git('log', f'--since={days} days ago', '--name-only', '--pretty=format:', '--', '*.html')
    seen: list[Path] = []
    for name in out.splitlines():
        name = name.strip()
        if not name:
            continue
        path = ROOT / name
        if path not in seen and is_indexable(path):
            seen.append(path)
    return seen[:MAX_DIGEST_ITEMS]


def page_title(path: Path) -> str:
    text = path.read_text(encoding='utf-8', errors='replace')[:8000]
    match = TITLE_RE.search(text)
    title = match.group(1).strip() if match else path.name
    return TITLE_TAIL.sub('', title).strip()[:200]


def page_description(path: Path) -> str:
    text = path.read_text(encoding='utf-8', errors='replace')[:8000]
    match = DESC_RE.search(text)
    return (match.group(1).strip() if match else '')[:240]


def page_url(path: Path, campaign: str, medium: str) -> str:
    try:
        rel = path.relative_to(ROOT).as_posix()
    except ValueError:
        rel = path.name
    query = urllib.parse.urlencode({
        'utm_source': 'telegram',
        'utm_medium': medium,
        'utm_campaign': campaign,
    })
    return f'https://scm-news.ru/{rel}?{query}'


def build_update_posts(pages: list[Path], campaign: str) -> list[str]:
    posts = []
    for path in pages[:MAX_POSTS]:
        title = page_title(path)
        description = page_description(path)
        lines = [f'📌 Новое на SCM News: {title}']
        if description:
            lines.append('')
            lines.append(description)
        lines.append('')
        lines.append('🔗 ' + page_url(path, campaign, 'post'))
        posts.append('\n'.join(lines))
    return posts


def build_digest_post(paths: list[Path], campaign: str) -> str:
    lines = ['📅 Итоги недели — SCM News', '']
    for path in paths:
        lines.append('• ' + page_title(path))
    lines.append('')
    lines.append('🔗 Все материалы: https://scm-news.ru/?' + urllib.parse.urlencode({
        'utm_source': 'telegram',
        'utm_medium': 'digest',
        'utm_campaign': campaign,
    }))
    return '\n'.join(lines)


def load_state() -> dict:
    if not STATE_FILE.is_file():
        return {}
    try:
        data = json.loads(STATE_FILE.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True), encoding='utf-8')


def send_message(text: str) -> tuple[bool, str]:
    token = os.environ.get('TELEGRAM_BOT_TOKEN', '')
    chat_id = os.environ.get('TELEGRAM_CHAT_ID', '')
    if not token or not chat_id:
        return False, 'skip: TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID не заданы — показан только превью'
    payload = json.dumps({'chat_id': chat_id, 'text': text[:4096], 'disable_web_page_preview': False}).encode('utf-8')
    request = urllib.request.Request(
        f'https://api.telegram.org/bot{token}/sendMessage',
        data=payload,
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            ok = response.getcode() == 200
            return ok, 'sent' if ok else f'http {response.getcode()}'
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return False, f'error: {error}'


def emit(message: str, kind: str = 'notice') -> None:
    print(f'::{kind}::{message}')


def cmd_update(base: str, send: bool, campaign: str) -> int:
    pages = changed_pages(base)
    if not pages:
        emit('Изменённых индексируемых страниц нет — постов не требуется')
        return 0
    state = load_state()
    pending = [p for p in pages if p.name not in state and not (p.parent != ROOT and p.relative_to(ROOT).as_posix() in state)]
    if not pending:
        emit('Все изменённые страницы уже были в рассылке')
        return 0
    posts = build_update_posts(pending, campaign)
    for index, (path, post) in enumerate(zip(pending[:MAX_POSTS], posts), start=1):
        print(f'--- пост {index}/{len(posts)}: {path.relative_to(ROOT)} ---')
        print(post)
        print()
        if send:
            ok, detail = send_message(post)
            if not ok:
                emit(f'Отправка не выполнена ({detail}) — превью выше', 'warning')
                return 0
            key = path.name if path.parent == ROOT else path.relative_to(ROOT).as_posix()
            state[key] = dt.date.today().isoformat()
    if send and posts:
        save_state(state)
        emit(f'Отправлено постов: {len(posts)}')
    return 0


def cmd_digest(days: int, send: bool, campaign: str) -> int:
    paths = pages_last_days(days)
    if not paths:
        emit(f'За {days} дн. индексируемых изменений нет — дайджест не требуется')
        return 0
    state = load_state()
    if state.get(campaign):
        emit(f'Дайджест {campaign} уже отправлялся')
        return 0
    post = build_digest_post(paths, campaign)
    print(post)
    print()
    if send:
        ok, detail = send_message(post)
        if not ok:
            emit(f'Отправка не выполнена ({detail}) — превью выше', 'warning')
            return 0
        state[campaign] = dt.date.today().isoformat()
        save_state(state)
        emit(f'Дайджест {campaign} отправлен')
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['update', 'digest'])
    parser.add_argument('--base', default=os.environ.get('PROMO_BASE', ''), help='commit for update mode')
    parser.add_argument('--days', type=int, default=7)
    parser.add_argument('--send', action='store_true')
    parser.add_argument('--campaign', default='')
    args = parser.parse_args()

    if args.mode == 'update':
        base = args.base
        if not re.fullmatch(r'[0-9a-f]{7,40}', base or '') or set(base) <= {'0'}:
            base = 'HEAD~1'
        campaign = args.campaign or 'site-update-' + dt.date.today().isoformat()
        return cmd_update(base, args.send, campaign)

    today = dt.date.today()
    iso = today.isocalendar()
    campaign = args.campaign or f'weekly-digest-{today.year}-W{iso.week:02d}'
    return cmd_digest(args.days, args.send, campaign)


if __name__ == '__main__':
    sys.exit(main())
