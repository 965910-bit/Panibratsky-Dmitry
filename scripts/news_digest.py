#!/usr/bin/env python3
"""What accumulated in the news feed since the previous snapshot — Telegram report.

Compares the previously committed data/news.json with the freshly collected
one and summarizes: how many items are new, where they came from, which
topics grew, and the freshest headlines. Read-only; no network.

Usage: news_digest.py PREV.json NEW.json OUT.txt
"""
import json
import sys
from collections import Counter
from email.utils import parsedate_to_datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from news_categories import normalize_category


def _items(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, list):
        raise ValueError('news snapshot must be a list')
    return [x for x in data if isinstance(x, dict) and x.get('link')]


def _date(item):
    try:
        dt = parsedate_to_datetime(str(item.get('pubDate') or ''))
        return dt.isoformat()[:10] if dt else ''
    except (TypeError, ValueError):
        return ''


def build_digest(prev, new):
    prev_links = {x['link'] for x in prev}
    fresh = [x for x in new if x['link'] not in prev_links]
    removed = len(prev_links - {x['link'] for x in new})
    lines = ['Новости SCM News: что накопилось']
    lines.append(f"В ленте: {len(new)} записей (было {len(prev)}); новых: {len(fresh)}; ушло из ленты: {removed}.")

    if fresh:
        lines.append('')
        by_source = Counter(str(x.get('source') or '—') for x in fresh)
        lines.append('Новые по источникам: ' + '; '.join(f"{s} — {c}" for s, c in by_source.most_common(6)) + '.')
        by_cat = Counter(normalize_category(x.get('category'), x.get('title')) for x in fresh)
        lines.append('Новые по темам: ' + '; '.join(f"{s} — {c}" for s, c in by_cat.most_common(7)) + '.')

        dated = sorted((x for x in fresh if _date(x)), key=_date, reverse=True)
        if dated:
            lines.append(f"Диапазон дат новых публикаций: {_date(dated[-1])} — {_date(dated[0])}.")
            lines.append('')
            lines.append('Самые свежие заголовки:')
            for x in dated[:8]:
                lines.append(f"• {_date(x)} — {str(x.get('title') or '').strip()} ({x.get('source') or '—'})")
    else:
        lines.append('Новых записей в этом сборе нет: источники не дали ничего сверх уже опубликованного.')

    total_by_source = Counter(str(x.get('source') or '—') for x in new)
    lines.append('')
    lines.append('Состав ленты: ' + '; '.join(f"{s} — {c}" for s, c in total_by_source.most_common(5)) + '.')
    lines.append('Полная лента — data/news.json на сайте; решения по источникам и темам — после этого обзора.')
    return '\n'.join(lines).strip() + '\n'


def main(argv):
    if len(argv) != 3:
        print('usage: news_digest.py PREV.json NEW.json OUT.txt', file=sys.stderr)
        return 2
    prev, new = _items(argv[0]), _items(argv[1])
    text = build_digest(prev, new)
    Path(argv[2]).write_text(text, encoding='utf-8')
    prev_links = {x['link'] for x in prev}
    fresh = sum(1 for x in new if x['link'] not in prev_links)
    print(f'Saved {argv[2]} ({len(text)} chars)')
    print(f'NEW_ITEMS={fresh}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
