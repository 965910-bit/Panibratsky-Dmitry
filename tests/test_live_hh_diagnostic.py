import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import live_hh_diagnostic as live

SHA = 'a' * 40
TOKEN = 'test-token-never-print'
ENV = {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/arena/test',
       'GITHUB_REPOSITORY_ID': live.REPOSITORY_ID, 'GITHUB_REPOSITORY_OWNER_ID': live.OWNER_ID,
       'GITHUB_TOKEN': TOKEN}


def build(sha=SHA, status='built'):
    return json.dumps({'status': status, 'commit': sha}).encode()


class ComparisonTests(unittest.TestCase):
    def test_exact_bytes_for_all_three_files_and_credentials_only_to_github(self):
        expected = {name: (name + '\n').encode() for name in live.FILES}
        calls = []
        def read(url, token=''):
            calls.append((url, token))
            if url == live.BUILD_URL:
                self.assertEqual(token, TOKEN)
                return build()
            self.assertEqual(token, '')
            return expected[url.removeprefix(live.SITE)]
        def blob(sha, name):
            self.assertEqual(sha, SHA)
            return expected[name]
        sha, rows = live.compare(TOKEN, read=read, blob=blob)
        self.assertEqual(sha, SHA)
        self.assertEqual(rows, [(name, len(expected[name]), True) for name in live.FILES])
        self.assertEqual(len(calls), 5)
        self.assertEqual(calls[0], (live.BUILD_URL, TOKEN))
        self.assertEqual(calls[-1], (live.BUILD_URL, TOKEN))

    def test_same_json_with_changed_format_is_not_byte_equal(self):
        def read(url, token=''):
            return build() if url == live.BUILD_URL else b'{"x":1}\n'
        _, rows = live.compare(TOKEN, read=read, blob=lambda sha, name: b'{"x": 1}\n')
        self.assertTrue(all(not matched for _, _, matched in rows))

    def test_build_change_never_returns_a_confirmed_comparison(self):
        builds = iter((build(), build('b' * 40)))
        def read(url, token=''):
            return next(builds) if url == live.BUILD_URL else b'{}'
        with self.assertRaises(live.DiagnosticError):
            live.compare(TOKEN, read=read, blob=lambda sha, name: b'{}')

    def test_invalid_builds_are_rejected_before_site_requests(self):
        for payload in (build(status='building'), build('main'), build('a' * 39),
                        b'{}', b'null', b'not json'):
            with self.subTest(payload=payload):
                calls = []
                def read(url, token=''):
                    calls.append(url)
                    return payload
                with self.assertRaises((live.DiagnosticError, ValueError)):
                    live.compare(TOKEN, read=read, blob=lambda *_: b'')
                self.assertEqual(calls, [live.BUILD_URL])

    def test_blob_uses_only_a_full_sha_fixed_regular_file_and_clean_env(self):
        path = 'data/' + live.FILES[0]
        entry = b'100644 blob ' + (b'b' * 40) + b'\t' + path.encode() + b'\0'
        outputs = iter((entry, b'4\n', b'data'))

        def fake_run(args, **kwargs):
            self.assertEqual(kwargs['cwd'], ROOT)
            self.assertNotIn('GITHUB_TOKEN', kwargs['env'])
            self.assertNotIn('HH_APP_ACCESS_TOKEN', kwargs['env'])
            return type('Result', (), {'stdout': next(outputs)})()

        env = {'GITHUB_TOKEN': TOKEN, 'HH_APP_ACCESS_TOKEN': 'hh-secret', 'PATH': '/usr/bin'}
        with patch.dict(os.environ, env, clear=True), patch.object(live.subprocess, 'run', side_effect=fake_run) as run:
            self.assertEqual(live.git_blob(SHA, live.FILES[0]), b'data')
            self.assertEqual([call.args[0] for call in run.call_args_list], [
                ['git', 'ls-tree', '-z', SHA, '--', path],
                ['git', 'cat-file', '-s', SHA + ':' + path],
                ['git', 'show', SHA + ':' + path],
            ])
            for sha, name in [('main', live.FILES[0]), (SHA, '../secret'), (SHA, 'hh_warehouse.json\n')]:
                with self.assertRaises(live.DiagnosticError):
                    live.git_blob(sha, name)
            self.assertEqual(run.call_count, 3)

    def test_blob_rejects_symlink_oversize_and_changed_size_before_use(self):
        path = 'data/' + live.FILES[0]
        symlink = b'120000 blob ' + (b'b' * 40) + b'\t' + path.encode() + b'\0'
        regular = b'100644 blob ' + (b'b' * 40) + b'\t' + path.encode() + b'\0'
        cases = ((symlink,), (regular, str(live.MAX_RESPONSE + 1).encode() + b'\n'),
                 (regular, b'5\n', b'data'))
        for outputs in cases:
            with self.subTest(outputs=outputs):
                values = iter(outputs)
                fake = lambda *args, **kwargs: type('Result', (), {'stdout': next(values)})()
                with patch.object(live.subprocess, 'run', side_effect=fake):
                    with self.assertRaises(live.DiagnosticError):
                        live.git_blob(SHA, live.FILES[0])


class FetchTests(unittest.TestCase):
    class Response:
        def __init__(self, data=b'{}', status=200):
            self.data, self.status = data, status
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, limit): return self.data[:limit]

    def test_read_only_fixed_urls_and_no_redirects_or_cross_origin_token(self):
        class Opener:
            def __init__(self): self.requests = []
            def open(self, req, timeout):
                self.requests.append((req, timeout))
                return FetchTests.Response()
        opener = Opener()
        with patch.object(live.urllib.request, 'build_opener', return_value=opener) as build_opener:
            live.read_url(live.BUILD_URL, TOKEN)
            live.read_url(live.SITE + live.FILES[0])
            self.assertTrue(all(call.args[0] is live.NoRedirect for call in build_opener.call_args_list))
            api, public = [pair[0] for pair in opener.requests]
            self.assertEqual(api.get_method(), 'GET')
            self.assertEqual(api.get_header('Authorization'), 'Bearer ' + TOKEN)
            self.assertIsNone(public.get_header('Authorization'))
            self.assertEqual(public.get_header('Accept-encoding'), 'identity')
            with self.assertRaises(live.DiagnosticError): live.read_url(live.SITE + live.FILES[0], TOKEN)
            with self.assertRaises(live.DiagnosticError): live.read_url(live.BUILD_URL)
            with self.assertRaises(live.DiagnosticError): live.read_url('https://elsewhere.invalid/')
            self.assertEqual(len(opener.requests), 2)
        self.assertIsNone(live.NoRedirect().redirect_request(None, None, 302, '', {}, 'https://elsewhere.invalid/'))

    def test_rejects_non_200_or_oversized_data(self):
        for response in (self.Response(status=302), self.Response(data=b'x' * (live.MAX_RESPONSE + 1))):
            with self.subTest(status=response.status, size=len(response.data)):
                opener = type('Opener', (), {'open': lambda self, req, timeout: response})()
                with patch.object(live.urllib.request, 'build_opener', return_value=opener):
                    with self.assertRaises(live.DiagnosticError):
                        live.read_url(live.SITE + live.FILES[0])


class ContextTests(unittest.TestCase):
    def test_blocked_contexts_make_no_requests(self):
        for change in ({'GITHUB_EVENT_NAME': 'schedule'}, {'GITHUB_REF': 'refs/heads/main'},
                       {'GITHUB_REF': 'refs/tags/v1'}, {'GITHUB_REPOSITORY_ID': '1'},
                       {'GITHUB_REPOSITORY_OWNER_ID': '1'}, {'GITHUB_TOKEN': ''}):
            env = dict(ENV, **change)
            with self.subTest(change=change), patch.dict(os.environ, env, clear=True), \
                 patch.object(live, 'compare') as compare, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(live.main(), 1)
                compare.assert_not_called()

    def test_success_mismatch_and_exception_are_reported_without_secret(self):
        rows = [(name, 10, True) for name in live.FILES]
        for result, exit_code in (((SHA, rows), 0), ((SHA, rows[:-1] + [(live.FILES[-1], 10, False)]), 1)):
            out, err = io.StringIO(), io.StringIO()
            with patch.dict(os.environ, ENV, clear=True), patch.object(live, 'compare', return_value=result), \
                 contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(live.main(), exit_code)
                self.assertNotIn('GITHUB_TOKEN', os.environ)
            self.assertNotIn(TOKEN, out.getvalue() + err.getvalue())
            self.assertEqual('all_three_match=true' in out.getvalue(), exit_code == 0)
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, ENV, clear=True), patch.object(live, 'compare', side_effect=RuntimeError(TOKEN)), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(live.main(), 1)
        self.assertNotIn(TOKEN, out.getvalue() + err.getvalue())

    def test_workflow_never_collects_or_uses_app_in_live_mode(self):
        workflow = (ROOT / '.github/workflows/hh_analytics.yml').read_text(encoding='utf-8')
        collect = workflow.split('  collect-data:\n', 1)[1].split('\n  publication-diagnostic:', 1)[0]
        app = workflow.split('  publication-diagnostic:\n', 1)[1].split('\n  monitor-diagnostic:', 1)[0]
        monitor = workflow.split('  monitor-diagnostic:\n', 1)[1].split('\n  live-data-diagnostic:', 1)[0]
        for job in (collect, app, monitor):
            self.assertIn('inputs.test_live_data != true', job.splitlines()[0])
        job = workflow.split('  live-data-diagnostic:\n', 1)[1]
        self.assertIn("if: github.event_name == 'workflow_dispatch' && inputs.test_live_data == true", job)
        self.assertIn("github.ref == 'refs/heads/main'", job)
        for flag in ('test_monitor', 'test_publication_app', 'capture_to_branch'):
            self.assertIn('inputs.' + flag + ' == true', job)
        self.assertIn('contents: read', job)
        self.assertIn('pages: read', job)
        self.assertNotIn(': write', job)
        self.assertNotIn('git push', job)
        self.assertNotIn('secrets.', job)
        self.assertIn('fetch-depth: 0', job)
        self.assertIn('persist-credentials: false', job)


if __name__ == '__main__':
    unittest.main()
