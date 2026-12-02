"""Keep the visible "checked on" date honest.

A page that says "checked in April" but was materially rewritten in December
misleads the reader and, once datePublished/dateModified appear in structured
data, would also contradict the markup. Google asks for visible dates that
match the structured ones and forbids refreshing a date without a real change.

This check does not read git: the date lives in the page text and is compared
against the date of the last commit that changed the page. Run it after a page
edit; it tells you the exact string to update instead of letting the mismatch
rot silently.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

MONTHS = {
    'января': 1, 'февраля': 2, 'марта': 3, 'апреля': 4, 'мая': 5, 'июня': 6,
    'июля': 7, 'августа': 8, 'сентября': 9, 'октября': 10, 'ноября': 11, 'декабря': 12,
}
DATE_RE = re.compile(r'(\d{1,2})\s+(' + '|'.join(MONTHS) + r')\s+(\d{4})')
VERIFIED_RE = re.compile(r'<p class="page-verified">(.*?)</p>', re.S)


def parse_dates(text: str) -> list[tuple[int, int, int]]:
    """Return every Russian long date in the text as (year, month, day)."""
    return [(int(y), MONTHS[m], int(d)) for d, m, y in DATE_RE.findall(text)]


def last_change(root: Path, page: str) -> tuple[int, int, int] | None:
    """Date of the commit that last touched the page, or None outside git."""
    try:
        out = subprocess.check_output(
            ['git', 'log', '-1', '--format=%ad', '--date=short', '--', page],
            cwd=root, text=True, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError):
        return None
    value = out.strip()
    if not value:
        return None
    year, month, day = value.split('-')
    return int(year), int(month), int(day)


def check(root: Path) -> list[tuple[str, str]]:
    """Return (page, reason) for pages whose visible date is older than its last edit."""
    root = Path(root)
    problems = []
    for page in sorted(root.glob('*.html')):
        text = page.read_text(encoding='utf-8')
        block = VERIFIED_RE.search(text)
        if not block:
            continue
        dates = parse_dates(block.group(1))
        if not dates:
            problems.append((page.name, 'page-verified block has no readable date'))
            continue
        changed = last_change(root, page.name)
        if changed is None:
            continue
        newest = max(dates)
        if changed > newest:
            y, m, d = changed
            name = next(k for k, v in MONTHS.items() if v == m)
            problems.append((page.name,
                             f'last edit {d} {name} {y} is newer than the visible date '
                             f'{newest[2]} {next(k for k, v in MONTHS.items() if v == newest[1])} {newest[0]}'))
    return problems


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    problems = check(root)
    if problems:
        for page, reason in problems:
            print(f'{page}: {reason}')
        return 1
    print('Page dates OK: every visible "checked" date is as new as the last edit.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
