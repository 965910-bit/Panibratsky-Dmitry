#!/usr/bin/env python3
"""What accumulated in the news feed since the previous snapshot — Telegram report.

Compares the previously committed data/news.json with the freshly collected
one and summarizes: how many items are new, where they came from, which
topics grew, and the freshest headlines. Read-only; no network.

Usage: news_digest.py PREV.json NEW.json OUT.txt
"""
import datetime
import json
import re
import sys
from collections import Counter
from email.utils import parsedate_to_datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from news_categories import normalize_category
from news_topic_history import weekly_trends


def _items(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, list):
        raise ValueError('news snapshot must be a list')
    return [x for x in data if isinstance(x, dict) and x.get('link')]


def _date(item):
    raw = str(item.get('pubDate') or '')
    try:
        dt = parsedate_to_datetime(raw)
        if dt:
            return dt.isoformat()[:10]
    except (TypeError, ValueError):
        pass
    # Sitemap-collected pages carry ISO dates (or free text); RSS carries
    # RFC 822. Accept an ISO date prefix, then the collection stamp.
    for value in (raw, str(item.get('collected_at') or '')):
        match = re.match(r'(\d{4}-\d{2}-\d{2})', value)
        if match:
            return match.group(1)
    return ''


_STOP = {'и', 'в', 'на', 'по', 'с', 'для', 'от', 'до', 'не', 'что', 'как', 'из', 'у', 'о', 'об', 'за', 'при', 'это'}


def _tokens(item):
    text = re.sub(r'[^\w\s]', ' ', str(item.get('title') or '').lower())
    return {t for t in text.split() if len(t) > 3 and t not in _STOP}


def cluster_fresh(items):
    """Group near-duplicate reprints of one event: title Jaccard >= 0.6, dates within 3 days."""
    clusters = []
    for item in sorted(items, key=_date, reverse=True):
        toks = _tokens(item)
        placed = False
        for cluster in clusters:
            head = cluster[0]
            head_toks = _tokens(head)
            union = toks | head_toks
            sim = len(toks & head_toks) / len(union) if union else 0
            d1, d2 = _date(item), _date(head)
            close_dates = (not d1 or not d2 or abs((datetime.date.fromisoformat(d1) - datetime.date.fromisoformat(d2)).days) <= 3)
            if sim >= 0.6 and close_dates:
                cluster.append(item)
                placed = True
                break
        if not placed:
            clusters.append([item])
    return clusters


_CORE_TOPICS = {'Склады': 3, 'Транспорт': 3, 'Запасы': 3, 'Цепи поставок': 3, 'Логистика': 3, 'Закупки': 3,
                'Цифровые технологии': 2, 'Маркетплейсы и e-commerce': 2, 'Таможня и ВЭД': 2}
_SOURCE_WEIGHT = {'АТИ (новости)': 2, 'Логистика 360': 2}


def score_item(item, today):
    """Transparent relevance: core site topics > adjacent, primary sources > alerts, fresher > older."""
    topic = normalize_category(item.get('category'), item.get('title'))
    score = _CORE_TOPICS.get(topic, 1)
    score += _SOURCE_WEIGHT.get(str(item.get('source') or ''), 1)
    d = _date(item)
    if d and today:
        age = (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(d)).days
        score += 2 if age <= 2 else 1 if age <= 7 else 0
    return score


def build_digest(prev, new, history=None, today=None):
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
            clusters = cluster_fresh(fresh)
            multi = [c for c in clusters if len(c) > 1]
            if multi:
                lines.append(f"Событий: {len(clusters)} (перепечатки объединены в {len(multi)} кластеров).")
            today = _date(dated[0])
            top = sorted(clusters, key=lambda c: -score_item(c[0], today))[:5]
            lines.append('Главное по релевантности темам сайта:')
            for cluster in top:
                x = cluster[0]
                extra = f", ещё {len(cluster) - 1} источн. об этом же" if len(cluster) > 1 else ''
                lines.append(f"• {_date(x)} — {str(x.get('title') or '').strip()} "
                             f"[{normalize_category(x.get('category'), x.get('title'))}; {x.get('source') or '—'}{extra}]")
            lines.append('')
            lines.append('Самые свежие заголовки:')
            for x in dated[:8]:
                lines.append(f"• {_date(x)} — {str(x.get('title') or '').strip()} ({x.get('source') or '—'})")
    else:
        lines.append('Новых записей в этом сборе нет: источники не дали ничего сверх уже опубликованного.')

    if history:
        trends = weekly_trends(history, today=today)
        if trends:
            lines.append('')
            lines.append('Темы недели (эта неделя против прошлой):')
            lines.extend(trends)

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
    history = None
    history_path = Path(__file__).resolve().parents[1] / 'data' / 'news-topic-history.json'
    try:
        loaded = json.loads(history_path.read_text(encoding='utf-8'))
        history = loaded if isinstance(loaded, dict) else None
    except (OSError, ValueError):
        history = None
    text = build_digest(prev, new, history)
    Path(argv[2]).write_text(text, encoding='utf-8')
    prev_links = {x['link'] for x in prev}
    fresh = sum(1 for x in new if x['link'] not in prev_links)
    print(f'Saved {argv[2]} ({len(text)} chars)')
    print(f'NEW_ITEMS={fresh}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
