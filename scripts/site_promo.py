"""Promote site updates into the Telegram channel via the review queue.

Every post travels the approved path: POST /intake of the telegram-review
Worker -> draft in the reviewer's personal chat with @scm_gerasimov_review_bot
-> reviewer presses "Одобрить" -> the bot publishes to the channel. Nothing
reaches the channel without that confirmation.

Modes:
  update — one combined post for indexable pages changed since a base commit;
  digest — one post summarising pages changed over the last N days.

The Worker keeps a single active draft and a UNIQUE source_url per draft, so
each run submits exactly once with a never-repeated source_url; duplicates
are blocked by the queue itself. State in data/sent_promo.json marks pages
already queued so they are not offered twice.

Sending requires the intake secret of the production telegram-review Worker,
exposed to the job as REVIEW_INTAKE_SECRET (the SCM_INTAKE_SECRET value of the
telegram-review environment, already used by telegram_review_production.yml).
Without it the run previews the post and exits 0 so CI stays green.

Every outbound link carries utm_source=telegram so GA reports the channel as
the traffic source.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE_FILE = ROOT / 'data' / 'sent_promo.json'
# Production telegram-review Worker — the same address and secret that the
# hourly telegram_review_production.yml already uses successfully; override
# the address with the optional REVIEW_INTAKE_URL secret if it ever moves.
DEFAULT_INTAKE_URL = 'https://scm-telegram-review.965910.workers.dev/intake'
MAX_POST_PAGES = 5
MAX_DIGEST_ITEMS = 10
MAX_TEXT = 3000
MAX_TEXT_PLUS_URL = 3800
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


def rel_path(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return path.name


def page_url(path: Path, campaign: str, medium: str) -> str:
    query = urllib.parse.urlencode({
        'utm_source': 'telegram',
        'utm_medium': medium,
        'utm_campaign': campaign,
    })
    return f'https://scm-news.ru/{rel_path(path)}?{query}'


def page_clean_url(path: Path) -> str:
    return f'https://scm-news.ru/{rel_path(path)}'


def build_update_post(pages: list[Path], campaign: str) -> str:
    selected = pages[:MAX_POST_PAGES]
    if len(selected) == 1:
        path = selected[0]
        lines = [f'📌 Новое на SCM News: {page_title(path)}']
        description = page_description(path)
        if description:
            lines.append('')
            lines.append(description)
        lines.append('')
        lines.append('🔗 ' + page_url(path, campaign, 'post'))
        return '\n'.join(lines)
    lines = [f'📌 Новое на SCM News — {len(selected)} материала:', '']
    for path in selected:
        lines.append('• ' + page_title(path))
        lines.append('  ' + page_url(path, campaign, 'post'))
        lines.append('')
    return '\n'.join(lines).rstrip()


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


def clamp_text(text: str, source_url: str) -> str:
    text = text[:MAX_TEXT]
    overflow = len(text) + len(source_url) - MAX_TEXT_PLUS_URL
    if overflow > 0:
        text = text[:len(text) - overflow]
    return text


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


def map_intake_response(code: int, body: str) -> tuple[str, str]:
    """Map an /intake HTTP status to (status, detail) for report()."""
    if code == 201:
        return 'queued', 'Draft queued'
    if code == 409:
        return 'conflict', 'source_url уже есть или активен другой черновик — /status в боте'
    if code == 503:
        return 'uncertain', 'доставка черновика неопределена — повтор вслепую запрещён, проверьте чат и /status'
    if code in (400, 403):
        return 'error', f'HTTP {code}: {body[:160]}'
    if code == 0:
        return 'retry', body[:160]
    return 'retry', f'HTTP {code}: {body[:120]}'


def submit_intake(text: str, source_url: str) -> tuple[str, str]:
    """Queue one draft on the review Worker. Returns (status, detail).

    status: queued (201), skip (no secret), conflict (409), uncertain (503),
    error (400/403), retry (network/other HTTP).

    The POST itself is performed by scripts/intake_post.mjs with node fetch —
    the same transport telegram-review uses successfully from GitHub Actions.
    """
    secret = os.environ.get('REVIEW_INTAKE_SECRET', '')
    if not secret:
        return 'skip', 'REVIEW_INTAKE_SECRET не задан — показан только превью'
    endpoint = os.environ.get('REVIEW_INTAKE_URL') or DEFAULT_INTAKE_URL
    payload = json.dumps({'text': clamp_text(text, source_url), 'source_url': source_url})
    node = shutil.which('node')
    if not node:
        return 'retry', 'node не найден в PATH'
    env = dict(os.environ, REVIEW_INTAKE_URL=endpoint)
    try:
        proc = subprocess.run(
            [node, str(ROOT / 'scripts' / 'intake_post.mjs')],
            input=payload, capture_output=True, text=True, env=env, timeout=45, cwd=ROOT,
        )
    except (subprocess.TimeoutExpired, OSError) as error:
        return 'retry', f'node transport: {error}'
    try:
        result = json.loads(proc.stdout)
        code = int(result.get('code', 0))
        body = str(result.get('body', ''))
    except (ValueError, TypeError, AttributeError):
        tail = (proc.stderr or proc.stdout or '').strip().replace('\n', ' ')[:160]
        return 'retry', f'node ответ не распознан: {tail}'
    return map_intake_response(code, body)


def emit(message: str, kind: str = 'notice') -> None:
    print(f'::{kind}::{message}')


def report(status: str, detail: str) -> int:
    if status == 'queued':
        emit(f'Черновик поставлен в очередь: {detail}')
        return 0
    if status == 'skip':
        emit(f'{detail}')
        return 0
    if status == 'conflict':
        emit(f'{detail} — пост НЕ отмечен отправленным, повтор при следующем запуске', 'warning')
        return 0
    if status == 'uncertain':
        emit(f'{detail}', 'warning')
        return 0
    if status == 'error':
        emit(f'Ошибка отправки: {detail}', 'error')
        return 1
    emit(f'Отправка не выполнена ({detail}) — превью выше, повтор при следующем запуске', 'warning')
    return 0


def cmd_update(base: str, send: bool, campaign: str) -> int:
    return _promote_pages(changed_pages(base), send, campaign)


def cmd_update_log(days: int, send: bool, campaign: str) -> int:
    return _promote_pages(pages_last_days(days), send, campaign)


def _promote_pages(pages: list[Path], send: bool, campaign: str) -> int:
    if not pages:
        emit('Изменённых индексируемых страниц нет — черновик не требуется')
        return 0
    state = load_state()
    pending = []
    for path in pages:
        key = rel_path(path)
        if key not in state and path.name not in state:
            pending.append(path)
    if not pending:
        emit('Все изменённые страницы уже ставились в очередь')
        return 0
    selected = pending[:MAX_POST_PAGES]
    post = build_update_post(selected, campaign)
    source_url = page_clean_url(selected[0])
    print(post)
    print(f'--- source_url: {source_url} ---')
    print()
    if not send:
        return 0
    status, detail = submit_intake(post, source_url)
    code = report(status, detail)
    if status == 'queued':
        for path in selected:
            state[rel_path(path)] = dt.date.today().isoformat()
        save_state(state)
    return code


def cmd_digest(days: int, send: bool, campaign: str) -> int:
    paths = pages_last_days(days)
    if not paths:
        emit(f'За {days} дн. индексируемых изменений нет — дайджест не требуется')
        return 0
    state = load_state()
    if state.get(campaign):
        emit(f'Дайджест {campaign} уже ставился в очередь')
        return 0
    post = build_digest_post(paths, campaign)
    week = campaign.replace('weekly-digest-', '')
    source_url = 'https://scm-news.ru/?' + urllib.parse.urlencode({'digest': week})
    print(post)
    print(f'--- source_url: {source_url} ---')
    print()
    if not send:
        return 0
    status, detail = submit_intake(post, source_url)
    code = report(status, detail)
    if status == 'queued':
        state[campaign] = dt.date.today().isoformat()
        save_state(state)
    return code


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['update', 'digest'])
    parser.add_argument('--base', default=os.environ.get('PROMO_BASE', ''), help='commit for update mode')
    parser.add_argument('--days', type=int, default=7)
    parser.add_argument('--send', action='store_true')
    parser.add_argument('--campaign', default='')
    args = parser.parse_args()

    if args.mode == 'update':
        campaign = args.campaign or 'site-update-' + dt.date.today().isoformat()
        # Push events give the exact base; schedule/dispatch events retry the
        # last days of changes so a draft blocked by a busy queue is not lost.
        if re.fullmatch(r'[0-9a-f]{7,40}', args.base or '') and any(c != '0' for c in args.base):
            return cmd_update(args.base, args.send, campaign)
        return cmd_update_log(7, args.send, campaign)

    today = dt.date.today()
    iso = today.isocalendar()
    campaign = args.campaign or f'weekly-digest-{today.year}-W{iso.week:02d}'
    return cmd_digest(args.days, args.send, campaign)


if __name__ == '__main__':
    sys.exit(main())
