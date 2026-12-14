#!/usr/bin/env python3
"""Unified morning brief for the owner: news + hh market + contour state.

Recommendations п.7 (showcase) and п.8 (single morning briefing) delivered
as one message: the «Главное» block is the showcase of the day, followed by
weekly trends, the hh market aggregates and an honest contour state line
(a silent contour is shown as silent, never as fine). Built from committed
data only; read-only, no network.

Usage: morning_brief.py [OUT.txt]
"""
import datetime
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from news_categories import normalize_category
from news_digest import _date, cluster_fresh, score_item
from news_topic_history import weekly_trends

ROOT = Path(__file__).resolve().parents[1]
MAX_CHARS = 3900


def _load(path, default):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return default


def _money(value):
    try:
        return f"{int(round(float(value))):,}".replace(',', ' ')
    except (TypeError, ValueError):
        return '—'


def build_brief(feed, history, hh_files, gov, ati, today=None):
    today = today or datetime.date.today()
    lines = [f'☀️ Утренний бриф SCM News — {today.strftime("%d.%m.%Y")}']

    # --- News: yesterday's collection truth + today's showcase -----------
    lines.append('')
    days = sorted(history) if isinstance(history, dict) else []
    last_day = days[-1] if days else None
    entry = history.get(last_day, {}) if last_day else {}
    if entry.get('new'):
        by_source = Counter(entry.get('sources') or {})
        lines.append(f"🗞 Новостей собрано ({last_day}): {entry['new']} — "
                     + '; '.join(f'{s}: {c}' for s, c in by_source.most_common(4)) + '.')
    else:
        lines.append('🗞 Свежих новостей со вчерашнего дня не собрано.')
    cutoff = (today - datetime.timedelta(days=1)).isoformat()
    fresh = [x for x in feed if (_date(x) and _date(x) >= cutoff)]
    if fresh:
        clusters = cluster_fresh(fresh)
        top = sorted(clusters, key=lambda c: -score_item(c[0], today.isoformat()))[:5]
        lines.append('Главное по релевантности:')
        for cluster in top:
            x = cluster[0]
            extra = f', ещё {len(cluster) - 1} источн. об этом же' if len(cluster) > 1 else ''
            lines.append(f"• {str(x.get('title') or '').strip()} "
                         f"[{normalize_category(x.get('category'), x.get('title'))}; "
                         f"{x.get('source') or '—'}{extra}]")
    trends = weekly_trends(history, today=today) if history else []
    if trends:
        lines.append('Темы недели (к прошлой неделе):')
        lines.extend(trends)

    # --- hh market ---------------------------------------------------------
    if hh_files:
        lines.append('')
        for label, data in hh_files:
            if not isinstance(data, dict):
                continue
            stats = data.get('salary_stats') or {}
            lines.append(f"💼 {label}: вакансий {data.get('total_vacancies', '—')} "
                         f"(выборка зарплат {data.get('salary_sample_size', '—')}), "
                         f"средняя {_money(stats.get('avg'))} ₽, данные {data.get('date_from', '—')}.")

    # --- Contour state: silent means shown as silent -----------------------
    lines.append('')
    lines.append(f"🩺 Лента: {len(feed)} записей; история тем: {len(days)} дн.")
    if gov:
        lines.append(f'🏛 Гос. RSS: {len(gov)} заголовков в файле.')
    else:
        lines.append('🏛 Гос. RSS: 0 заголовков — источники молчат (проверить адреса RSS).')
    values = ati.get('values') if isinstance(ati, dict) else None
    if values:
        lines.append(f"📈 ATI индексы: {len(values)} значений, первое: {values[0]}.")
    else:
        lines.append('📈 ATI индексы: данных нет — парсер не совпал со страницей ati.su.')

    return '\n'.join(lines).strip()[:MAX_CHARS].rstrip() + '\n'


def main(argv):
    out = argv[1] if len(argv) > 1 else None
    feed = _load(ROOT / 'data/news.json', [])
    history = _load(ROOT / 'data/news-topic-history.json', {})
    hh_files = [('Руководители склада', _load(ROOT / 'data/hh_warehouse.json', {})),
                ('Руководители транспорта', _load(ROOT / 'data/hh_transport.json', {}))]
    gov = _load(ROOT / 'data/gov_news.json', [])
    ati = _load(ROOT / 'data/ati_stats.json', None)
    text = build_brief(feed if isinstance(feed, list) else [],
                       history if isinstance(history, dict) else {},
                       hh_files, gov, ati)
    if out:
        Path(out).write_text(text, encoding='utf-8')
    else:
        print(text, end='')
    print(f'BRIEF_CHARS={len(text)}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
