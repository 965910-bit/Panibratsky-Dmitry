#!/usr/bin/env python3
"""Historical JSON recrawl snapshot and migration helpers.

The live queue uses the separately verified D1 database. A local JSON file and
an attempted push to protected main do not provide reliable runner persistence.
"""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_QUEUE_PATH = Path('audit/продвижение/recrawl-queue.json')
VALID_STATES = ('pending', 'in_flight', 'done', 'uncertain')
SHA_RE = re.compile(r'^[a-f0-9]{40}$')


class JsonQueueError(Exception):
    pass


def _now_iso():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _empty_state():
    return {'version': 1, 'cursor': None, 'items': {}}


def load_queue(path=DEFAULT_QUEUE_PATH):
    target = Path(path)
    if not target.exists():
        return _empty_state()
    try:
        data = json.loads(target.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise JsonQueueError(f'failed to read queue: {exc}') from exc
    if not isinstance(data, dict) or not isinstance(data.get('items'), dict):
        raise JsonQueueError('invalid queue format')
    return {
        'version': data.get('version', 1),
        'cursor': data.get('cursor'),
        'items': data['items'],
    }


def save_queue(path, data):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + '.tmp')
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
        encoding='utf-8',
    )
    os.replace(tmp, target)


def enqueue(data, urls, revision):
    urls = list(urls)
    if not isinstance(revision, str) or not SHA_RE.fullmatch(revision):
        raise JsonQueueError('invalid revision')
    if len(set(urls)) != len(urls):
        raise JsonQueueError('duplicate URLs')
    items = data['items']
    now = _now_iso()
    for url in urls:
        existing = items.get(url)
        if existing:
            if existing.get('revision') == revision:
                continue
            if existing.get('state') in ('in_flight', 'uncertain'):
                continue
        items[url] = {
            'url': url,
            'revision': revision,
            'sent_revision': existing.get('sent_revision') if existing else None,
            'state': 'pending',
            'task_id': existing.get('task_id') if existing else None,
            'updated_at': now,
        }
    return data


def enqueue_deployment(data, target, baseline, *, ancestor, changed):
    if not isinstance(target, str) or not SHA_RE.fullmatch(target):
        raise JsonQueueError('invalid target')
    if baseline is not None and (not isinstance(baseline, str) or not SHA_RE.fullmatch(baseline)):
        raise JsonQueueError('invalid baseline')
    prev = data.get('cursor') or baseline
    if prev == target:
        return []
    if prev and not ancestor(prev, target):
        raise JsonQueueError('target is not a descendant of cursor/baseline')
    urls = list(changed(prev, target))
    enqueue(data, urls, target)
    data['cursor'] = target
    return urls


def claim_next(data, limit=5):
    if limit <= 0:
        return []
    claimed = []
    now = _now_iso()
    for url in sorted(data['items']):
        if len(claimed) >= limit:
            break
        item = data['items'][url]
        if item.get('state') == 'pending':
            item['state'] = 'in_flight'
            item['updated_at'] = now
            claimed.append(item)
    return claimed


def mark_done(data, url, task_id=None):
    item = data['items'].get(url)
    if not item:
        raise JsonQueueError(f'unknown url: {url}')
    item['state'] = 'done'
    item['sent_revision'] = item['revision']
    if task_id is not None:
        item['task_id'] = task_id
    item['updated_at'] = _now_iso()
    return item


def mark_uncertain(data, url):
    item = data['items'].get(url)
    if not item:
        raise JsonQueueError(f'unknown url: {url}')
    item['state'] = 'uncertain'
    item['updated_at'] = _now_iso()
    return item
