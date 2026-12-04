"""Keep visible "checked" dates honest and consistent with structured data.

Google asks for a date that is visible to the reader and identical to the
`datePublished` / `dateModified` in structured data; refreshing a date without a
real change is forbidden. This check enforces the mechanically verifiable half:

1. every `page-verified` block carries a readable Russian date;
2. the newest date in the block is not in the future;
3. when the page declares `dateModified`, it equals the newest visible date.

An earlier version compared the visible date with the last commit that touched
the file. That cannot work in CI: the checkout is a single synthetic merge
commit that "touches" every file, so its date is the checkout date and the check
failed on every pull request. The rule was removed rather than weakened into a
flaky test; git history remains a human guide for choosing the date.
"""
from __future__ import annotations

import datetime
import json
import re
from pathlib import Path

MONTHS = {
    'января': 1, 'февраля': 2, 'марта': 3, 'апреля': 4, 'мая': 5, 'июня': 6,
    'июля': 7, 'августа': 8, 'сентября': 9, 'октября': 10, 'ноября': 11, 'декабря': 12,
}
# Dates on this site are often typed in caps ("ИССЛЕДОВАНИЕ / 16 НОЯБРЯ 2026"),
# so month matching must be case-insensitive or those pages silently skip the rule.
DATE_RE = re.compile(r'(\d{1,2})\s+(' + '|'.join(MONTHS) + r')\s+(\d{4})', re.I)
VERIFIED_RE = re.compile(r'<p class="page-verified">(.*?)</p>', re.S)
JSONLD_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)


def parse_dates(text: str) -> list[tuple[int, int, int]]:
    """Return every Russian long date in the text as (year, month, day)."""
    return [(int(y), MONTHS[m.lower()], int(d)) for d, m, y in DATE_RE.findall(text)]


def date_modified(text: str) -> tuple[int, int, int] | None:
    """Newest `dateModified` declared in the page's JSON-LD, if any."""
    found: list[tuple[int, int, int]] = []
    for block in JSONLD_RE.findall(text):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if not isinstance(item, dict):
                continue
            value = item.get('dateModified')
            if isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
                y, m, d = value.split('-')
                found.append((int(y), int(m), int(d)))
    return max(found) if found else None


def check(root: Path, today: datetime.date | None = None) -> list[tuple[str, str]]:
    """Return (page, reason) for pages whose visible date breaks the rules."""
    root = Path(root)
    today = today or datetime.date.today()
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
        newest = max(dates)
        if datetime.date(*newest) > today:
            problems.append((page.name, f'visible date {newest} is in the future'))
            continue
        declared = date_modified(text)
        if declared is not None and declared != newest:
            problems.append((page.name,
                             f'dateModified {declared} does not match the newest visible date {newest}'))
    return problems


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    problems = check(root)
    if problems:
        for page, reason in problems:
            print(f'{page}: {reason}')
        return 1
    print('Page dates OK: visible "checked" dates are real and match dateModified.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
