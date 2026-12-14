import base64
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import google_wif_priority_inspection as priority

try:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import x25519
except ImportError:
    x25519 = None

SHA = 'a' * 40
TOKEN = 'a-valid-fixture-token'


def raw_public(key):
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def raw_private(key):
    return key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                             serialization.NoEncryption())


def env_for(key):
    return {
        'GITHUB_ACTIONS': 'true', 'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REF': 'refs/heads/main', 'GITHUB_REF_PROTECTED': 'true',
        'GITHUB_REPOSITORY': 'fixture/repository',
        'GITHUB_REPOSITORY_ID': '1102759388', 'GITHUB_REPOSITORY_OWNER_ID': '243865161',
        'GITHUB_ACTOR_ID': '243865161', 'SCM_WIF_SENDER_ID': '243865161',
        'GITHUB_WORKFLOW_REF': 'fixture/repository/.github/workflows/analytics-ga4-wif.yml@refs/heads/main',
        'GITHUB_RUN_ATTEMPT': '1', 'GITHUB_SHA': SHA, 'SCM_WIF_WORKFLOW_SHA': SHA,
        'GITHUB_RUN_ID': '123456', 'SCM_WIF_OPERATION': priority.OPERATION,
        'SCM_WIF_APPLY': 'false', 'SCM_WIF_EVENT_NAME': '',
        'SCM_WIF_RECIPIENT': base64.b64encode(raw_public(key)).decode('ascii'),
    }


def response(url):
    return {'inspectionResult': {'indexStatusResult': {
        'coverageState': 'Submitted and indexed', 'verdict': 'PASS',
        'robotsTxtState': 'ALLOWED', 'indexingState': 'INDEXING_ALLOWED',
        'pageFetchState': 'SUCCESSFUL', 'googleCanonical': url, 'userCanonical': url,
        'lastCrawlTime': '2026-12-01T02:03:04Z',
    }}}


@unittest.skipUnless(x25519, 'cryptography not installed')
class PriorityInspectionTests(unittest.TestCase):
    def setUp(self):
        self.key = x25519.X25519PrivateKey.generate()
        self.env = env_for(self.key)

    def test_owner_context_is_manual_protected_and_exact(self):
        public, run_id = priority.check_context(self.env)
        self.assertEqual(public, raw_public(self.key))
        self.assertEqual(run_id, '123456')
        bad = {
            'GITHUB_ACTIONS': 'false', 'GITHUB_EVENT_NAME': 'schedule',
            'GITHUB_REF': 'refs/heads/other', 'GITHUB_REF_PROTECTED': 'false',
            'GITHUB_REPOSITORY': 'invalid repo', 'GITHUB_REPOSITORY_ID': '1',
            'GITHUB_REPOSITORY_OWNER_ID': '1', 'GITHUB_ACTOR_ID': '1',
            'SCM_WIF_SENDER_ID': '1', 'GITHUB_RUN_ATTEMPT': '2',
            'GITHUB_WORKFLOW_REF': 'fixture/repository/.github/workflows/other.yml@refs/heads/main',
            'GITHUB_SHA': 'not-a-sha', 'SCM_WIF_WORKFLOW_SHA': 'b' * 40,
            'GITHUB_RUN_ID': '0', 'SCM_WIF_OPERATION': 'gsc_inspection_preview',
            'SCM_WIF_APPLY': 'true', 'SCM_WIF_EVENT_NAME': 'unexpected',
            'SCM_WIF_RECIPIENT': 'bad-key',
        }
        for name, value in bad.items():
            with self.subTest(name=name):
                altered = dict(self.env, **{name: value})
                with self.assertRaises(priority.InspectionError):
                    priority.check_context(altered)
        low_order = dict(self.env, SCM_WIF_RECIPIENT=base64.b64encode(bytes(32)).decode())
        with self.assertRaises(priority.InspectionError):
            priority.check_context(low_order)

    def test_invalid_context_fails_before_google_calls_and_sanitizes_errors(self):
        self.env['GITHUB_ACTOR_ID'] = 'someone-else'
        self.env['GSC_WIF_ACCESS_TOKEN'] = TOKEN
        out, err = io.StringIO(), io.StringIO()
        with patch.object(priority, 'inspect_priorities') as read, redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(priority.main([], self.env), 1)
        read.assert_not_called()
        self.assertNotIn('GSC_WIF_ACCESS_TOKEN', self.env)
        self.assertNotIn(TOKEN, out.getvalue() + err.getvalue())
        self.assertNotIn('someone-else', out.getvalue() + err.getvalue())
        self.assertIn('google_writes=0', err.getvalue())

    def test_check_config_does_not_read_google(self):
        with patch.object(priority, 'inspect_priorities') as read, redirect_stdout(io.StringIO()):
            self.assertEqual(priority.main(['--check-config'], self.env), 0)
        read.assert_not_called()

    def test_exact_priority_set_is_read_once_and_has_bounded_fields(self):
        visited = []
        def call(token, url, prop):
            visited.append((token, url, prop))
            return response(url)
        now = datetime(2026, 12, 4, tzinfo=timezone.utc)
        report = priority.inspect_priorities(TOKEN, verify=lambda t: 'siteOwner', call=call, now=now)
        self.assertTrue(report['complete'])
        self.assertEqual(report['completed'], 4)
        self.assertEqual([item[1] for item in visited], list(priority.PRIORITY_URLS))
        self.assertTrue(all(item[0] == TOKEN and item[2] == priority.DOMAIN_PROPERTY for item in visited))
        self.assertEqual(report['rows'][0]['coverage'], 'submitted_indexed')
        self.assertEqual(report['rows'][0]['last_crawl_time'], '2026-12-01T02:03:04Z')
        self.assertEqual(report['rows'][0]['google_canonical_url'], priority.PRIORITY_URLS[0])
        self.assertNotIn(TOKEN, json.dumps(report))

    def test_invalid_identity_prevents_inspection(self):
        call = Mock()
        for token, permission in (('', 'siteOwner'), (TOKEN, 'siteFullUser')):
            with self.subTest(token=token, permission=permission):
                with self.assertRaises(priority.InspectionError):
                    priority.inspect_priorities(token, verify=lambda _: permission, call=call)
        call.assert_not_called()

    def test_partial_result_stops_without_retry_and_never_keeps_error_text(self):
        calls = []
        def call(token, url, prop):
            calls.append(url)
            if len(calls) == 2:
                raise urllib.error.HTTPError('https://fixture.invalid/secret', 429, 'secret message', {}, None)
            return response(url)
        report = priority.inspect_priorities(TOKEN, verify=lambda _: 'siteOwner', call=call)
        self.assertFalse(report['complete'])
        self.assertEqual(report['completed'], 1)
        self.assertEqual(report['error'], 'http_429')
        self.assertEqual(calls, list(priority.PRIORITY_URLS[:2]))
        self.assertNotIn('secret', json.dumps(report))

    def test_unknown_values_and_external_canonical_are_not_trusted(self):
        def call(token, url, prop):
            data = response(url)
            result = data['inspectionResult']['indexStatusResult']
            result.update(coverageState='provider private text', verdict='provider private text',
                          googleCanonical='https://elsewhere.invalid/secret',
                          userCanonical='javascript:bad', lastCrawlTime='malformed')
            return data
        row = priority.inspect_priorities(TOKEN, verify=lambda _: 'siteOwner', call=call)['rows'][0]
        self.assertEqual(row['coverage'], 'other_or_unknown')
        self.assertEqual(row['verdict'], 'UNKNOWN')
        self.assertIsNone(row['google_canonical_url'])
        self.assertIsNone(row['user_canonical_url'])
        self.assertIsNone(row['last_crawl_time'])
        self.assertNotIn('private text', json.dumps(row))
        self.assertNotIn('elsewhere.invalid', json.dumps(row))

    def test_ciphertext_roundtrip_authentication_and_run_binding(self):
        report = {'secret': 'fixture-canary', 'rows': [{'url': priority.PRIORITY_URLS[0]}]}
        envelope = priority.encrypt_report(report, raw_public(self.key), '123456')
        self.assertNotIn('fixture-canary', json.dumps(envelope))
        self.assertNotIn(priority.PRIORITY_URLS[0], json.dumps(envelope))
        self.assertEqual(priority.decrypt_report(envelope, raw_private(self.key), '123456'), report)
        wrong_key = x25519.X25519PrivateKey.generate()
        with self.assertRaises(InvalidTag):
            priority.decrypt_report(envelope, raw_private(wrong_key), '123456')
        with self.assertRaises(priority.InspectionError):
            priority.decrypt_report(envelope, raw_private(self.key), '999')
        tampered = dict(envelope)
        cipher = bytearray(base64.b64decode(tampered['ciphertext'])); cipher[0] ^= 1
        tampered['ciphertext'] = base64.b64encode(cipher).decode()
        with self.assertRaises(InvalidTag):
            priority.decrypt_report(tampered, raw_private(self.key), '123456')
        malformed = dict(envelope, nonce='not base64')
        with self.assertRaises(priority.InspectionError):
            priority.decrypt_report(malformed, raw_private(self.key), '123456')

    def test_main_writes_only_encrypted_output_and_removes_token_from_env(self):
        report = {'complete': True, 'rows': [{'data': 'sensitive-fixture-canary'}]}
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'output'
            output.write_text('')
            self.env.update(RUNNER_TEMP=tmp, GITHUB_OUTPUT=str(output), GSC_WIF_ACCESS_TOKEN=TOKEN)
            out, err = io.StringIO(), io.StringIO()
            with patch.object(priority, 'inspect_priorities', return_value=report) as read, redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(priority.main([], self.env), 0)
            read.assert_called_once_with(TOKEN)
            self.assertNotIn('GSC_WIF_ACCESS_TOKEN', self.env)
            raw = (Path(tmp) / priority.OUTPUT).read_text()
            self.assertNotIn('sensitive-fixture-canary', raw + out.getvalue() + err.getvalue())
            self.assertNotIn(TOKEN, raw + out.getvalue() + err.getvalue())
            self.assertEqual((Path(tmp) / priority.OUTPUT).stat().st_mode & 0o777, 0o600)
            self.assertEqual(priority.decrypt_report(json.loads(raw), raw_private(self.key), '123456'), report)
            self.assertEqual(output.read_text(), 'ready=true\n')

    def test_partial_report_is_encrypted_but_step_fails(self):
        report = {'complete': False, 'rows': [{'data': 'partial-canary'}]}
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'output'; output.write_text('')
            self.env.update(RUNNER_TEMP=tmp, GITHUB_OUTPUT=str(output), GSC_WIF_ACCESS_TOKEN=TOKEN)
            with patch.object(priority, 'inspect_priorities', return_value=report), redirect_stdout(io.StringIO()):
                self.assertEqual(priority.main([], self.env), 1)
            encrypted = json.loads((Path(tmp) / priority.OUTPUT).read_text())
            self.assertEqual(priority.decrypt_report(encrypted, raw_private(self.key), '123456'), report)
            self.assertEqual(output.read_text(), 'ready=true\n')

    def test_existing_file_or_symlink_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / priority.OUTPUT
            target.write_text('preserve')
            with self.assertRaises(FileExistsError):
                priority._write_envelope(tmp, {'only': 'ciphertext'})
            self.assertEqual(target.read_text(), 'preserve')
            target.unlink()
            other = Path(tmp) / 'other'; other.write_text('preserve too')
            target.symlink_to(other)
            with self.assertRaises(FileExistsError):
                priority._write_envelope(tmp, {'only': 'ciphertext'})
            self.assertEqual(other.read_text(), 'preserve too')


class WorkflowSafetyTests(unittest.TestCase):
    def test_priority_job_is_owner_only_read_only_and_has_no_telegram(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-wif.yml').read_text(encoding='utf-8')
        job = workflow.split('\n  gsc_priority_encrypted:\n', 1)[1].split('\n  gsc_demand_preview:', 1)[0]
        for text in ("github.event_name == 'workflow_dispatch'", 'github.run_attempt == 1',
                     "github.ref == 'refs/heads/main'", "github.actor_id == '243865161'",
                     'github.event.sender.id == 243865161', "inputs.operation == 'gsc_priority_encrypted'",
                     'inputs.apply == false', "inputs.event_name == ''", 'group: google-full-url-inspection',
                     'access_token_scopes: https://www.googleapis.com/auth/webmasters.readonly',
                     'recipient_public_key', 'retention-days: 1', 'steps.capture.outputs.ready',
                     'if-no-files-found: error', 'persist-credentials: false'):
            self.assertIn(text, job)
        self.assertNotIn('TELEGRAM', job)
        self.assertNotIn('issues: write', job)
        self.assertNotIn('analytics.edit', job)
        self.assertNotIn('access_token_scopes: https://www.googleapis.com/auth/webmasters\n', job)
        self.assertLess(job.index('--check-config'), job.index('google-github-actions/auth@'))


if __name__ == '__main__':
    unittest.main()
