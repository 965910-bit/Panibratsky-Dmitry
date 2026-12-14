#!/usr/bin/env python3
"""Visible health check for news sources — no more silent stalls.

The feed once looked 'green' for weeks while nothing was collected: direct
sources are paused in code and the mailbox step skipped silently without
credentials. This check turns those states into explicit warnings for the
private Telegram report chat. Read-only; credential values are never printed,
only their presence is tested.

Usage: news_source_health.py NEWS.json ALERTS_SCRATCH.json OUT.txt
OUT.txt is written only when at least one warning exists.
"""
import json
import os
import sys
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

STALE_FEED_DAYS = 14


def build_warnings(*, gmail_configured, direct_sources, feed_items, alerts_count, now=None):
    warnings = []
    if not gmail_configured:
        warnings.append('Google Alerts: креды почты не заданы (GMAIL_USER/GMAIL_PASSWORD) — шаг сбора молча пропускается.')
    elif alerts_count == 0:
        warnings.append('Google Alerts: креды заданы, но сбор дал 0 кандидатов — проверить ящик и доступ IMAP.')
    if direct_sources == 0:
        warnings.append('Прямые RSS/sitemap источники приостановлены в коде (SOURCES=[]) — лента из них не обновляется.')
    dates = []
    for item in feed_items:
        try:
            dt = parsedate_to_datetime(str(item.get('pubDate') or ''))
            if dt:
                dates.append(dt)
        except (TypeError, ValueError):
            continue
    now = now or datetime.now(timezone.utc)
    if dates:
        age = (now - max(dates)).days
        if age > STALE_FEED_DAYS:
            warnings.append(f'Лента устарела: самая свежая публикация — {max(dates).date().isoformat()} ({age} дн. назад).')
    elif feed_items:
        warnings.append('В ленте нет ни одной записи с распознаваемой датой публикации.')
    return warnings


def main(argv, *, env=None):
    if len(argv) != 3:
        print('usage: news_source_health.py NEWS.json ALERTS_SCRATCH.json OUT.txt', file=sys.stderr)
        return 2
    env = os.environ if env is None else env
    feed = []
    try:
        data = json.loads(Path(argv[0]).read_text(encoding='utf-8'))
        if isinstance(data, list):
            feed = [x for x in data if isinstance(x, dict)]
    except (OSError, ValueError):
        feed = []
    alerts_count = 0
    try:
        raw = json.loads(Path(argv[1]).read_text(encoding='utf-8'))
        alerts = raw.get('alerts', []) if isinstance(raw, dict) else raw
        alerts_count = len(alerts) if isinstance(alerts, list) else 0
    except (OSError, ValueError):
        alerts_count = 0
    import_error = False
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import fetch_news
        direct_sources = len(fetch_news.SOURCES)
    except Exception:
        direct_sources = 1  # unknown; reported separately below, never as 'paused'
        import_error = True
    warnings = build_warnings(
        gmail_configured=bool(env.get('GMAIL_USER') and env.get('GMAIL_PASSWORD')),
        direct_sources=direct_sources,
        feed_items=feed, alerts_count=alerts_count)
    if import_error:
        warnings.append('Состояние прямых источников не проверено: сборщик не импортировался в этом окружении.')
    if warnings:
        text = '⚠️ Новости SCM News: диагностика источников\n' + '\n'.join(f'• {w}' for w in warnings) + '\n'
        Path(argv[2]).write_text(text, encoding='utf-8')
        print(f'WARNINGS={len(warnings)}')
    else:
        print('WARNINGS=0')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
