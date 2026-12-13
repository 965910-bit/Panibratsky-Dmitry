import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import webmaster_d1_queue_live as live
from webmaster_actions import BASE
from webmaster_d1_initialize import INSERT_SQL, META_SQL
from webmaster_d1_queue_sql import SCHEMA

A, B, C = 'a' * 40, 'b' * 40, 'c' * 40
U, V = BASE + 'about.html', BASE + 'wiki.html'
TASK = '00000000-1111-2222-3333-444444444444'
ACCOUNT = 'a' * 32
ENDPOINT = ('https://api.cloudflare.com/client/v4/accounts/' + ACCOUNT
            + '/d1/database/00000000-1111-2222-3333-444444444444/query')


class SQLiteCloudflare:
    """In-memory single-statement D1 response fixture; never contacts a provider."""
    def __init__(self):
        self.db = sqlite3.connect(':memory:', isolation_level=None)
        self.db.row_factory = sqlite3.Row
        for sql in (*SCHEMA, META_SQL, INSERT_SQL):
            self.db.execute(sql)
        self.calls = []

    def fetch(self, url, token, body=None):
        if url != ENDPOINT or not isinstance(body, dict):
            raise AssertionError('unexpected endpoint')
        self.calls.append(body)
        cursor = self.db.execute(body['sql'], body.get('params', []))
        rows = [dict(row) for row in cursor.fetchall()] if cursor.description else []
        return {'success': True, 'result': [{'success': True, 'results': rows}]}

    def queue(self):
        return live.D1Queue(ACCOUNT, 'token', fetch=self.fetch, locate_db=lambda *_a, **_k: ENDPOINT)


def provider_request(*, quota=10, outcome='accepted'):
    calls = []
    def request(url, token, scheme, method='GET', body=None):
        calls.append((url, method, body))
        if url.endswith('/user'):
            return {'user_id': 1}
        if url.endswith('/hosts'):
            return {'hosts': [{'ascii_host_url': BASE, 'host_id': 'https:scm-news.ru:443', 'verified': True}]}
        if url.endswith('/recrawl/quota'):
            return {'quota_remainder': quota}
        if url.endswith('/recrawl/queue') and method == 'POST':
            if outcome == 'timeout':
                raise TimeoutError('secret')
            if outcome == 'already_added':
                from webmaster_actions import ApiError
                raise ApiError(409, 'URL_ALREADY_ADDED')
            return {'task_id': TASK, 'quota_remainder': max(quota - 1, 0)}
        raise AssertionError('unexpected request')
    return request, calls


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.cf = SQLiteCloudflare()
        self.store = self.cf.queue()
        self.store.initialize(A)

    def tearDown(self):
        self.cf.db.close()

    def enqueue(self, url=U, target=B, previous=A):
        self.store.enqueue(url, target, previous)

    def test_schema_is_exact_and_every_request_is_single_statement(self):
        self.assertEqual(self.store.cursor(), A)
        self.assertTrue(all('batch' not in body and isinstance(body.get('sql'), str) for body in self.cf.calls))
        self.cf.db.execute("UPDATE wm_meta SET marker='other'")
        with self.assertRaises(live.QueueError):
            self.cf.queue()

    def test_enqueue_is_idempotent_and_cursor_compare_and_swap(self):
        self.enqueue(); self.enqueue()
        self.assertEqual(self.store.counts()['pending'], 1)
        self.store.advance(A, B)
        with self.assertRaises(live.QueueError): self.enqueue(V, C, A)
        self.assertEqual(self.store.cursor(), B)
        self.assertEqual(self.store.counts()['pending'], 1)

    def test_new_revision_during_claim_is_pending_after_receipt(self):
        self.enqueue(); self.store.advance(A, B)
        self.assertEqual(self.store.claim(), (U, B))
        self.store.mark_attempted(U, B)
        self.store.enqueue(U, C, B)
        self.store.receipt(U, B, TASK)
        self.store.finish(U, B, TASK)
        row = self.cf.db.execute('SELECT revision,sent_revision,state,task_id FROM wm_queue WHERE url=?', (U,)).fetchone()
        self.assertEqual(tuple(row), (C, B, 'pending', TASK))
        self.assertEqual(self.store.claim(), (U, C))

    def test_recover_unattempted_claim_without_provider_request(self):
        self.enqueue(); self.assertEqual(self.store.claim(), (U, B))
        self.assertEqual(self.store.recover_interrupted(), 1)
        self.assertEqual(self.store.counts()['pending'], 1)
        self.assertEqual(self.store.claim(), (U, B))

    def test_recover_attempt_without_receipt_marks_only_that_url_uncertain(self):
        self.enqueue(U); self.enqueue(V)
        url, revision = self.store.claim(); self.store.mark_attempted(url, revision)
        self.assertEqual(self.store.recover_interrupted(), 1)
        self.assertEqual(self.store.counts()['uncertain'], 1)
        self.assertEqual(self.store.unresolved(),
                         [{'url': url, 'revision': B, 'sent_revision': B, 'task_id': 'attempted'}])
        self.assertIsNotNone(self.store.claim())  # Other URLs continue.

    def test_saved_receipt_recovers_after_interruption_without_resubmit(self):
        self.enqueue(); self.store.claim(); self.store.mark_attempted(U, B)
        self.store.receipt(U, B, TASK)
        self.assertEqual(self.store.recover_interrupted(), 1)
        self.assertEqual(self.store.counts()['done'], 1)
        self.assertIsNone(self.store.claim())
        self.assertEqual(self.cf.db.execute('SELECT task_id FROM wm_queue').fetchone()[0], TASK)

    def test_duplicate_receipt_must_match_exact_url_and_revision(self):
        self.enqueue(); self.store.claim(); self.store.mark_attempted(U, B)
        self.cf.db.execute('INSERT INTO wm_receipts(task_id,url,revision) VALUES(?,?,?)', (TASK, V, A))
        with self.assertRaises(live.QueueError): self.store.receipt(U, B, TASK)
        self.assertEqual(self.store.counts()['in_flight'], 1)

    def test_legacy_uncertainty_survives_newer_revision(self):
        self.store.import_uncertain(U, B, A, A)
        self.store.enqueue(U, B, A)
        row = self.cf.db.execute('SELECT revision,sent_revision,state FROM wm_queue').fetchone()
        self.assertEqual(tuple(row), (B, A, 'uncertain'))
        self.assertIsNone(self.store.claim())

    def test_preparation_replays_partial_enqueue_before_advancing_cursor(self):
        real_enqueue = self.store.enqueue
        calls = []
        def fail_second(url, target, previous):
            calls.append(url)
            if len(calls) == 2: raise TimeoutError('storage')
            return real_enqueue(url, target, previous)
        opts = dict(baseline=A, verify=lambda *_: None, validate=lambda *_: None,
                    ancestor=lambda *_: True, changes=lambda *_: [U, V], legacy=lambda: ([], []))
        with mock.patch.object(self.store, 'enqueue', side_effect=fail_second):
            with self.assertRaises(TimeoutError): live.prepare(self.store, 'a/b', 'gh', B, **opts)
        self.assertEqual(self.store.cursor(), A)
        self.assertEqual(self.store.counts()['pending'], 1)
        result = live.prepare(self.store, 'a/b', 'gh', B, **opts)
        self.assertEqual(result['queued_or_updated'], 2)
        self.assertEqual(self.store.cursor(), B)
        self.assertEqual(self.store.counts()['pending'], 2)

    def test_live_validation_failure_never_advances_or_posts(self):
        with self.assertRaises(ValueError):
            live.prepare(self.store, 'a/b', 'gh', B, baseline=A, verify=lambda *_: None,
                         validate=mock.Mock(side_effect=ValueError()), ancestor=lambda *_: True,
                         changes=lambda *_: [U], legacy=lambda: ([], []))
        self.assertEqual(self.store.cursor(), A)
        self.assertEqual(self.store.counts()['pending'], 0)

    def test_accepted_recrawl_records_a_receipt_before_done(self):
        self.enqueue()
        request, calls = provider_request()
        answer = live.drain(self.store, 'yandex', verify=lambda: None, validate=lambda _: None, request=request)
        self.assertEqual(answer['status'], 'ok')
        self.assertEqual(answer['results'], [{'url': U, 'status': 'accepted', 'task_id': TASK}])
        self.assertEqual(self.store.counts()['done'], 1)
        self.assertEqual(self.cf.db.execute('SELECT task_id,url,revision FROM wm_receipts').fetchone()[:], (TASK, U, B))
        self.assertEqual(sum(method == 'POST' for _, method, _ in calls), 1)

    def test_quota_exhaustion_remains_pending_and_does_not_post(self):
        self.enqueue()
        request, calls = provider_request(quota=0)
        answer = live.drain(self.store, 'yandex', verify=lambda: None, validate=lambda _: None, request=request)
        self.assertEqual(answer['status'], 'quota_exhausted')
        self.assertEqual(self.store.counts()['pending'], 1)
        self.assertFalse(any(method == 'POST' for _, method, _ in calls))

    def test_ambiguous_post_never_retries_and_does_not_block_other_urls(self):
        self.enqueue(U); self.enqueue(V)
        request, calls = provider_request(outcome='timeout')
        answer = live.drain(self.store, 'yandex', verify=lambda: None, validate=lambda _: None, request=request)
        self.assertEqual(answer['status'], 'unconfirmed')
        self.assertEqual(sum(method == 'POST' for _, method, _ in calls), 1)
        self.assertEqual(self.store.recover_interrupted(), 1)
        self.assertEqual(self.store.counts()['uncertain'], 1)
        self.assertIsNotNone(self.store.claim())
        self.assertNotIn('secret', str(answer))

    def test_already_added_is_deferred_without_starving_other_urls(self):
        self.enqueue(U); self.enqueue(V)
        request, calls = provider_request(outcome='already_added')
        answer = live.drain(self.store, 'yandex', verify=lambda: None, validate=lambda _: None, request=request)
        self.assertEqual([item['status'] for item in answer['results']],
                         ['already_added_deferred', 'already_added_deferred'])
        self.assertEqual(self.store.counts()['pending'], 2)
        self.assertEqual(self.store.counts()['uncertain'], 0)
        self.assertEqual(self.store.counts()['done'], 0)
        self.assertEqual(sum(method == 'POST' for _, method, _ in calls), 2)
        self.assertIsNotNone(self.store.claim())  # Available again on a later run.

    def test_default_run_has_no_five_page_batch_cap(self):
        urls = [live.ix.BASE + page for page in live.PAGES[1:8]]
        for url in urls: self.enqueue(url)
        attempts = []
        def request(endpoint, token, scheme, method='GET', body=None):
            if endpoint.endswith('/user'): return {'user_id': 1}
            if endpoint.endswith('/hosts'):
                return {'hosts': [{'ascii_host_url': live.ix.BASE, 'host_id': 'https:scm-news.ru:443', 'verified': True}]}
            if endpoint.endswith('/recrawl/quota'): return {'quota_remainder': 100}
            if endpoint.endswith('/recrawl/queue') and method == 'POST':
                attempts.append(body['url'])
                return {'task_id': f'00000000-1111-2222-3333-{len(attempts):012d}', 'quota_remainder': 99}
            raise AssertionError(endpoint)
        answer = live.drain(self.store, 'yandex', verify=lambda: None, validate=lambda _: None, request=request)
        self.assertEqual(answer['status'], 'ok')
        self.assertEqual(len(attempts), 7)
        self.assertEqual(self.store.counts()['done'], 7)

    def test_failed_live_preflight_releases_claim_without_network(self):
        self.enqueue()
        request = mock.Mock()
        answer = live.drain(self.store, 'yandex', verify=lambda: None,
                            validate=mock.Mock(side_effect=ValueError()), request=request)
        self.assertEqual(answer['status'], 'preflight_failed')
        self.assertEqual(self.store.counts()['pending'], 1)
        request.assert_not_called()


class PlanningTests(unittest.TestCase):
    def test_missing_legacy_snapshot_never_silently_discards_pending_work(self):
        with self.assertRaises(live.QueueError):
            live.legacy_items('/nonexistent/queue.json')

    def test_catchup_honors_each_first_parent_opt_out(self):
        one, two, three = '1'*40, '2'*40, '3'*40
        def git(*args):
            if args[0] == 'rev-list': return '\n'.join([one, two, three])
            if args[0] == 'rev-parse': return {one:A, two:one, three:two}[args[-1][:-2]]
            if args[0] == 'diff': return live.MARKER if args[4] == two else ''
            raise AssertionError(args)
        def changed(parent, sha): return {one:[U], two:[V], three:[U]}[sha]
        self.assertEqual(live.deployment_changes(A, three, git=git, changed=changed), [U])

    def test_workflow_has_durable_storage_no_masked_failures_and_shared_sender_lock(self):
        workflows = Path(__file__).resolve().parents[1] / '.github' / 'workflows'
        queue = (workflows / 'recrawl-json-queue-auto.yml').read_text(encoding='utf-8')
        self.assertIn('workflow_run:', queue)
        self.assertIn('schedule:', queue)
        self.assertIn('python scripts/webmaster_d1_queue_live.py', queue)
        self.assertNotIn('continue-on-error', queue)
        self.assertNotIn('git push', queue)
        for filename in ('recrawl-json-queue-auto.yml', 'yandex-recrawl.yml', 'yandex-permissions-audit.yml'):
            self.assertIn('group: yandex-recrawl', (workflows / filename).read_text(encoding='utf-8'))
        google = (workflows / 'webmaster-after-pages.yml').read_text(encoding='utf-8')
        self.assertIn('inputs[operation]=gsc_sitemap', google)
        self.assertNotIn('SCM_WM_YANDEX_ACCESS_TOKEN', google)

    def test_rejects_bad_context_before_storage(self):
        with mock.patch.dict('os.environ', {}, clear=True), \
             mock.patch.object(live, 'D1Queue') as store, mock.patch('builtins.print'):
            self.assertEqual(live.main(), 1)
        store.assert_not_called()

if __name__ == '__main__': unittest.main()
