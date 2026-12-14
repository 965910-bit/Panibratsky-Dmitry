#!/usr/bin/env python3
"""Collect ATI index values into data/ati_stats.json.

Resumed by the owner on 2026-12-15 (paused while access terms were
reviewed). The upstream parser is best-effort: a missing or empty result
never replaces the previous file (a past run already overwrote it with
``null`` once). The workflow step is continue-on-error, so a failed
harvest stays visible in the run without breaking news publication.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _write_json(target, data):
    fd, temp_name = tempfile.mkstemp(prefix='.ati-stats-', suffix='.tmp', dir=target.parent)
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as file:
            json.dump(data, file, ensure_ascii=False)
        os.replace(temp, target)
    finally:
        if temp.exists():
            temp.unlink()


def main(path=None):
    from collectors.ati_stats import ATIStatsCollector
    data = ATIStatsCollector().fetch_indexes()
    if not isinstance(data, dict) or not data.get('values'):
        print('ATI stats: empty harvest; retaining existing data')
        return 1
    target = Path(path) if path else ROOT / 'data' / 'ati_stats.json'
    _write_json(target, data)
    print(f"ATI stats: saved {len(data['values'])} values")
    return 0


if __name__ == '__main__':
    sys.exit(main())
