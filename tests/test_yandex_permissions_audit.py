"""Permission probes must never publish raw Yandex responses or retry writes."""
import contextlib
import io
import json
import os
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import yandex_permissions_audit as a

TASK = 'c7fe80c0-36e3-11e6-8b2d-df96aa592c0a'
ENV = {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/main',
       'GITHUB_REPOSITORY_ID': '1102759388', 'GITHUB_RUN_ATTEMPT': '1',
       'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true', 'SCM_WM_YANDEX_ACCESS_TOKEN': 'secret-token'}


class Response:
    def __init__(self, data, status=200):
        self.data, self.status = json.dumps(data).encode(), status
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self, size): return self.data[:size]


class VerdictTests(unittest.TestCase):
    def test_fixed_categories_do_not_echo_arbitrary_error_data(self):
        for result, expected in [
            ({'ok': True}, 'ok'),
            ({'ok': False, 'status': 403, 'scope_required': True, 'error_message': 'private'}, 'NO_SCOPE'),
            ({'ok': False, 'status': 403}, 'FORBIDDEN'),
            ({'ok': False, 'status': 401}, 'TOKEN_UNAUTHORIZED'),
            ({'ok': False, 'status': 504}, 'server_504'),
            ({'ok': False, 'status': None, 'error_code': 'private'}, 'NETWORK_OR_INVALID_RESPONSE'),
        ]:
            self.assertEqual(a.verdict(result), expected)

    def test_get_body_is_discarded_and_post_keeps_only_valid_receipt(self):
        body = {'queries': [{'query_text': 'private query'}], 'task_id': TASK,
                'quota_remainder': 49, 'secret': 'secret-token'}
        opener = mock.Mock()
        opener.open.return_value = Response(body, 202)
        with mock.patch.object(a.urllib.request, 'build_opener', return_value=opener):
            read = a.call(a.YANDEX_API + '/test', 'token')
            write = a.call(a.YANDEX_API + '/test', 'token', method='POST', body={'url': a.SITE})
        self.assertEqual(read['detail'], {})
        self.assertEqual(write['detail'], {'task_id': TASK, 'quota_remainder': 49})
        self.assertNotIn('private query', str((read, write)))
        self.assertNotIn('secret-token', str((read, write)))

    def test_http_error_uses_only_a_scope_category(self):
        raw = json.dumps({'error_message': 'Required scope: private secret-token'}).encode()
        error = urllib.error.HTTPError(a.YANDEX_API + '/test', 403, 'x', {}, io.BytesIO(raw))
        opener = mock.Mock()
        opener.open.side_effect = error
        with mock.patch.object(a.urllib.request, 'build_opener', return_value=opener):
            result = a.call(a.YANDEX_API + '/test', 'token')
        self.assertEqual(a.verdict(result), 'NO_SCOPE')
        self.assertNotIn('private', str(result))
        self.assertNotIn('secret-token', str(result))


class AuditTests(unittest.TestCase):
    def read(self, url, token):
        if url.endswith('/user'):
            return {'user_id': 1}
        return {'hosts': [{'ascii_host_url': a.SITE, 'verified': True,
                           'host_id': 'https:scm-news.ru:443'}]}

    def test_default_is_read_only_and_raw_responses_do_not_enter_report(self):
        calls = []
        def request(url, token, method, body):
            calls.append(method)
            return {'ok': True, 'status': 200, 'detail': {'queries': 'private query', 'secret': 'secret-token'}}
        text, complete = a.audit('token', read=self.read, request=request)
        self.assertTrue(complete)
        self.assertNotIn('POST', calls)
        self.assertIn('recrawl_post: не запрашивался', text)
        self.assertNotIn('private query', text)
        self.assertNotIn('secret-token', text)

    def test_optional_write_is_once_and_receipt_is_private(self):
        calls = []
        def request(url, token, method, body):
            calls.append((method, body))
            return {'ok': True, 'status': 202 if method == 'POST' else 200,
                    'detail': {'task_id': TASK} if method == 'POST' else {}}
        text, complete = a.audit('token', apply_recrawl=True, read=self.read, request=request)
        self.assertTrue(complete)
        self.assertEqual([body for method, body in calls if method == 'POST'], [{'url': a.SITE}])
        self.assertIn(TASK, text)
        self.assertIn('перед повтором', text)

    def test_incomplete_reads_prevent_write(self):
        calls = []
        def request(url, token, method, body):
            calls.append(method)
            return {'ok': False, 'status': 504}
        text, complete = a.audit('token', apply_recrawl=True, read=self.read, request=request)
        self.assertFalse(complete)
        self.assertNotIn('POST', calls)
        self.assertIn('не выполнен', text)

    def test_optional_write_without_valid_receipt_is_unknown(self):
        def request(url, token, method, body):
            return {'ok': True, 'status': 202, 'detail': {'task_id': 'invalid private'}}
        text, complete = a.audit('token', apply_recrawl=True, read=self.read, request=request)
        self.assertFalse(complete)
        self.assertNotIn('invalid private', text)
        self.assertIn('неизвестен', text)

    def test_verified_host_must_be_unique(self):
        for hosts in ([], [{'ascii_host_url': a.SITE, 'host_id': 'h', 'verified': False}],
                      [{'ascii_host_url': a.SITE, 'host_id': 'h', 'verified': True},
                       {'ascii_host_url': a.SITE, 'host_id': 'h2', 'verified': False}]):
            read = lambda url, token: {'user_id': 1} if url.endswith('/user') else {'hosts': hosts}
            with self.subTest(hosts=hosts), self.assertRaises(a.AuditError):
                a.audit('token', read=read, request=mock.Mock())

    def test_exactly_one_optional_post_target_and_reads_for_scope(self):
        rows = a.endpoints(1, 'https:scm-news.ru:443')
        posts = [r for r in rows if r[2] == 'POST']
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0][3]['url'], a.SITE)
        urls = ' '.join(r[1] for r in rows)
        for expected in ('/summary', '/sqi-history', '/search-queries/popular'):
            self.assertIn(expected, urls)
        self.assertTrue(all(':' not in r[1].split('/hosts/')[1].split('/')[0] for r in rows[1:]))


class MainTests(unittest.TestCase):
    def test_preflight_failure_prevents_all_collection_and_writes(self):
        with mock.patch.dict(os.environ, ENV, clear=True), \
                mock.patch.object(a.telegram_report, 'preflight_existing_provider_action', side_effect=RuntimeError('secret-token')), \
                mock.patch.object(a, 'audit') as audit, contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertEqual(a.main(), 1)
            audit.assert_not_called()
            self.assertNotIn('secret-token', log.getvalue())

    def test_result_is_only_sent_privately_and_failed_delivery_is_not_retried(self):
        with mock.patch.dict(os.environ, ENV, clear=True), \
                mock.patch.object(a.telegram_report, 'preflight_existing_provider_action', return_value=('bot', 'chat')), \
                mock.patch.object(a, 'audit', return_value=('private result', True)) as audit, \
                mock.patch.object(a.telegram_report, 'send_sensitive_text', side_effect=RuntimeError('secret-token')) as send, \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(a.main(), 1)
            audit.assert_called_once_with('secret-token', apply_recrawl=False)
            send.assert_called_once_with('private result', 'bot', 'chat')
            self.assertNotIn('private result', out.getvalue() + err.getvalue())
            self.assertNotIn('secret-token', out.getvalue() + err.getvalue())

    def test_no_repeated_or_non_opted_in_run(self):
        for changes in ({'GITHUB_RUN_ATTEMPT': '2'}, {'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'false'},
                        {'GITHUB_EVENT_NAME': 'schedule'}, {'GITHUB_REPOSITORY_ID': 'wrong'}):
            with mock.patch.dict(os.environ, {**ENV, **changes}, clear=True), \
                    mock.patch.object(a, 'audit') as audit, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(a.main(), 1)
                audit.assert_not_called()

    def test_workflow_exposes_private_gate_and_explicit_default_false(self):
        text = (ROOT / '.github/workflows/yandex-permissions-audit.yml').read_text(encoding='utf-8')
        self.assertIn('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED', text)
        self.assertIn('PRIVATE_REPORT_APPROVED_CHAT_ID', text)
        self.assertIn('apply_recrawl:', text)
        self.assertIn('default: false', text)
        self.assertNotIn('GITHUB_STEP_SUMMARY', text)


if __name__ == '__main__': unittest.main()
