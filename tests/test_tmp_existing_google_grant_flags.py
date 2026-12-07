"""Synthetic-only tests: no Google network and no real credentials."""
import contextlib
import hashlib
import io
import json
import sys
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tmp_existing_google_grant_flags as diagnostic

PRIVATE = 'synthetic-secret-never-log'
CREDS = ('synthetic-client', PRIVATE, 'synthetic-refresh')
REF = 'refs/heads/arena/example'
REF_HASH = hashlib.sha256(REF.encode()).hexdigest()


class Response:
    def __init__(self, value):
        self.raw = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.read_limit = None
    def __enter__(self): return self
    def __exit__(self, *_args): return False
    def read(self, limit):
        self.read_limit = limit
        return self.raw[:limit]


def environment():
    return {'GITHUB_REPOSITORY_ID': diagnostic.REPOSITORY_ID, 'GITHUB_REF': REF,
            'GITHUB_EVENT_NAME': 'push', 'GITHUB_RUN_ATTEMPT': '1'}


class ExistingGrantFlagsTests(unittest.TestCase):
    def test_each_group_only_emits_fixed_flags(self):
        for group, (_, expected, alternatives) in diagnostic.GROUPS.items():
            with self.subTest(group=group):
                payload = {'access_token': PRIVATE, 'scope': expected + ' ' + PRIVATE}
                response = Response(payload)
                opener = mock.Mock(return_value=response)
                with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                    status, flags = diagnostic.check(group, CREDS, opener=opener)
                self.assertEqual(status, 'ok')
                self.assertEqual(flags, {'expected_scope': 'present', 'api_alternative': 'absent'})
                self.assertNotIn(PRIVATE, str(flags) + out.getvalue() + err.getvalue())
                request = opener.call_args.args[0]
                self.assertEqual(request.full_url, diagnostic.GOOGLE_TOKEN_URL)
                self.assertNotIn(PRIVATE, request.full_url)
                self.assertEqual(request.get_method(), 'POST')
                self.assertEqual(urllib.parse.parse_qs(request.data.decode())['grant_type'], ['refresh_token'])
                self.assertEqual(response.read_limit, diagnostic.MAX_OAUTH_BODY + 1)
                self.assertEqual(opener.call_args.kwargs['timeout'], 20)
                alt_response = Response({'access_token': PRIVATE, 'scope': alternatives[0]})
                result = diagnostic.check(group, CREDS, opener=mock.Mock(return_value=alt_response))
                self.assertEqual(result, ('ok', {'expected_scope': 'absent', 'api_alternative': 'present'}))
        with mock.patch('urllib.request.build_opener') as builder:
            builder.return_value.open.return_value = Response({'access_token': PRIVATE, 'scope': 'unrelated'})
            diagnostic.check('bigquery', CREDS)
            self.assertIs(builder.call_args.args[0], diagnostic.NoRedirect)

    def test_all_bigquery_alternatives_are_detected(self):
        for alternate in diagnostic.GROUPS['bigquery'][2]:
            with self.subTest(alternate=alternate):
                response = Response({'access_token': PRIVATE, 'scope': alternate})
                _, flags = diagnostic.check('bigquery', CREDS, opener=mock.Mock(return_value=response))
                self.assertEqual(flags['api_alternative'], 'present')

    def test_bad_responses_fail_unknown_without_output(self):
        payloads = ({}, {'access_token': PRIVATE}, {'access_token': PRIVATE, 'scope': ''},
                    {'access_token': PRIVATE, 'scope': 'x\ny'}, {'access_token': PRIVATE, 'scope': 'x\ty'},
                    b'not-json', b'x' * (diagnostic.MAX_OAUTH_BODY + 1))
        for payload in payloads:
            with self.subTest(payload=type(payload).__name__):
                status, flags = diagnostic.check('bigquery', CREDS, opener=mock.Mock(return_value=Response(payload)))
                self.assertEqual(status, 'unconfirmed')
                self.assertEqual(set(flags.values()), {'unknown'})
                self.assertNotIn(PRIVATE, str(flags))
        for opener in (mock.Mock(side_effect=RuntimeError(PRIVATE)),
                       mock.Mock(side_effect=urllib.error.HTTPError('https://example.invalid', 403, PRIVATE, {},
                                                                    io.BytesIO(PRIVATE.encode())))):
            status, flags = diagnostic.check('gtm', CREDS, opener=opener)
            self.assertEqual(status, 'unconfirmed')
            self.assertNotIn(PRIVATE, str(flags))
        opener = mock.Mock()
        self.assertEqual(diagnostic.check('gtm', ('', '', ''), opener=opener)[0], 'unavailable')
        self.assertEqual(diagnostic.check('unrecognized', CREDS, opener=opener)[0], 'unavailable')
        opener.assert_not_called()

    def test_gate_precedes_credentials_and_blocks_wrong_context(self):
        with mock.patch.object(diagnostic, 'REF_SHA256', REF_HASH):
            for key, value in [('GITHUB_REPOSITORY_ID', '0'), ('GITHUB_REF', 'refs/heads/other'),
                               ('GITHUB_EVENT_NAME', 'workflow_dispatch'), ('GITHUB_RUN_ATTEMPT', '2')]:
                with self.subTest(key=key, value=value), contextlib.redirect_stderr(io.StringIO()), \
                        mock.patch.object(diagnostic, 'check') as inspect:
                    self.assertEqual(diagnostic.main({**environment(), key: value}, inspect=inspect), 1)
                    inspect.assert_not_called()
            inspect = mock.Mock()
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(diagnostic.main(environment(), inspect=inspect, gate_only=True), 0)
            inspect.assert_not_called()

    def test_main_sanitizes_and_requires_complete_results(self):
        inspect = mock.Mock(side_effect=[('ok', {'expected_scope': 'present', 'api_alternative': 'absent'}),
                                         RuntimeError(PRIVATE), (PRIVATE, {'expected_scope': PRIVATE})])
        with mock.patch.object(diagnostic, 'REF_SHA256', REF_HASH), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(diagnostic.main(environment(), inspect=inspect), 1)
        self.assertEqual(inspect.call_count, 3)
        self.assertIn('source=ga4_users; status=ok; expected_scope=present; api_alternative=absent', out.getvalue())
        self.assertIn('source=bigquery; status=unconfirmed; expected_scope=unknown', out.getvalue())
        self.assertNotIn(PRIVATE, out.getvalue())
        valid = mock.Mock(return_value=('ok', {'expected_scope': 'absent', 'api_alternative': 'present'}))
        with mock.patch.object(diagnostic, 'REF_SHA256', REF_HASH), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(diagnostic.main(environment(), inspect=valid), 0)

    def test_workflow_runs_gate_and_synthetic_tests_before_secrets(self):
        root = Path(__file__).resolve().parents[1]
        text = (root / '.github/workflows/tmp-existing-google-grant-flags.yml').read_text(encoding='utf-8')
        self.assertIn('github.run_attempt == \'1\'', text)
        self.assertLess(text.index('test_tmp_existing_google_grant_flags.py'), text.index(' --gate'))
        self.assertLess(text.index(' --gate'), text.index('secrets.SCM_GA4_USERS_CLIENT_ID'))
        self.assertNotIn('schedule:', text)
        self.assertNotIn('upload-artifact', text)


if __name__ == '__main__':
    unittest.main()
