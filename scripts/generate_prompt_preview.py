#!/usr/bin/env python3
"""Keep the non-JavaScript catalogue preview in sync with the reviewed records."""
import argparse
import hashlib
import html
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BEGIN = '<!-- prompt-preview:start -->'
END = '<!-- prompt-preview:end -->'
CATALOGUE_URL = re.compile(r'data/prompts\.json\?v=[a-f0-9]{12}')
ROLE_LABELS = {'Router': 'Навигация', 'Planner': 'Планирование', 'Executor': 'Расчёт / исполнение',
               'Critic': 'Проверка', 'Refiner': 'Улучшение', 'Reporter': 'Отчёт'}
DIFFICULTY_LABELS = {'Low': 'Базовый', 'Medium': 'Средний', 'High': 'Продвинутый'}


def render_preview(records):
    def esc(value):
        return html.escape(str(value), quote=True)

    rows = []
    for p in [item for item in records if item.get('editorial_status') == 'reviewed'][:30]:
        number = p['id']
        if not isinstance(number, int) or isinstance(number, bool) or number < 1:
            raise ValueError('Invalid prompt ID')
        rows.append(
            f'<tr id="prompt-{number}"><td>{number}</td>'
            f'<td><button type="button" class="prompt-open" onclick="openPrompt({number})">{esc(p["name"])}</button>'
            '<small class="prompt-row-status">Проработан</small></td>'
            f'<td>{esc(p["category"])}</td><td>{esc(p["subcategory"])}</td>'
            f'<td>{esc(ROLE_LABELS.get(p["role"], "—"))}</td>'
            f'<td>{esc(DIFFICULTY_LABELS.get(p["difficulty"], "—"))}</td></tr>'
        )
    if len(rows) < 30:
        raise ValueError('Expected at least 30 reviewed prompts')
    return '\n'.join(rows)


def update(text, records):
    if text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(BEGIN) >= text.index(END):
        raise ValueError('Prompt preview markers are missing or duplicated')
    before, tail = text.split(BEGIN, 1)
    _, after = tail.split(END, 1)
    result = before + BEGIN + '\n' + render_preview(records) + '\n' + END + after
    # A returning visitor may have the old catalogue cached. Tie both the JS
    # fetch and the no-JS data link to the exact data instead of serving stale
    # records that lack the editorial-status field.
    if len(CATALOGUE_URL.findall(result)) != 2:
        raise ValueError('Expected versioned catalogue fetch and data link')
    canonical = json.dumps(records, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    version = hashlib.sha256(canonical).hexdigest()[:12]
    return CATALOGUE_URL.sub('data/prompts.json?v=' + version, result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='verify without modifying the page')
    args = parser.parse_args()
    path = ROOT / 'prompts.html'
    text = path.read_text(encoding='utf-8')
    records = json.loads((ROOT / 'data/prompts.json').read_text(encoding='utf-8'))
    result = update(text, records)
    if args.check:
        if text != result:
            raise SystemExit('Prompt preview differs; run scripts/generate_prompt_preview.py')
    else:
        path.write_text(result, encoding='utf-8')


if __name__ == '__main__':
    main()
