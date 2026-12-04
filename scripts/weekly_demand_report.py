#!/usr/bin/env python3
"""Sunday report: what people searched, what the site answers, what to do.

Reads whatever CSV the two exports wrote today and prints one page: the
phrases that arrived this week, which ones the site answers, and the short
list worth acting on. It changes nothing -- decisions stay with a person.

Exits 0 even when there is nothing to report: a quiet week is an answer too,
and a red run for "no queries" would train everyone to ignore the alarm.
"""
import os
import sys
from pathlib import Path

import demand_coverage as dc

SOURCES = (
    ('Яндекс', 'audit/продвижение/яндекс-запросы.csv'),
    ('Google', 'audit/продвижение/google-запросы.csv'),
)


def plural(n, one, few, many):
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not (12 <= n % 100 <= 14):
        return few
    return many


def collect():
    """Every available source, with demand summed per phrase across both."""
    rows, seen = [], {}
    for _label, path in SOURCES:
        target = Path(path)
        if not target.exists():
            continue
        for phrase, count in dc.read_wordstat(target):
            key = phrase.lower()
            if key in seen:
                rows[seen[key]] = (rows[seen[key]][0], rows[seen[key]][1] + count)
            else:
                seen[key] = len(rows)
                rows.append((phrase, count))
    return rows


def report(rows):
    if not rows:
        print('## Запросов нет')
        print()
        print('За неделю сайт не показывался ни по одному запросу. Это не ошибка')
        print('сбора: пустая неделя при текущем объёме — нормальная картина.')
        return 0
    pages = dc.load_pages()
    texts = dc.load_texts()
    markup = dc.load_markup()
    result = dc.analyse(rows, pages, texts, markup)
    summary = dc.summary(result)
    total = summary['demand_total']

    print('## За неделю: %d %s, %d %s' % (
        summary['phrases'], plural(summary['phrases'], 'запрос', 'запроса', 'запросов'),
        total, plural(total, 'показ', 'показа', 'показов'),
    ))
    print()
    print('| Статус | Показов | Доля |')
    print('|---|---|---|')
    for label, key in (('Раскрыто', 'demand_covered'),
                       ('Только упомянуто', 'demand_thin'),
                       ('Нет ответа', 'demand_gap')):
        share = round(100 * summary[key] / total) if total else 0
        print('| %s | %d | %d%% |' % (label, summary[key], share))
    print()

    gaps = [r for r in result if r['status'] == 'gap']
    if gaps:
        print('### Что стоит написать или дописать')
        print()
        for row in gaps[:10]:
            print('- **%s** — %d %s' % (
                row['phrase'], row['count'],
                plural(row['count'], 'показ', 'показа', 'показов'),
            ))
        print()

    thin = [r for r in result if r['status'] == 'thin']
    if thin:
        print('### Тема названа, но не раскрыта')
        print()
        for row in thin[:10]:
            where = row['pages'][0] if row['pages'] else '—'
            print('- **%s** — %d %s, единственное упоминание на `%s`' % (
                row['phrase'], row['count'],
                plural(row['count'], 'показ', 'показа', 'показов'), where,
            ))
        print()

    names = [r for r in result
             if r['status'] == 'gap' and any(w in r['phrase'] for w in ('герасимов', 'дмитрий'))]
    if names:
        print('### Про имя')
        print()
        print('Запросы с уточнением личности (%d). Отдельные страницы под них не нужны —'
              % len(names))
        print('достаточно, чтобы эти сведения были на `about.html`.')
        print()

    covered = [r for r in result if r['status'] == 'covered']
    if covered:
        print('### Сайт уже отвечает')
        print()
        for row in covered[:12]:
            print('- %s — %d %s, `%s`' % (
                row['phrase'], row['count'],
                plural(row['count'], 'показ', 'показа', 'показов'),
                row['pages'][0] if row['pages'] else '—',
            ))
        print()
    print('Вывод — повод посмотреть страницу, а не приговор. Покрытие пословное,')
    print('а не смысловое.')
    return 0


def main():
    import contextlib
    import io
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        print('Спрос за прошедшую неделю')
        print()
        code = report(collect())
    text = buffer.getvalue()
    # Summary keeps the markdown; Telegram gets the same text with the report
    # headings kept but the pipe tables flattened, which reads badly on a phone.
    print(text)
    out = Path(os.environ.get('DEMAND_REPORT_FILE', '/tmp/demand-report.txt'))
    out.write_text(flatten(text), encoding='utf-8')
    return code


def flatten(text):
    """Turn the report into something a phone shows without a table."""
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith('|') and set(stripped) <= set('|-: '):
            continue
        if stripped.startswith('|'):
            cells = [c.strip() for c in stripped.strip('|').split('|')]
            lines.append(' · '.join(c for c in cells if c))
        else:
            lines.append(line.lstrip('#').strip() if line.startswith('#') else line)
    # No parse_mode in the Telegram call, so markdown would arrive as literal
    # asterisks. Strip it instead of escaping it.
    text = '\n'.join(lines)
    return text.replace('**', '').replace('`', '')


if __name__ == '__main__':
    sys.exit(main())
