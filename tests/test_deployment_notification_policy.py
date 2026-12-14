import contextlib
import io
import inspect
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import deployment_notification_policy as policy


class DeploymentNotificationPolicyTests(unittest.TestCase):
    def test_policy_rejects_bad_identity_or_unexpected_git_output(self):
        sha, parent = 'a' * 40, 'b' * 40
        calls = []
        def run(_repo, *args):
            calls.append(args)
            if args == ('rev-parse', 'HEAD'): return (sha + '\n').encode()
            if args == ('rev-parse', '--verify', sha + '^1'): return (parent + '\n').encode()
            if args[:4] == ('diff', '--no-renames', '--name-only', '-z'): return b''
            raise AssertionError(args)
        self.assertTrue(policy.should_notify(sha, run=run))
        self.assertEqual(calls[-1][-2:], ('--', policy.MARKER))
        with self.assertRaises(ValueError): policy.should_notify('not-a-sha', run=run)
        with self.assertRaises(ValueError): policy.should_notify('c' * 40, run=run)
        def bad_diff(repo, *args):
            return b'unexpected\0' if args[0] == 'diff' else run(repo, *args)
        with self.assertRaises(ValueError): policy.should_notify(sha, run=bad_diff)

    def test_marker_change_is_one_deployment_only_even_for_merge_commits(self):
        # An isolated bare object database is a test fixture, not a branch or a push.
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            subprocess.run(['git', 'init', '--bare', '--quiet', str(repo)], check=True)
            env = {**os.environ, 'GIT_AUTHOR_NAME':'Fixture', 'GIT_AUTHOR_EMAIL':'fixture@example.invalid',
                   'GIT_COMMITTER_NAME':'Fixture', 'GIT_COMMITTER_EMAIL':'fixture@example.invalid'}
            def command(*args, data=None):
                return subprocess.run(['git', *args], cwd=repo, input=data, env=env,
                                      check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode().strip()
            def blob(text): return command('hash-object', '-w', '--stdin', data=text.encode())
            marker_blob, one_blob, two_blob = blob('opt-out'), blob('one'), blob('two')
            github_tree = command('mktree', data=f'100644 blob {marker_blob}\tskip-indexing-for-this-deployment\n'.encode())
            def tree(content, marker):
                lines = f'100644 blob {content}\tindex.html\n'
                if marker: lines += f'040000 tree {github_tree}\t.github\n'
                return command('mktree', data=lines.encode())
            def commit(tree_id, parents=()):
                args = ['commit-tree', tree_id]
                for parent in parents: args += ['-p', parent]
                return command(*args, data=b'fixture\n')
            base = commit(tree(one_blob, False))
            other = commit(tree(two_blob, False), (base,))
            merge = commit(tree(two_blob, True), (base, other))
            (repo / 'HEAD').write_text(merge + '\n', encoding='ascii')
            self.assertFalse(policy.should_notify(merge, repo=repo))
            later = commit(tree(one_blob, True), (merge,))
            (repo / 'HEAD').write_text(later + '\n', encoding='ascii')
            self.assertTrue(policy.should_notify(later, repo=repo))
            with self.assertRaises(ValueError): policy.should_notify(merge, repo=repo)

    def test_output_is_fixed_and_errors_block_the_workflow(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'output'
            env = {'DEPLOYED_SHA':'a' * 40, 'GITHUB_OUTPUT':str(output)}
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(policy, 'should_notify', return_value=False), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(policy.main(), 0)
            self.assertEqual(output.read_text(), 'notify=false\n')
            output.unlink()
            log = io.StringIO()
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(policy, 'should_notify', side_effect=ValueError('private')), \
                    contextlib.redirect_stderr(log):
                self.assertEqual(policy.main(), 1)
            self.assertFalse(output.exists())
            self.assertNotIn('private', log.getvalue())
            self.assertIn('blocked', log.getvalue())

    def test_all_automatic_write_steps_require_the_policy(self):
        workflows = ROOT / '.github' / 'workflows'
        indexnow = (workflows / 'indexnow.yml').read_text(encoding='utf-8')
        self.assertIn('id: deployment_policy', indexnow)
        self.assertIn('python scripts/deployment_notification_policy.py', indexnow)
        self.assertIn("- name: Verify deployed pages and notify IndexNow\n        if: steps.deployment_policy.outputs.notify == 'true'", indexnow)
        self.assertIn('DEPLOYED_SHA: ${{ github.event.workflow_run.head_sha }}', indexnow)
        google = (workflows / 'webmaster-after-pages.yml').read_text(encoding='utf-8')
        self.assertIn("steps.policy.outputs.notify == 'true'", google)
        queue = (workflows / 'recrawl-json-queue-auto.yml').read_text(encoding='utf-8')
        self.assertIn("if: github.event_name == 'workflow_run'", queue)
        self.assertIn('DEPLOYED_SHA: ${{ github.event.workflow_run.head_sha }}', queue)
        self.assertIn('run: python scripts/deployment_notification_policy.py', queue)
        self.assertIn("- name: Reconcile the durable queue and submit eligible pages\n"
                      "        if: github.event_name != 'workflow_run' || steps.deployment_policy.outputs.notify == 'true'", queue)
        self.assertIn('python scripts/webmaster_d1_queue_live.py', queue)
        self.assertLess(queue.index('id: deployment_policy'), queue.index('python scripts/webmaster_d1_queue_live.py'))
        import webmaster_d1_queue_live as durable
        self.assertIsNotNone(durable.MARKER)
        self.assertIn("if not marker:", inspect.getsource(durable.deployment_changes))
        ci = (workflows / 'site-tests.yml').read_text(encoding='utf-8')
        self.assertIn('- name: Check deployment notification policy without provider requests', ci)
        self.assertIn('DEPLOYED_SHA: ${{ github.sha }}', ci)
        self.assertIn('run: python scripts/deployment_notification_policy.py', ci)


if __name__ == '__main__':
    unittest.main()
