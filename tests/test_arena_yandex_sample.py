"""Temporary diagnostic must be bounded and must never print provider data."""
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import _arena_yandex_sample as diag
import yandex_queries

ENV = {
    'GITHUB_EVENT_NAME': 'workflow_dispatch',
    'GITHUB_REF': diag.BRANCH,
    'GITHUB_REPOSITORY_ID': diag.REPOSITORY_ID,
    'GITHUB_RUN_ATTEMPT': '1',
    'SCM_ARENA_YANDEX_SAMPLE': 'true',
    'SCM_WM_YANDEX_ACCESS_TOKEN': 'private-token',
}
PRIVATE = 'private-search-phrase'


class Responder:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def __call__(self, url, token, scheme, body=None):
        self.calls.append(url)
        if url.endswith('/user'):
            return {'user_id': 123}
        if url.endswith('/hosts'):
            return {'hosts': [{'ascii_host_url': yandex_queries.SITE,
                               'host_id': 'https:scm-news.ru:443', 'verified': True}]}
        return {'queries': self.rows, 'count': len(self.rows)}


class DiagnosticTests(unittest.TestCase):
    def run_sample(self, env, request):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {'QUERIES_WINDOW_DAYS': '30'}, clear=True), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = diag.main(env, request=request)
        text = stdout.getvalue() + stderr.getvalue()
        self.assertNotIn(PRIVATE, text)
        self.assertNotIn('private-token', text)
        self.assertEqual(yandex_queries.ROW_LIMIT, 500)
        return code, text

    def test_one_row_is_checked_in_memory_without_output(self):
        responder = Responder([{'query_id': 'unused-id', 'query_text': PRIVATE,
                                'indicators': {'TOTAL_SHOWS': 5}}])
        code, text = self.run_sample(ENV, responder)
        self.assertEqual(code, 0)
        self.assertIn('positive_row', text)
        self.assertEqual(len(responder.calls), 3)
        query = parse_qs(urlsplit(responder.calls[-1]).query)
        self.assertEqual(query['query_indicator'], ['TOTAL_SHOWS'])
        self.assertEqual(query['limit'], ['1'])
        self.assertEqual(query['offset'], ['0'])
        self.assertNotIn('private-token', responder.calls[-1])

    def test_empty_result_is_not_misreported_as_positive(self):
        code, text = self.run_sample(ENV, Responder([]))
        self.assertEqual(code, 0)
        self.assertIn('empty_or_no_positive_rows', text)

    def test_excess_rows_and_extra_indicators_fail_without_disclosure(self):
        row = {'query_text': PRIVATE, 'indicators': {'TOTAL_SHOWS': 3}}
        for rows in ([row, row], [{'query_text': PRIVATE,
                                   'indicators': {'TOTAL_SHOWS': 3, 'TOTAL_CLICKS': 2}}]):
            code, text = self.run_sample(ENV, Responder(rows))
            self.assertEqual(code, 1)
            self.assertIn('unconfirmed', text)

    def test_wrong_event_branch_or_retry_never_calls_provider(self):
        for key, value in (('GITHUB_EVENT_NAME', 'schedule'), ('GITHUB_REF', 'refs/heads/main'),
                           ('GITHUB_REPOSITORY_ID', 'wrong'), ('GITHUB_RUN_ATTEMPT', '2'),
                           ('SCM_ARENA_YANDEX_SAMPLE', 'false')):
            env = dict(ENV, **{key: value})
            responder = Responder([])
            code, text = self.run_sample(env, responder)
            self.assertEqual(code, 1)
            self.assertEqual(responder.calls, [])
            self.assertIn('unconfirmed', text)


if __name__ == '__main__':
    unittest.main()
