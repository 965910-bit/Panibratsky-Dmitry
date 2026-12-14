#!/usr/bin/env python3
"""Daily topic counters for the news feed — the memory behind weekly trends.

Each collection run records how many new items arrived per canonical topic
and source under today's date in data/news-topic-history.json (committed with
the feed via the protected publication path). The digest reads it back to
compare the last 7 days with the previous 7. Read/write of local JSON only.

Usage: news_topic_history.py PREV.json NEW.json HISTORY.json
"""
import json
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from news_categories import normalize_category


def fresh_items(prev, new):
    prev_links = {x.get('link') for x in prev if isinstance(x, dict)}
    return [x for x in new if isinstance(x, dict) and x.get('link') and x['link'] not in prev_links]


def update_history(history, day, fresh):
    if not fresh and day not in history:
        # A day without new items leaves no trace: weekly sums treat a
        # missing day as zero, and the publication route stays quiet.
        return history
    entry = history.get(day, {'new': 0, 'topics': {}, 'sources': {}})
    topics = Counter(entry.get('topics') or {})
    sources = Counter(entry.get('sources') or {})
    for item in fresh:
        topics[normalize_category(item.get('category'), item.get('title'))] += 1
        sources[str(item.get('source') or '—')] += 1
    history[day] = {'new': entry.get('new', 0) + len(fresh),
                    'topics': dict(topics), 'sources': dict(sources)}
    return history


def _sum_topics(history, start, end):
    total = Counter()
    for day, entry in history.items():
        try:
            d = date.fromisoformat(day)
        except ValueError:
            continue
        if start <= d <= end:
            total.update(entry.get('topics') or {})
    return total


def weekly_trends(history, today=None):
    """Lines comparing topic volume of the last 7 days vs the previous 7."""
    today = today or date.today()
    last = _sum_topics(history, today - timedelta(days=6), today)
    prev = _sum_topics(history, today - timedelta(days=13), today - timedelta(days=7))
    if sum(last.values()) < 3:
        return []
    lines = []
    topics = sorted(set(last) | set(prev), key=lambda t: -(last.get(t, 0) - prev.get(t, 0)))
    for topic in topics:
        delta = last.get(topic, 0) - prev.get(topic, 0)
        if abs(delta) >= 3:
            lines.append(f"  {'↑' if delta > 0 else '↓'} {topic}: {prev.get(topic, 0)} → {last.get(topic, 0)} за неделю ({delta:+d})")
    return lines


def _load(path, default):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def main(argv):
    if len(argv) != 3:
        print('usage: news_topic_history.py PREV.json NEW.json HISTORY.json', file=sys.stderr)
        return 2
    prev = _load(argv[0], [])
    new = _load(argv[1], [])
    history = _load(argv[2], {})
    history = update_history(history, date.today().isoformat(), fresh_items(prev, new))
    Path(argv[2]).write_text(json.dumps(history, ensure_ascii=False, indent=1, sort_keys=True) + '\n', encoding='utf-8')
    print(f'History updated: {argv[2]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
