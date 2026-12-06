"""Test that CI fixture text cannot accidentally create Actions annotations."""
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / 'scripts/run_ci_test.py'


class RunCITestTests(unittest.TestCase):
    def invoke(self, *args, actions=True):
        env = dict(os.environ)
        if actions:
            env['GITHUB_ACTIONS'] = 'true'
        else:
            env.pop('GITHUB_ACTIONS', None)
        return subprocess.run([sys.executable, str(WRAPPER), *args], env=env,
                              capture_output=True, text=True, timeout=20)

    def test_fixture_commands_are_between_random_stop_and_resume_markers(self):
        result = self.invoke(sys.executable, '-c', 'print("::error title=Fixture::not a real failure")')
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 3)
        match = re.fullmatch(r'::stop-commands::([0-9a-f]{64})', lines[0])
        self.assertIsNotNone(match)
        self.assertEqual(lines[1], '::error title=Fixture::not a real failure')
        self.assertEqual(lines[2], f'::{match.group(1)}::')
        again = self.invoke(sys.executable, '-c', 'print("ok")')
        self.assertNotEqual(again.stdout.splitlines()[0], lines[0])

    def test_stderr_is_combined_before_the_resume_marker(self):
        result = self.invoke(sys.executable, '-c',
                             'import sys; print("::warning::fixture stderr", file=sys.stderr, flush=True)')
        self.assertEqual(result.returncode, 0)
        lines = result.stdout.splitlines()
        marker = lines[0].split('::')[-1]
        self.assertEqual(lines[1], '::warning::fixture stderr')
        self.assertEqual(lines[2], f'::{marker}::')
        self.assertEqual(result.stderr, '')

    def test_failures_propagate_and_resume_commands(self):
        result = self.invoke(sys.executable, '-c', 'import sys; print("fixture"); sys.exit(7)')
        self.assertEqual(result.returncode, 7)
        marker = result.stdout.splitlines()[0].split('::')[-1]
        self.assertEqual(result.stdout.splitlines()[-1], f'::{marker}::')
        missing = self.invoke('/definitely-not-a-command-ci-fixture')
        self.assertEqual(missing.returncode, 127)
        marker = missing.stdout.splitlines()[0].split('::')[-1]
        self.assertEqual(missing.stdout.splitlines()[-1], f'::{marker}::')

    def test_local_run_has_no_actions_control_commands(self):
        result = self.invoke(sys.executable, '-c', 'print("ordinary output")', actions=False)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, 'ordinary output\n')

    def test_workflows_wrap_test_output_but_keep_real_failures(self):
        for name in ('site-tests.yml', 'update_news.yml', 'check_broken_links.yml',
                     'analytics-private-snapshot.yml'):
            text = (ROOT / '.github/workflows' / name).read_text(encoding='utf-8')
            for line in text.splitlines():
                if 'python -m unittest discover' in line:
                    self.assertIn('scripts/run_ci_test.py python -m unittest discover', line, name)
        site = (ROOT / '.github/workflows/site-tests.yml').read_text(encoding='utf-8')
        self.assertIn('scripts/run_ci_test.py npm run test:browser', site)
        self.assertIn('scripts/run_ci_test.py npm run test:node', site)
        self.assertIn('::error title=Browser regression failed::', site)
        self.assertIn('exit "$result"', site)


if __name__ == '__main__':
    unittest.main()
