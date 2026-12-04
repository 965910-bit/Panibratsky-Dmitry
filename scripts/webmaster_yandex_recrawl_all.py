#!/usr/bin/env python3
"""Ask Yandex to recrawl pages that changed, a few at a time.

Why this exists: the crawler last fetched sitemap.xml on 2026-10-08 and had
seen 16 of the 50 urls. A sitemap alone was not bringing it back, so this
uses the recrawl queue the Webmaster API documents, within the daily quota.

MAX_URLS in webmaster_actions is a deliberate guard of five distinct urls
per call. It is respected, not raised: this script loops over batches of
five, stops the moment the quota answers zero, and never retries a url the
API already accepted.
"""
import argparse
import json
import os
import sys

from webmaster_actions import (ActionError, ApiError, MAX_URLS, NetworkError,
                              yandex_action)
from generate_sitemap import BASE, PAGES


def batches(items, size):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def run(token, limit=5, apply=False, action=yandex_action, urls=None):
    """Submit up to `limit` urls; return per-url outcomes and a tally."""
    if type(limit) is not int or limit < 1 or limit > 50:
        raise ActionError('limit must be between 1 and 50')
    targets = list(urls if urls is not None else [BASE + name for name in PAGES])
    if len(targets) > limit:
        targets = targets[:limit]
    results = []
    for batch in batches(targets, MAX_URLS):
        answer = action(token, batch, apply, manage_sitemap=False)
        results.extend(answer.get('recrawl') or [])
    tally = {}
    for item in results:
        tally[item['status']] = tally.get(item['status'], 0) + 1
    return {'applied': bool(apply), 'requested': len(targets),
            'tally': tally, 'results': results}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit', type=int, default=5)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    token = os.environ.pop('SCM_WM_YANDEX_ACCESS_TOKEN', '')
    try:
        answer = run(token, limit=args.limit, apply=args.apply)
    except (ActionError, ApiError, NetworkError) as error:
        print('::error title=Yandex recrawl::' + str(error))
        return 1
    one_line = ', '.join(f'{k}={v}' for k, v in sorted(answer['tally'].items())) or 'none'
    # stdout is invisible to whoever reads this from an agent; annotations are not.
    print(f"::notice title=Yandex recrawl::applied={answer['applied']}; "
          f"requested={answer['requested']}; {one_line}")
    accepted = [r['url'] for r in answer['results'] if r['status'] == 'accepted']
    if accepted:
        print('::warning title=Yandex recrawl accepted::' + ' '.join(accepted)[:900])
    return 0


if __name__ == '__main__':
    sys.exit(main())
