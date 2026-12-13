#!/usr/bin/env python3
"""Durable, single-statement D1 queue for canonical Yandex recrawl requests.

Every D1 mutation is a single SQLite statement: no assumption is made about the
Cloudflare REST batch endpoint. The deployment cursor is advanced only after
idempotent enqueue statements have succeeded. A provider POST is preceded by a
persisted claim and attempt marker; unknown outcomes are never blindly retried.
GitHub Actions serializes all workers with the shared yandex-recrawl group.
"""
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

import indexnow_submit as ix
import recrawl_json_queue as legacy_queue
import telegram_report
from deployment_notification_policy import MARKER
from generate_sitemap import PAGES
from webmaster_actions import ActionError, TASK_ID, allowed_urls, api, yandex_action
from webmaster_d1_initialize import (CLOUDFLARE_INTERNAL, COLUMNS, EXPECTED, MARKER as DB_MARKER,
                                     META_READ, OBJECT_SQL, UUID, locate, request_json, result_rows)
from webmaster_deployment_cursor import changed_canonical, is_ancestor
from webmaster_google_wif_sitemap import current_pages

SHA = re.compile(r'[a-f0-9]{40}\Z')
# The Prompt Hub page was separately submitted to Yandex after this release.
# Existing pending JSON entries are imported before this cursor is advanced.
INITIAL_CURSOR = 'fc25771b582609edeb7a85f74736f6b8fbadb6af'
ROOT = Path(__file__).resolve().parents[1]


class QueueError(Exception):
    pass


def valid_revision(value):
    return isinstance(value, str) and bool(SHA.fullmatch(value))


def valid_task(value):
    return isinstance(value, str) and bool(TASK_ID.fullmatch(value))


class D1Queue:
    """Adapter for the already-created, separately named and marked D1 database."""

    def __init__(self, account, token, *, fetch=request_json, locate_db=locate):
        if (not isinstance(account, str) or not re.fullmatch(r'[a-fA-F0-9]{32}', account)
                or not isinstance(token, str) or not token or '\n' in token or '\r' in token):
            raise QueueError('invalid_storage_configuration')
        self.token, self.fetch = token, fetch
        self.url = locate_db(account, token, fetch=fetch)
        prefix = 'https://api.cloudflare.com/client/v4/accounts/' + account + '/d1/database/'
        if (not isinstance(self.url, str) or not self.url.startswith(prefix)
                or not self.url.endswith('/query')
                or not UUID.fullmatch(self.url[len(prefix):-len('/query')])):
            raise QueueError('invalid_storage_endpoint')
        self.verify_schema()

    def query(self, sql, params=()):
        # All SQL is supplied by this module; values are bound, not interpolated.
        body = {'sql': sql, 'params': list(params)}
        return result_rows(self.fetch(self.url, self.token, body))

    def verify_schema(self):
        objects = self.query(OBJECT_SQL)
        if any(not isinstance(row, dict) or not isinstance(row.get('name'), str)
               or row.get('type') not in ('table', 'index', 'view', 'trigger') for row in objects):
            raise QueueError('invalid_schema')
        actual = {(row['name'], row['type']) for row in objects if row['name'] not in CLOUDFLARE_INTERNAL}
        if actual != {(name, 'table') for name in EXPECTED}:
            raise QueueError('wrong_database_schema')
        for table, expected in COLUMNS.items():
            rows = self.query('PRAGMA table_info(' + table + ')')
            if (any(not isinstance(row, dict) for row in rows)
                    or [(row.get('name'), row.get('type')) for row in rows] != expected):
                raise QueueError('wrong_database_columns')
        if self.query(META_READ) != [{'marker': DB_MARKER}]:
            raise QueueError('wrong_database_marker')

    def cursor(self):
        rows = self.query('SELECT revision FROM wm_cursor WHERE singleton=1')
        if rows == []:
            return None
        if len(rows) != 1 or not isinstance(rows[0], dict) or not valid_revision(rows[0].get('revision')):
            raise QueueError('invalid_cursor')
        return rows[0]['revision']

    def initialize(self, baseline):
        if not valid_revision(baseline):
            raise QueueError('invalid_baseline')
        rows = self.query("""INSERT INTO wm_cursor(singleton,revision)
            SELECT 1,? WHERE NOT EXISTS (SELECT 1 FROM wm_cursor)
            AND NOT EXISTS (SELECT 1 FROM wm_queue) AND NOT EXISTS (SELECT 1 FROM wm_receipts)
            RETURNING revision""", [baseline])
        if rows not in ([], [{'revision': baseline}]):
            raise QueueError('invalid_initialization')
        if self.cursor() != baseline:
            raise QueueError('initialization_conflict')

    def enqueue(self, url, target, previous):
        allowed_urls([url])
        if not valid_revision(target) or not valid_revision(previous):
            raise QueueError('invalid_revision')
        rows = self.query("""INSERT INTO wm_queue(url,revision,state)
            SELECT ?,?,'pending' WHERE EXISTS
              (SELECT 1 FROM wm_cursor WHERE singleton=1 AND revision=?)
            ON CONFLICT(url) DO UPDATE SET revision=excluded.revision,
              state=CASE WHEN wm_queue.revision=excluded.revision THEN wm_queue.state
                WHEN wm_queue.state IN ('in_flight','uncertain') THEN wm_queue.state ELSE 'pending' END
            RETURNING url,revision,state""", [url, target, previous])
        if len(rows) != 1 or rows[0].get('url') != url or rows[0].get('revision') != target:
            raise QueueError('enqueue_conflict')

    def import_uncertain(self, url, target, sent_revision, previous):
        allowed_urls([url])
        if not all(valid_revision(x) for x in (target, sent_revision, previous)):
            raise QueueError('invalid_revision')
        rows = self.query("""INSERT INTO wm_queue(url,revision,sent_revision,state)
            SELECT ?,?,?,'uncertain' WHERE EXISTS
              (SELECT 1 FROM wm_cursor WHERE singleton=1 AND revision=?)
            ON CONFLICT(url) DO UPDATE SET revision=excluded.revision
            WHERE wm_queue.state IN ('in_flight','uncertain')
            RETURNING url,revision,state""", [url, target, sent_revision, previous])
        if len(rows) != 1 or rows[0].get('url') != url or rows[0].get('state') not in ('in_flight', 'uncertain'):
            raise QueueError('legacy_conflict')

    def advance(self, previous, target):
        if not valid_revision(previous) or not valid_revision(target):
            raise QueueError('invalid_revision')
        rows = self.query('UPDATE wm_cursor SET revision=? WHERE singleton=1 AND revision=? RETURNING revision',
                          [target, previous])
        if rows != [{'revision': target}]:
            raise QueueError('cursor_conflict')

    def claim(self, excluded=()):
        # A confirmed 409 leaves the URL pending for a later run, but must not
        # prevent the remaining distinct URLs from using today's quota.
        excluded = list(excluded)
        if len(excluded) > len(PAGES) or len(excluded) != len(set(excluded)):
            raise QueueError('invalid_claim_exclusions')
        for url in excluded:
            allowed_urls([url])
        condition = '' if not excluded else ' AND url NOT IN (' + ','.join('?' for _ in excluded) + ')'
        rows = self.query("""UPDATE wm_queue SET state='in_flight',sent_revision=revision,task_id='preflight'
            WHERE url=(SELECT url FROM wm_queue WHERE state='pending'""" + condition + """ ORDER BY url LIMIT 1)
            AND NOT EXISTS (SELECT 1 FROM wm_queue WHERE state='in_flight')
            RETURNING url,sent_revision""", excluded)
        if not rows:
            return None
        if (len(rows) != 1 or not isinstance(rows[0], dict) or not isinstance(rows[0].get('url'), str)
                or not valid_revision(rows[0].get('sent_revision'))):
            raise QueueError('invalid_claim')
        return rows[0]['url'], rows[0]['sent_revision']

    def mark_attempted(self, url, revision):
        rows = self.query("""UPDATE wm_queue SET task_id='attempted' WHERE url=? AND sent_revision=?
            AND state='in_flight' AND task_id='preflight' RETURNING url""", [url, revision])
        if rows != [{'url': url}]:
            raise QueueError('claim_conflict')

    def release(self, url, revision, *, quota_confirmed=False):
        marker = 'attempted' if quota_confirmed else 'preflight'
        rows = self.query("""UPDATE wm_queue SET state='pending',task_id=NULL WHERE url=? AND sent_revision=?
            AND state='in_flight' AND task_id=? RETURNING url""", [url, revision, marker])
        if rows != [{'url': url}]:
            raise QueueError('release_conflict')

    def uncertain(self, url, revision, *, marker='attempted'):
        if marker not in ('attempted', 'preflight'):
            raise QueueError('invalid_marker')
        rows = self.query("""UPDATE wm_queue SET state='uncertain' WHERE url=? AND sent_revision=?
            AND state='in_flight' AND task_id=? RETURNING url""", [url, revision, marker])
        if rows != [{'url': url}]:
            raise QueueError('uncertain_conflict')

    def receipt(self, url, revision, task):
        if not valid_revision(revision) or not valid_task(task):
            raise QueueError('invalid_receipt')
        rows = self.query("""INSERT INTO wm_receipts(task_id,url,revision)
            SELECT ?,url,sent_revision FROM wm_queue WHERE url=? AND sent_revision=?
              AND state='in_flight' AND task_id='attempted'
            ON CONFLICT(task_id) DO NOTHING RETURNING task_id,url,revision""", [task, url, revision])
        expected = [{'task_id': task, 'url': url, 'revision': revision}]
        if rows == expected:
            return
        if rows or self.query('SELECT task_id,url,revision FROM wm_receipts WHERE task_id=?', [task]) != expected:
            raise QueueError('receipt_conflict')

    def finish(self, url, revision, task):
        if not valid_revision(revision) or not valid_task(task):
            raise QueueError('invalid_receipt')
        rows = self.query("""UPDATE wm_queue SET
            state=CASE WHEN revision<>sent_revision THEN 'pending' ELSE 'done' END,task_id=?
            WHERE url=? AND sent_revision=? AND state='in_flight' AND task_id='attempted'
            RETURNING url,state""", [task, url, revision])
        if len(rows) != 1 or rows[0].get('url') != url or rows[0].get('state') not in ('pending', 'done'):
            raise QueueError('finish_conflict')

    def recover_interrupted(self):
        # The shared Actions concurrency group proves earlier workers have exited.
        rows = self.query("SELECT url,sent_revision,task_id FROM wm_queue WHERE state='in_flight'")
        if len(rows) > 1:
            raise QueueError('multiple_claims')
        for row in rows:
            url, revision, marker = row.get('url'), row.get('sent_revision'), row.get('task_id')
            if not isinstance(url, str) or not valid_revision(revision):
                raise QueueError('invalid_claim')
            if marker == 'preflight':
                self.release(url, revision)
            elif marker == 'attempted':
                receipts = self.query('SELECT task_id FROM wm_receipts WHERE url=? AND revision=?', [url, revision])
                if len(receipts) == 1 and valid_task(receipts[0].get('task_id')):
                    self.finish(url, revision, receipts[0]['task_id'])
                else:
                    self.uncertain(url, revision)
            else:
                raise QueueError('invalid_claim_marker')
        return len(rows)

    def unresolved(self):
        rows = self.query("SELECT url,revision,sent_revision,task_id FROM wm_queue WHERE state='uncertain' ORDER BY url")
        if len(rows) > 10000:
            raise QueueError('invalid_uncertain_items')
        for row in rows:
            if (not isinstance(row, dict) or not isinstance(row.get('url'), str)
                    or not row['url'].startswith(ix.BASE) or len(row['url']) > 2048
                    or not valid_revision(row.get('revision')) or not valid_revision(row.get('sent_revision'))
                    or (row.get('task_id') is not None and not isinstance(row['task_id'], str))):
                raise QueueError('invalid_uncertain_items')
        return rows

    def counts(self):
        rows = self.query('SELECT state, count(*) AS n FROM wm_queue GROUP BY state')
        counts = {state: 0 for state in ('pending', 'in_flight', 'done', 'uncertain')}
        for row in rows:
            state, count = row.get('state'), row.get('n')
            if state not in counts or type(count) is not int or count < 0:
                raise QueueError('invalid_counts')
            counts[state] = count
        return counts


def deployment_changes(previous, target, *, git=ix.git, changed=changed_canonical):
    """Catch up along main's first-parent history, honoring per-deploy opt-outs."""
    if not valid_revision(previous) or not valid_revision(target):
        raise QueueError('invalid_revision')
    if previous == target:
        return []
    revisions = git('rev-list', '--first-parent', '--reverse', previous + '..' + target).splitlines()
    if not revisions or len(revisions) > 10000 or any(not valid_revision(sha) for sha in revisions):
        raise QueueError('invalid_history')
    urls, last = [], previous
    for sha in revisions:
        parent = git('rev-parse', '--verify', sha + '^1')
        if parent != last:
            raise QueueError('cursor_not_on_first_parent')
        marker = git('diff', '--no-renames', '--name-only', parent, sha, '--', MARKER)
        if marker not in ('', MARKER):
            raise QueueError('invalid_policy_diff')
        if not marker:
            urls.extend(changed(parent, sha))
        last = sha
    if last != target:
        raise QueueError('history_incomplete')
    # A URL changed in multiple eligible commits needs only the latest page.
    return list(dict.fromkeys(urls))


def legacy_items(path=ROOT / legacy_queue.DEFAULT_QUEUE_PATH):
    """Import the existing snapshot once; never turn an ambiguous item pending."""
    if not Path(path).is_file():
        raise QueueError('legacy_queue_missing')
    data = legacy_queue.load_queue(path)
    pending, uncertain = [], []
    if data.get('version') != 1 or len(data['items']) > 10000:
        raise QueueError('invalid_legacy_queue')
    for url, item in data['items'].items():
        if not isinstance(item, dict) or item.get('url') != url:
            raise QueueError('invalid_legacy_item')
        state, rev = item.get('state'), item.get('revision')
        if state not in ('pending', 'in_flight', 'uncertain', 'done') or not valid_revision(rev):
            raise QueueError('invalid_legacy_item')
        try:
            allowed_urls([url])
        except ActionError:
            continue  # A removed/noncanonical page must not be submitted.
        if state == 'pending':
            pending.append(url)
        elif state in ('in_flight', 'uncertain'):
            sent = item.get('sent_revision') or rev
            if not valid_revision(sent):
                raise QueueError('invalid_legacy_item')
            uncertain.append((url, sent))
    return pending, uncertain


def prepare(store, repo, gh_token, sha, *, baseline=INITIAL_CURSOR, verify=current_pages,
            validate=ix.validate_live, ancestor=is_ancestor, changes=deployment_changes,
            legacy=legacy_items):
    if not valid_revision(sha) or not valid_revision(baseline) or not ancestor(baseline, sha):
        raise QueueError('invalid_deployment')
    verify(repo, gh_token, sha)
    previous = store.cursor()
    if previous is None:
        store.initialize(baseline)
        previous = baseline
    if previous != sha and not ancestor(previous, sha):
        raise QueueError('cursor_not_ancestor')
    pending, uncertain = legacy() if previous == baseline else ([], [])
    urls = list(dict.fromkeys(pending + (changes(previous, sha) if previous != sha else [])))
    for url in urls:
        allowed_urls([url])
    validate(urls)
    verify(repo, gh_token, sha)
    for url, sent in uncertain:
        store.import_uncertain(url, sha, sent, previous)
    for url in urls:
        store.enqueue(url, sha, previous)
    if previous != sha:
        store.advance(previous, sha)
    return {'queued_or_updated': len(urls), 'legacy_uncertain': len(uncertain)}


def drain(store, token, *, verify, validate=ix.validate_live, request=api, limit=None):
    if not isinstance(token, str) or not token or '\n' in token or '\r' in token:
        raise QueueError('provider_not_configured')
    # Process each eligible canonical page once per invocation, up to the
    # provider's actual quota. Remaining items persist for the next run.
    if limit is None:
        limit = len(PAGES)
    if type(limit) is not int or not 1 <= limit <= len(PAGES):
        raise QueueError('invalid_limit')
    results, excluded = [], []
    for _ in range(limit):
        claim = store.claim(excluded)
        if claim is None:
            break
        url, revision = claim
        try:
            allowed_urls([url])
        except ActionError:
            store.uncertain(url, revision, marker='preflight')
            results.append({'url': url, 'status': 'no_longer_canonical'})
            continue
        try:
            verify()
            validate([url])
            verify()
        except Exception:
            store.release(url, revision)
            return {'status': 'preflight_failed', 'results': results}
        attempted = False
        def observed(endpoint, credential, scheme, method='GET', body=None):
            nonlocal attempted
            if method == 'POST':
                store.mark_attempted(url, revision)
                attempted = True
            return request(endpoint, credential, scheme, method=method, body=body)
        try:
            response = yandex_action(token, [url], True, request=observed, manage_sitemap=False)
            entries = response.get('recrawl') if isinstance(response, dict) else None
            if not isinstance(entries, list) or len(entries) != 1 or entries[0].get('url') != url:
                raise QueueError('invalid_provider_response')
            status = entries[0].get('status')
            if status == 'accepted':
                task = entries[0].get('task_id')
                if not attempted or not valid_task(task):
                    raise QueueError('invalid_provider_receipt')
                store.receipt(url, revision, task)
                store.finish(url, revision, task)
                results.append({'url': url, 'status': status, 'task_id': task})
            elif status == 'quota_exhausted':
                store.release(url, revision, quota_confirmed=attempted)
                results.append({'url': url, 'status': status})
                return {'status': 'quota_exhausted', 'results': results}
            elif status == 'already_added' and attempted:
                # A documented 409 is an explicit rejection of this POST, not
                # an ambiguous acceptance. Keep this revision pending for a
                # future run, without starving other URLs behind it.
                store.release(url, revision, quota_confirmed=True)
                excluded.append(url)
                results.append({'url': url, 'status': 'already_added_deferred'})
            else:
                raise QueueError('invalid_provider_status')
        except Exception:
            # If a receipt was saved or a DB mutation timed out, recovery reads
            # the durable claim on the next run instead of repeating the POST.
            if attempted:
                results.append({'url': url, 'status': 'outcome_unconfirmed'})
            else:
                try:
                    store.release(url, revision)
                except Exception:
                    pass
                results.append({'url': url, 'status': 'not_submitted_or_claim_unconfirmed'})
            return {'status': 'unconfirmed', 'results': results}
    return {'status': 'ok', 'results': results}


def check_context(env):
    if (env.get('GITHUB_REPOSITORY_ID') != '1102759388'
            or env.get('GITHUB_REPOSITORY_OWNER_ID') != '243865161'
            or env.get('GITHUB_REF') != 'refs/heads/main'
            or env.get('GITHUB_EVENT_NAME') not in ('workflow_run', 'schedule', 'workflow_dispatch')
            or env.get('GITHUB_RUN_ATTEMPT') != '1'
            or env.get('SCM_YANDEX_RECRAWL_AUTHORIZED') != 'true'
            or env.get('QUEUE_MODE') not in ('run', 'inspect')):
        raise QueueError('context_rejected')
    if env.get('GITHUB_EVENT_NAME') != 'workflow_dispatch' and env.get('QUEUE_MODE') != 'run':
        raise QueueError('invalid_mode')


def main():
    stage = 'context'
    try:
        check_context(os.environ)
        account = os.environ.pop('CLOUDFLARE_ACCOUNT_ID', '')
        token = os.environ.pop('CLOUDFLARE_API_TOKEN', '')
        yandex = os.environ.pop('SCM_WM_YANDEX_ACCESS_TOKEN', '')
        gh_token = os.environ.pop('GITHUB_TOKEN', '')
        repo = os.environ.get('GITHUB_REPOSITORY', '')
        sha = ix.git('rev-parse', 'HEAD')
        stage = 'storage_identity_and_schema'
        store = D1Queue(account, token)
        if os.environ['QUEUE_MODE'] == 'inspect':
            stage = 'storage_inspect'
            counts = store.counts()
            print('::notice title=Yandex durable queue::mode=inspect; initialized=' + str(store.cursor() is not None).lower()
                  + '; ' + '; '.join(k + '=' + str(v) for k, v in counts.items()) + '; provider_writes=0')
            return 0
        stage = 'deployment_reconciliation'
        prepared = prepare(store, repo, gh_token, sha)
        print('::notice title=Yandex durable queue stage::deployment_reconciled', flush=True)
        stage = 'claim_recovery'
        recovered = store.recover_interrupted()
        print('::notice title=Yandex durable queue stage::claims_recovered', flush=True)
        stage = 'provider_submissions'
        result = drain(store, yandex, verify=lambda: current_pages(repo, gh_token, sha))
        counts = store.counts()
        tallies = Counter(item['status'] for item in result['results'])
        print('::notice title=Yandex durable queue::status=' + result['status']
              + '; enqueued=' + str(prepared['queued_or_updated']) + '; recovered_claims=' + str(recovered)
              + '; accepted=' + str(tallies['accepted']) + '; pending=' + str(counts['pending'])
              + '; uncertain=' + str(counts['uncertain']) + '; indexing_not_guaranteed')
        if result['results'] or counts['uncertain']:
            stage = 'private_notification'
            unresolved = store.unresolved() if counts['uncertain'] else []
            text = ('Устойчивая очередь переобхода Яндекса. Принятая заявка не гарантирует обход или индексацию. '
                    'Неопределённые заявки требуют сверки и не повторяются автоматически.\n'
                    + json.dumps({'result': result, 'counts': counts, 'unresolved': unresolved},
                                 ensure_ascii=False, indent=2))
            try:
                bot, chat = telegram_report.preflight_sensitive()
                telegram_report.send_sensitive_text(text, bot, chat)
                print('::notice title=Yandex durable queue::private_delivery_confirmed')
            except Exception:
                print('::warning title=Yandex durable queue::notification_unconfirmed; durable_state_preserved', file=sys.stderr)
        return 0 if result['status'] in ('ok', 'quota_exhausted') else 1
    except Exception:
        print('::error title=Yandex durable queue::stage=' + stage +
              '; run_unconfirmed; inspect_persistent_state_before_retry', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
