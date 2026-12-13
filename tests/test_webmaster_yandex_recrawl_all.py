import contextlib, io, json, os, sys, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import webmaster_yandex_recrawl_all as r
from recipient_fixture import synthetic_policy


def fake_action(token, urls, apply, request=None, *, manage_sitemap=True):
    """Answers in the shape yandex_action returns, without the network."""
    assert len(urls) <= 5, 'guard of five must be respected'
    return {'sitemap': 'not_checked', 'recrawl': [
        {'url': u, 'status': 'would_submit' if not apply else 'accepted',
         'task_id': '00000000-0000-4000-8000-000000000000'} for u in urls]}


class BatchTests(unittest.TestCase):
    def test_five_at_a_time(self):
        self.assertEqual([len(b) for b in r.batches(list(range(12)), 5)], [5, 5, 2])

    def test_limit_one_still_works(self):
        self.assertEqual(len(list(r.batches([1], 5))), 1)


class RunTests(unittest.TestCase):
    def test_dry_run_submits_nothing(self):
        answer = r.run('token', limit=3, apply=False, action=fake_action)
        self.assertFalse(answer['applied'])
        self.assertEqual(answer['tally'], {'would_submit': 3})

    def test_fifty_is_sent_in_ten_batches_of_five(self):
        answer = r.run('token', limit=50, apply=True, action=fake_action)
        self.assertEqual(answer['requested'], 50)
        self.assertEqual(answer['tally'], {'accepted': 50})

    def test_limit_above_fifty_is_refused(self):
        with self.assertRaises(r.ActionError):
            r.run('token', limit=51, apply=False, action=fake_action)

    def test_zero_limit_is_refused(self):
        with self.assertRaises(r.ActionError):
            r.run('token', limit=0, apply=False, action=fake_action)

    def test_quota_exhausted_stops_counting_as_success(self):
        def exhausted(token, urls, apply, request=None, *, manage_sitemap=True):
            return {'sitemap': 'not_checked',
                    'recrawl': [{'url': u, 'status': 'quota_exhausted'} for u in urls]}
        answer = r.run('token', limit=5, apply=True, action=exhausted)
        self.assertEqual(answer['tally'], {'quota_exhausted': 5})

    def test_urls_come_from_the_canonical_pages(self):
        seen = []

        def spy(token, urls, apply, request=None, *, manage_sitemap=True):
            seen.extend(urls)
            return {'sitemap': 'not_checked', 'recrawl': []}
        answer = r.run('token', limit=5, apply=False, action=spy)
        self.assertEqual(len(seen), 5)
        self.assertFalse(answer['complete'])
        self.assertTrue(all(u.startswith('https://scm-news.ru/') for u in seen))

    def test_failed_later_batch_keeps_known_and_unknown_and_defers_rest(self):
        calls = []
        def action(token, urls, apply, request=None, *, manage_sitemap=True):
            calls.append(urls)
            if len(calls) == 2:
                raise TimeoutError('token and outcome unknown')
            return fake_action(token, urls, apply, manage_sitemap=manage_sitemap)
        answer = r.run('token', limit=15, apply=True, action=action)
        self.assertEqual(len(calls), 2)
        self.assertFalse(answer['complete'])
        self.assertEqual(answer['tally'], {'accepted': 5, 'unknown': 5})
        self.assertEqual(len(answer['deferred_urls']), 5)
        self.assertNotIn('token and outcome unknown', str(answer))

    def test_quota_exhaustion_stops_following_batches(self):
        action = mock.Mock(return_value={'recrawl': []})
        def exhausted(token, urls, apply, manage_sitemap):
            return {'recrawl': [{'url': u, 'status': 'quota_exhausted'} for u in urls]}
        action.side_effect = exhausted
        answer = r.run('token', limit=15, apply=True, action=action)
        self.assertEqual(action.call_count, 1)
        self.assertEqual(len(answer['deferred_urls']), 10)
        self.assertFalse(answer['complete'])


class PrivateWorkflowTests(unittest.TestCase):
    ENV = {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/main',
           'GITHUB_REPOSITORY_ID': '1102759388', 'GITHUB_RUN_ATTEMPT': '1',
           'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true', 'SCM_WM_YANDEX_ACCESS_TOKEN': 'secret-token',
           'PRIVATE_REPORT_APPROVED_CHAT_ID': '123456789'}

    def test_preflight_failure_prevents_writes(self):
        with mock.patch.dict(os.environ, self.ENV, clear=True), \
                mock.patch.object(r.telegram_report, 'preflight_existing_provider_action', side_effect=RuntimeError('secret-token')), \
                mock.patch.object(r, 'run') as run, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(r.main(['--apply']), 1)
            run.assert_not_called()
            self.assertNotIn('secret-token', err.getvalue())

    def test_explicit_recrawl_authorization_keeps_private_preflight(self):
        env={**self.ENV,'SCM_YANDEX_RECRAWL_AUTHORIZED':'true'}
        with mock.patch.dict(os.environ,env,clear=True), \
                mock.patch.object(r.telegram_report,'preflight_sensitive',side_effect=RuntimeError('secret')) as private, \
                mock.patch.object(r.telegram_report,'preflight_existing_provider_action') as old, \
                mock.patch.object(r,'run') as run, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(r.main(['--apply']),1)
        private.assert_called_once(); old.assert_not_called(); run.assert_not_called()

    def test_fifty_url_report_is_split_and_delivered_only_to_fake_private_chat(self):
        token, chat = '12345:EXAMPLE_token', '123456789'
        sent = []
        class Response:
            def __init__(self, payload): self.payload = payload
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, limit): return json.dumps(self.payload).encode()[:limit]
        def opener(request, timeout=None):
            method = request.full_url.rsplit('/', 1)[-1]
            body = json.loads(request.data.decode())
            sent.append((method, body))
            result = {'id': int(chat), 'type': 'private'} if method == 'getChat' else {
                'message_id': 1, 'chat': {'id': int(chat), 'type': 'private'}}
            return Response({'ok': True, 'result': result})
        actual_run, actual_send = r.run, r.telegram_report.send_sensitive_text
        with mock.patch.dict(os.environ, self.ENV, clear=True), \
                mock.patch.object(r.telegram_report.report_recipient, 'POLICY', synthetic_policy(token, chat)), \
                mock.patch.object(r.telegram_report, 'preflight_existing_provider_action', return_value=(token, chat)), \
                mock.patch.object(r, 'run', side_effect=lambda t, limit, apply: actual_run(t, limit, apply, action=fake_action)), \
                mock.patch.object(r.telegram_report, 'send_sensitive_text',
                                  side_effect=lambda text, bot, dest: actual_send(text, bot, dest, opener=opener)), \
                mock.patch('urllib.request.build_opener', side_effect=AssertionError('real network forbidden')), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(r.main(['--limit', '50', '--apply']), 0)
        self.assertEqual(sent[0][0], 'getChat')
        self.assertGreater(len(sent), 2)
        self.assertTrue(all(method == 'sendMessage' and body['chat_id'] == chat for method, body in sent[1:]))
        text = ''.join(body['text'] for _, body in sent[1:])
        report = json.loads(text.split('\n', 1)[1])
        self.assertEqual(len(report['results']), 50)
        self.assertTrue(all(row['status'] == 'accepted' for row in report['results']))
        self.assertNotIn('https://scm-news.ru/', out.getvalue() + err.getvalue())
        self.assertNotIn('secret-token', out.getvalue() + err.getvalue())

    def test_workflow_gates_and_passes_inputs_as_environment_not_shell_code(self):
        text = (Path(__file__).resolve().parents[1] / '.github/workflows/yandex-recrawl.yml').read_text(encoding='utf-8')
        self.assertIn('PRIVATE_REPORT_APPROVED_CHAT_ID', text)
        self.assertIn('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED', text)
        self.assertIn('YANDEX_RECRAWL_LIMIT: ${{ inputs.limit }}', text)
        self.assertNotIn('--limit "${{ inputs.limit }}"', text)


if __name__ == '__main__':
    unittest.main()

class TargetedRecrawlTests(unittest.TestCase):
    def test_one_explicit_canonical_page_is_validated_and_sent_once(self):
        env={**PrivateWorkflowTests.ENV, 'GITHUB_REPOSITORY':'owner/repo', 'GITHUB_TOKEN':'gh', 'GITHUB_SHA':'a'*40}
        answer={'complete':True, 'tally':{'accepted':1}, 'results':[], 'deferred_urls':[], 'applied':True, 'requested':1}
        with mock.patch.dict(os.environ,env,clear=True), \
             mock.patch.object(r.telegram_report,'preflight_existing_provider_action',return_value=('bot','chat')), \
             mock.patch.object(r.telegram_report,'send_sensitive_text') as send, \
             mock.patch.object(r,'current_pages') as pages, mock.patch.object(r.ix,'validate_live') as live, \
             mock.patch.object(r,'run',return_value=answer) as run, \
             contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(r.main(['--apply','--url','https://scm-news.ru/prompts.html']),0)
        self.assertEqual(pages.call_count,2)
        live.assert_called_once_with(['https://scm-news.ru/prompts.html'])
        run.assert_called_once_with('secret-token',limit=1,apply=True,urls=['https://scm-news.ru/prompts.html'])
        send.assert_called_once()
        self.assertIn('accepted=1',out.getvalue())
        self.assertNotIn('prompts.html',out.getvalue())

    def test_noncanonical_target_never_reaches_provider(self):
        with mock.patch.dict(os.environ,PrivateWorkflowTests.ENV,clear=True), \
             mock.patch.object(r.telegram_report,'preflight_existing_provider_action',return_value=('bot','chat')), \
             mock.patch.object(r.telegram_report,'send_sensitive_text'), mock.patch.object(r,'run') as run, \
             contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(r.main(['--apply','--url','https://evil.test/']),1)
        run.assert_not_called()
