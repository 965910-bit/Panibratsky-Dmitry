#!/usr/bin/env python3
"""Bounded Yandex recrawl with private receipts and no blind retries.

Manual dry run by default. Real writes require the explicit --apply flag (or
workflow input), an owner-approved private chat and an eligible first run.
Incomplete batches are unknown and are never retried automatically.
"""
import argparse
import json
import os
import sys

import telegram_report
import indexnow_submit as ix
from webmaster_google_wif_sitemap import current_pages
from webmaster_actions import ActionError, MAX_URLS, TASK_ID, allowed_urls, yandex_action
from generate_sitemap import BASE, PAGES


def batches(items, size):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def run(token, limit=5, apply=False, action=yandex_action, urls=None):
    """Return known receipts plus unknown/deferred URLs; never retry a batch."""
    if type(limit) is not int or not 1 <= limit <= 50 or type(apply) is not bool:
        raise ActionError('invalid limit or mode')
    targets = list(urls if urls is not None else [BASE + name for name in PAGES])[:limit]
    results, deferred = [], []
    for start in range(0, len(targets), MAX_URLS):
        batch = targets[start:start + MAX_URLS]
        try:
            answer = action(token, batch, apply, manage_sitemap=False)
            entries = answer.get('recrawl') if isinstance(answer, dict) else None
            if not isinstance(entries, list) or len(entries) != len(batch):
                raise ActionError('incomplete batch')
            cleaned = []
            for url, entry in zip(batch, entries):
                if not isinstance(entry, dict) or entry.get('url') != url:
                    raise ActionError('invalid batch')
                status = entry.get('status')
                allowed = ('accepted', 'already_added', 'quota_exhausted') if apply else ('would_submit', 'quota_exhausted')
                if status not in allowed:
                    raise ActionError('invalid status')
                row = {'url': url, 'status': status}
                if status == 'accepted':
                    task = entry.get('task_id')
                    if not isinstance(task, str) or not TASK_ID.fullmatch(task):
                        raise ActionError('invalid receipt')
                    row['task_id'] = task
                cleaned.append(row)
        except Exception:
            # Any earlier URL within this batch might have been accepted before
            # an error; keep all of them unknown rather than claiming no write.
            results.extend({'url': url, 'status': 'unknown' if apply else 'not_checked'} for url in batch)
            deferred = targets[start + len(batch):]
            break
        results.extend(cleaned)
        if any(row['status'] == 'quota_exhausted' for row in cleaned):
            deferred = targets[start + len(batch):]
            break
    tally = {}
    for row in results:
        tally[row['status']] = tally.get(row['status'], 0) + 1
    complete = not deferred and not any(row['status'] in ('unknown', 'not_checked', 'quota_exhausted') for row in results)
    return {'applied': apply, 'requested': len(targets), 'complete': complete,
            'tally': tally, 'results': results, 'deferred_urls': deferred}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit', type=int, default=os.environ.get('YANDEX_RECRAWL_LIMIT', '5'))
    parser.add_argument('--apply', action='store_true', default=os.environ.get('YANDEX_RECRAWL_APPLY') == 'true')
    parser.add_argument('--url', default=os.environ.get('YANDEX_RECRAWL_URL', ''))
    args = parser.parse_args(argv)
    if (os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388'
            or os.environ.get('GITHUB_RUN_ATTEMPT') != '1'
            or os.environ.get('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED') != 'true'):
        print('Yandex recrawl blocked.', file=sys.stderr)
        return 1
    try:
        # Explicit Yandex-recrawl authorization is separate from private-report
        # consent; the latter still verifies the owner-bound recipient and chat.
        preflight = (telegram_report.preflight_sensitive
                     if os.environ.get('SCM_YANDEX_RECRAWL_AUTHORIZED') == 'true'
                     else telegram_report.preflight_existing_provider_action)
        bot, chat = preflight()
    except Exception:
        print('::error title=Yandex recrawl::private_preflight_failed; writes=0', file=sys.stderr)
        return 1
    try:
        token = os.environ.pop('SCM_WM_YANDEX_ACCESS_TOKEN', '')
        if args.url:
            allowed_urls([args.url])
            if args.apply:
                repo = os.environ.get('GITHUB_REPOSITORY', '')
                gh_token = os.environ.get('GITHUB_TOKEN', '')
                sha = os.environ.get('GITHUB_SHA', '')
                current_pages(repo, gh_token, sha)
                ix.validate_live([args.url])
                current_pages(repo, gh_token, sha)
            answer = run(token, limit=1, apply=args.apply, urls=[args.url])
        else:
            answer = run(token, limit=args.limit, apply=args.apply)
        tally = answer['tally']
        print('::notice title=Yandex recrawl result::applied=' + str(args.apply).lower() +
              '; accepted=' + str(tally.get('accepted', 0)) +
              '; already_added=' + str(tally.get('already_added', 0)) +
              '; quota_exhausted=' + str(tally.get('quota_exhausted', 0)) +
              '; unknown=' + str(tally.get('unknown', 0)))
        text = ('Переобход Яндекса: принятые задачи не гарантируют обход или индексацию. '
                'При неизвестном исходе проверьте кабинет перед повтором.\n' +
                json.dumps(answer, ensure_ascii=False, indent=2))
        if len(text) > 32_000:
            raise ActionError('report too large')
    except Exception:
        text = ('Проверка или запрос переобхода не завершены. Если была разрешена запись, '
                'сверьте состояние в кабинете перед повтором.')
        answer = {'complete': False}
    try:
        telegram_report.send_sensitive_text(text, bot, chat)
    except Exception:
        print('::error title=Yandex recrawl::delivery_unconfirmed; reconcile_before_retry', file=sys.stderr)
        return 1
    if not answer['complete']:
        print('::error title=Yandex recrawl::partial_private_report; reconcile_before_retry', file=sys.stderr)
        return 1
    print('::notice title=Yandex recrawl::private_delivery_confirmed; indexing_not_guaranteed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
