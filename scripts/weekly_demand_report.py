#!/usr/bin/env python3
"""Prepare a private report on returned search-query rows and site coverage.

Only exports whose explicit per-run source outcome is successful are used.
A valid empty export is not the same as a failed, skipped or unknown source.
Query text goes to a mode-0600 file for Telegram, never to Actions logs.
"""
import os
import sys

import demand_coverage as dc
import demand_exports
from demand_paths import data_path, open_private, query_path, report_path

SOURCES = (
    ('yandex', 'Яндекс', 'DEMAND_YANDEX_OUTCOME'),
    ('google', 'Google', 'DEMAND_GOOGLE_OUTCOME'),
)


def plural(n, one, few, many):
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not (12 <= n % 100 <= 14):
        return few
    return many


def collect(exports):
    """Sum matching phrases only across the validated, successful exports."""
    rows, seen = [], {}
    for export in exports:
        for phrase, count in export['rows']:
            key = phrase.lower()
            if key in seen:
                rows[seen[key]] = (rows[seen[key]][0], rows[seen[key]][1] + count)
            else:
                seen[key] = len(rows)
                rows.append((phrase, count))
    return rows


def report(rows):
    if not rows:
        print('Нет фраз с положительными показами в полученных строках.')
        print('Это не доказывает отсутствие показов или трафика: данные могут')
        print('задерживаться, отбираться или скрываться поисковыми системами.')
        return 0
    pages = dc.load_pages()
    texts = dc.load_texts()
    markup = dc.load_markup()
    result = dc.analyse(rows, pages, texts, markup)
    summary = dc.summary(result)
    total = summary['demand_total']

    print('В полученных строках: %d %s, %d %s' % (
        summary['phrases'], plural(summary['phrases'], 'фраза', 'фразы', 'фраз'),
        total, plural(total, 'показ', 'показа', 'показов'),
    ))
    print('Это сумма строк источников за их разные периоды, не весь трафик сайта.')
    print()
    print('Пословное совпадение с текстом страниц:')
    for label, key in (('Есть повторное совпадение', 'demand_covered'),
                       ('Только упомянуто', 'demand_thin'),
                       ('Совпадение не найдено', 'demand_gap')):
        share = round(100 * summary[key] / total) if total else 0
        print('- %s: %d показов в строках, %d%%' % (label, summary[key], share))
    print()

    gaps = [row for row in result if row['status'] == 'gap']
    if gaps:
        print('Что стоит проверить или дополнить:')
        for row in gaps[:10]:
            print('- %s — %d %s' % (
                row['phrase'], row['count'],
                plural(row['count'], 'показ', 'показа', 'показов'),
            ))
        print()

    thin = [row for row in result if row['status'] == 'thin']
    if thin:
        print('Тема упомянута, но полноту ответа нужно проверить:')
        for row in thin[:10]:
            where = row['pages'][0] if row['pages'] else '—'
            print('- %s — %d %s, %s' % (
                row['phrase'], row['count'],
                plural(row['count'], 'показ', 'показа', 'показов'), where,
            ))
        print()

    names = [row for row in result
             if row['status'] == 'gap' and any(word in row['phrase'].lower()
                                                for word in ('герасимов', 'дмитрий'))]
    if names:
        print('Запросы с именем (%d): проверьте, относится ли уточнение к вам.' % len(names))
        print()

    covered = [row for row in result if row['status'] == 'covered']
    if covered:
        print('Найдены повторные совпадения:')
        for row in covered[:12]:
            print('- %s — %d %s, %s' % (
                row['phrase'], row['count'],
                plural(row['count'], 'показ', 'показа', 'показов'),
                row['pages'][0] if row['pages'] else '—',
            ))
        print()
    print('Совпадение слов не доказывает, что страница отвечает на вопрос;')
    print('отсутствие совпадения тоже может быть ошибкой. Решение остаётся за человеком.')
    return 0


def prepare():
    import contextlib
    import io

    states = []
    for source, label, variable in SOURCES:
        outcome = os.environ.get(variable, 'unknown')
        payload = None
        if outcome == 'success':
            try:
                payload = demand_exports.read(data_path(query_path(source)), expected_source=source)
            except demand_exports.ExportError:
                outcome = 'invalid'
        elif outcome not in ('failure', 'skipped', 'not_requested'):
            outcome = 'unknown'
        states.append((label, outcome, payload))

    available = [payload for _, outcome, payload in states if outcome == 'success']
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        print('Спрос: полученные поисковые строки')
        print()
        for label, outcome, payload in states:
            if outcome == 'success':
                requested = payload['requested']
                print('%s: получены данные; запрошено %s — %s.' %
                      (label, requested['from'], requested['to']))
                if payload['actual']:
                    actual = payload['actual']
                    print('Период в ответе: %s — %s.' % (actual['from'], actual['to']))
                else:
                    print('Фактическая полнота запрошенного периода не подтверждена.')
                if payload['row_limit_reached']:
                    print('Достигнут лимит первой страницы или есть другие доступные строки.')
            elif outcome == 'not_requested':
                print('%s: в этом запуске не запрашивался.' % label)
            elif outcome == 'failure':
                print('%s: не удалось получить или сохранить данные.' % label)
            else:
                print('%s: состояние источника или данные не подтверждены.' % label)
        print()
        print('Яндекс: до 500 популярных строк; Google: до 1000 строк, без анонимных')
        print('запросов. Другие данные могут быть пропущены; периоды и задержки различаются.')
        print()
        if available:
            report(collect(available))
        else:
            print('Отчёт недоступен: ни один источник не предоставил проверенные данные.')
            print('Это не означает отсутствие запросов или показов.')

    with open_private(report_path()) as output:
        output.write(buffer.getvalue())
    print('Отчёт подготовлен для личной отправки.')
    # Deliver a partial report, but never mark a failed source as a successful run.
    return 1 if not available or any(outcome not in ('success', 'not_requested')
                                     for _, outcome, _ in states) else 0


def main():
    try:
        return prepare()
    except Exception:
        # Never print raw query text, paths or provider exceptions into Actions.
        try:
            with open_private(report_path()) as output:
                output.write('Отчёт недоступен из-за ошибки подготовки. '
                             'Это не означает отсутствие запросов.\n')
        except Exception:
            pass
        print('::error title=Demand report::не удалось подготовить личный отчёт', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
