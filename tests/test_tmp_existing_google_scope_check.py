"""Offline synthetic tests for fixed flags from existing OAuth responses."""
import contextlib
import io
import json
import sys
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import tmp_existing_google_scope_check as diagnostic

PRIVATE = 'synthetic-secret-and-extra-scope'
CREDS = ('synthetic-client', PRIVATE, 'synthetic-refresh')


class Response:
    def __init__(self, value):
        self.raw = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.limit = None
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self, limit):
        self.limit = limit
        return self.raw[:limit]


def allowed_env():
    return {'GITHUB_REPOSITORY_ID': diagnostic.REPOSITORY_ID, 'GITHUB_REF': diagnostic.BRANCH,
            'GITHUB_EVENT_NAME': 'push', 'GITHUB_RUN_ATTEMPT': '1'}


class ExistingScopeTest(unittest.TestCase):
    def test_fixed_flags_only_scope_values_and_tokens_are_not_emitted(self):
        scope = diagnostic.SCOPE_PREFIX + 'analytics.edit ' + diagnostic.SCOPE_PREFIX + 'webmasters ' + PRIVATE
        response = Response({'access_token': PRIVATE, 'scope': scope})
        opener = mock.Mock(return_value=response)
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            status, flags = diagnostic.check(CREDS, opener=opener)
        self.assertEqual(status, 'ok')
        self.assertEqual(flags['ga4_edit'], 'present')
        self.assertEqual(flags['webmasters'], 'present')
        self.assertEqual(flags['ga4_readonly'], 'absent')
        self.assertNotIn(PRIVATE, str(flags) + out.getvalue() + err.getvalue())
        request = opener.call_args.args[0]
        self.assertEqual(request.full_url, diagnostic.GOOGLE_TOKEN_URL)
        self.assertNotIn(PRIVATE, request.full_url)
        self.assertEqual(request.get_method(), 'POST')
        self.assertEqual(urllib.parse.parse_qs(request.data.decode())['grant_type'], ['refresh_token'])
        self.assertEqual(response.limit, diagnostic.MAX_OAUTH_BODY + 1)
        self.assertEqual(opener.call_args.kwargs['timeout'], 20)
        with mock.patch('urllib.request.build_opener') as builder:
            builder.return_value.open.return_value = Response({'access_token': PRIVATE, 'scope': scope})
            diagnostic.check(CREDS)
            self.assertIs(builder.call_args.args[0], diagnostic.NoRedirect)

    def test_missing_scope_or_bad_responses_are_unknown_not_absent(self):
        for payload in ({}, {'access_token': PRIVATE}, {'access_token': PRIVATE, 'scope': ''},
                        {'access_token': PRIVATE, 'scope': 'x\ny'}, b'not-json', b'x' * 20000):
            with self.subTest(payload=type(payload).__name__):
                status, flags = diagnostic.check(CREDS, opener=mock.Mock(return_value=Response(payload)))
                self.assertEqual(status, 'unconfirmed')
                self.assertTrue(all(v == 'unknown' for v in flags.values()))
        status, flags = diagnostic.check(CREDS, opener=mock.Mock(side_effect=RuntimeError(PRIVATE)))
        self.assertEqual(status, 'unconfirmed')
        self.assertNotIn(PRIVATE, str(flags))
        opener = mock.Mock()
        self.assertEqual(diagnostic.check(('', '', ''), opener=opener)[0], 'unavailable')
        opener.assert_not_called()

    def test_gate_blocks_other_repository_branch_event_and_attempt(self):
        for key, value in [('GITHUB_REPOSITORY_ID', '0'), ('GITHUB_REF', 'refs/heads/main'),
                           ('GITHUB_EVENT_NAME', 'workflow_dispatch'), ('GITHUB_RUN_ATTEMPT', '2')]:
            with self.subTest(key=key), contextlib.redirect_stderr(io.StringIO()), \
                    mock.patch.object(diagnostic, 'check') as inspect:
                self.assertEqual(diagnostic.main({**allowed_env(), key: value}, inspect=inspect), 1)
                inspect.assert_not_called()

    def test_main_accepts_only_fixed_outputs_for_three_existing_credentials(self):
        inspect = mock.Mock(side_effect=[('ok', {'webmasters': 'present', 'ga4_edit': PRIVATE}),
                                         RuntimeError(PRIVATE), (PRIVATE, PRIVATE)])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(diagnostic.main({**allowed_env(), 'SECRET': PRIVATE}, inspect=inspect), 0)
        text = out.getvalue()
        self.assertEqual(inspect.call_count, 3)
        self.assertIn('source=ga4_users; status=ok; webmasters=present', text)
        self.assertIn('source=bigquery; status=unconfirmed', text)
        self.assertIn('ga4_edit=unknown', text)
        self.assertNotIn(PRIVATE, text)


if __name__ == '__main__':
    unittest.main()
