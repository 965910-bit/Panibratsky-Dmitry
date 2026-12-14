#!/usr/bin/env python3
"""Collect government RSS headlines into data/gov_news.json.

Resumed by the owner on 2026-12-15 (paused pending review in November).
Optional contour: an empty harvest never replaces the previous file, and
the workflow step is continue-on-error, so an outage stays visible in the
run without breaking news publication.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _write_json(target, data):
    fd, temp_name = tempfile.mkstemp(prefix='.gov-news-', suffix='.tmp', dir=target.parent)
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as file:
            json.dump(data, file, ensure_ascii=False)
        os.replace(temp, target)
    finally:
        if temp.exists():
            temp.unlink()


def main(path=None):
    from collectors.gov_ru import GovRuCollector
    data = GovRuCollector().fetch()
    if not data:
        print('Government RSS: empty harvest; retaining existing data')
        return 1
    target = Path(path) if path else ROOT / 'data' / 'gov_news.json'
    _write_json(target, data)
    print(f'Government RSS: saved {len(data)} items')
    return 0


if __name__ == '__main__':
    sys.exit(main())
