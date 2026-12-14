import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import dependabot_safe_merge as module
from dependabot_safe_merge import allowed_change


class DependabotSafeMergeTests(unittest.TestCase):
    def setUp(self):
        self.old_package = {'devDependencies': {'playwright-core': '1.65.1', 'axe-core': '4.14.1'}, 'scripts': {'test': 'safe'}}
        self.new_package = copy.deepcopy(self.old_package)
        self.new_package['devDependencies']['playwright-core'] = '1.65.2'
        self.old_lock = {'lockfileVersion': 3, 'packages': {'': {'devDependencies': {'playwright-core': '1.65.1'}},
                         'node_modules/playwright-core': {'version': '1.65.1', 'dev': True}}}
        self.new_lock = copy.deepcopy(self.old_lock)
        self.new_lock['packages']['']['devDependencies']['playwright-core'] = '1.65.2'
        self.new_lock['packages']['node_modules/playwright-core'] = {'version': '1.65.2', 'dev': True,
            'resolved': 'https://registry.npmjs.org/playwright-core/-/playwright-core-1.65.2.tgz', 'integrity': 'sha512-fixture'}

    def check(self):
        return allowed_change(self.old_package, self.new_package, self.old_lock, self.new_lock)

    def test_matching_patch_only_is_allowed(self):
        self.assertTrue(self.check())

    def test_minor_major_prerelease_and_downgrade_denied(self):
        for version in ('1.66.0', '2.0.0', '1.65.0', '1.65.2-beta.1', '^1.65.2'):
            with self.subTest(version=version):
                self.setUp()
                self.new_package['devDependencies']['playwright-core'] = version
                self.assertFalse(self.check())

    def test_unrelated_changes_and_untrusted_registry_denied(self):
        self.new_package['scripts']['test'] = 'unexpected'
        self.assertFalse(self.check())
        self.setUp()
        self.new_lock['packages']['']['devDependencies']['other'] = '1.0.0'
        self.assertFalse(self.check())
        self.setUp()
        self.new_lock['packages']['node_modules/playwright-core']['resolved'] = 'https://example.invalid/package.tgz'
        self.assertFalse(self.check())
        self.setUp()
        self.new_lock['packages']['node_modules/playwright-core']['hasInstallScript'] = True
        self.assertFalse(self.check())

    def test_eligibility_requires_real_bot_current_base_and_clean_checks(self):
        from unittest.mock import patch
        base, head = 'a' * 40, 'b' * 40
        pr = {'number': 12, 'state': 'open', 'draft': False, 'user': {'login': 'dependabot[bot]'},
              'base': {'ref': 'main', 'sha': base}, 'head': {'sha': head, 'repo': {'full_name': 'owner/repo'}},
              'mergeable': True, 'mergeable_state': 'clean'}
        def fake_api(endpoint, *args):
            if endpoint.endswith('/branches/main'):
                return {'commit': {'sha': base}}
            raise AssertionError(endpoint)
        def fake_list(endpoint):
            if endpoint.endswith('/files'):
                return [{'filename': 'package.json', 'status': 'modified'},
                        {'filename': 'package-lock.json', 'status': 'modified'}]
            raise AssertionError(endpoint)
        def fake_read(repo, path, sha):
            return {('package.json', base): self.old_package, ('package.json', head): self.new_package,
                    ('package-lock.json', base): self.old_lock, ('package-lock.json', head): self.new_lock}[(path, sha)]
        with patch.object(module, 'api', side_effect=fake_api), patch.object(module, 'api_list', side_effect=fake_list), \
                patch.object(module, 'read_json_at', side_effect=fake_read):
            self.assertTrue(module.eligible('owner/repo', pr))
            for field, value in [('mergeable_state', 'blocked'), ('mergeable', False), ('draft', True)]:
                candidate = copy.deepcopy(pr)
                candidate[field] = value
                self.assertFalse(module.eligible('owner/repo', candidate))
            candidate = copy.deepcopy(pr)
            candidate['user']['login'] = 'someone-else'
            self.assertFalse(module.eligible('owner/repo', candidate))
            candidate = copy.deepcopy(pr)
            candidate['head']['repo']['full_name'] = 'fork/repo'
            self.assertFalse(module.eligible('owner/repo', candidate))
        with patch.object(module, 'api', return_value={'commit': {'sha': 'c' * 40}}):
            self.assertFalse(module.eligible('owner/repo', pr))

    def test_no_candidate_is_a_noop_even_when_policy_is_unavailable(self):
        import contextlib
        import io
        import os
        from unittest.mock import patch
        env = {'GITHUB_REPOSITORY': 'owner/repo', 'GH_TOKEN': 'fixture'}
        pulls = [{'number': 1, 'user': {'login': 'person'}}]
        with patch.dict(os.environ, env, clear=True), patch.object(module, 'api_list', return_value=pulls), \
                patch.object(module, 'policy', side_effect=AssertionError('must not run')) as policy, \
                patch.object(module.subprocess, 'run') as merge, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(module.main(), 0)
        policy.assert_not_called()
        merge.assert_not_called()

    def test_readonly_scan_does_not_require_app_or_policy(self):
        import contextlib
        import io
        import os
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'output'
            env = {'GITHUB_REPOSITORY': 'owner/repo', 'GH_TOKEN': 'read-only', 'GITHUB_OUTPUT': str(output)}
            cases = [([], 'false'), ([{'user': {'login': 'person'}}], 'false'),
                     ([{'user': {'login': 'dependabot[bot]'}}], 'true')]
            for pulls, expected in cases:
                with self.subTest(pulls=pulls), patch.dict(os.environ, env, clear=True), \
                        patch.object(module, 'api_list', return_value=pulls), \
                        patch.object(module, 'policy', side_effect=AssertionError('must not run')), \
                        patch.object(module.subprocess, 'run') as merge, contextlib.redirect_stdout(io.StringIO()):
                    output.write_text('')
                    self.assertEqual(module.main(['--scan']), 0)
                    self.assertEqual(output.read_text(), f'has_candidate={expected}\n')
                    merge.assert_not_called()

    def test_scan_fails_closed_on_malformed_authors(self):
        import contextlib
        import io
        import os
        from unittest.mock import patch
        env = {'GITHUB_REPOSITORY': 'owner/repo', 'GH_TOKEN': 'read-only'}
        with patch.dict(os.environ, env, clear=True), patch.object(module, 'api_list', return_value=[{'user': None}]), \
                patch.object(module, 'policy') as policy, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(module.main(['--scan']), 1)
        policy.assert_not_called()

    def test_policy_failure_blocks_an_eligible_candidate(self):
        import contextlib
        import io
        import os
        from unittest.mock import patch
        env = {'GITHUB_REPOSITORY': 'owner/repo', 'GH_TOKEN': 'fixture'}
        item = {'number': 10, 'user': {'login': 'dependabot[bot]'}}
        pr = {'number': 10, 'head': {'sha': 'a' * 40}}
        with patch.dict(os.environ, env, clear=True), patch.object(module, 'api_list', return_value=[item]), \
                patch.object(module, 'api', return_value=pr), patch.object(module, 'eligible', return_value=True), \
                patch.object(module, 'policy', side_effect=ValueError('unsafe')), \
                patch.object(module.subprocess, 'run') as merge, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(module.main(), 1)
        merge.assert_not_called()

    def test_changed_candidate_is_not_merged_after_policy_check(self):
        import contextlib
        import io
        import os
        from unittest.mock import patch
        env = {'GITHUB_REPOSITORY': 'owner/repo', 'GH_TOKEN': 'fixture'}
        item = {'number': 10, 'user': {'login': 'dependabot[bot]'}}
        old = {'number': 10, 'head': {'sha': 'a' * 40}}
        new = {'number': 10, 'head': {'sha': 'b' * 40}}
        with patch.dict(os.environ, env, clear=True), patch.object(module, 'api_list', return_value=[item]), \
                patch.object(module, 'api', side_effect=[old, new]), patch.object(module, 'eligible', return_value=True), \
                patch.object(module, 'policy') as policy, patch.object(module.subprocess, 'run') as merge, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(module.main(), 0)
        policy.assert_called_once_with('owner/repo', require_status_check=False)
        merge.assert_not_called()

    def test_eligible_candidate_gets_policy_and_head_rechecked_before_merge(self):
        import contextlib
        import io
        import os
        from unittest.mock import patch
        env = {'GITHUB_REPOSITORY': 'owner/repo', 'GH_TOKEN': 'fixture'}
        item = {'number': 10, 'user': {'login': 'dependabot[bot]'}}
        pr = {'number': 10, 'head': {'sha': 'a' * 40}}
        with patch.dict(os.environ, env, clear=True), patch.object(module, 'api_list', return_value=[item]), \
                patch.object(module, 'api', side_effect=[pr, pr]), patch.object(module, 'eligible', return_value=True) as eligible, \
                patch.object(module, 'policy') as policy, \
                patch.object(module, 'validate_check_state', return_value='success') as check, \
                patch.object(module.subprocess, 'run') as merge, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(module.main(), 0)
        self.assertEqual(policy.call_count, 2)
        self.assertEqual(eligible.call_count, 2)
        check.assert_called_once_with('owner/repo', 'a' * 40)
        merge.assert_called_once_with(['gh', 'pr', 'merge', '10', '--merge', '--match-head-commit',
                                       'a' * 40, '--repo', 'owner/repo'], check=True)

    def test_candidate_without_successful_validate_is_not_merged(self):
        import contextlib
        import io
        import os
        from unittest.mock import patch
        env = {'GITHUB_REPOSITORY': 'owner/repo', 'GH_TOKEN': 'fixture'}
        item = {'number': 10, 'user': {'login': 'dependabot[bot]'}}
        pr = {'number': 10, 'head': {'sha': 'a' * 40}}
        for state in ('waiting', 'failure'):
            with self.subTest(state=state), patch.dict(os.environ, env, clear=True), \
                    patch.object(module, 'api_list', return_value=[item]), \
                    patch.object(module, 'api', side_effect=[pr, pr]), \
                    patch.object(module, 'eligible', return_value=True), \
                    patch.object(module, 'policy'), \
                    patch.object(module, 'validate_check_state', return_value=state), \
                    patch.object(module.subprocess, 'run') as merge, \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(module.main(), 0)
                merge.assert_not_called()

    def test_workflow_never_executes_pr_code_and_uses_scoped_app(self):
        text = (Path(__file__).resolve().parents[1] / '.github/workflows/dependabot-safe-merge.yml').read_text()
        self.assertIn('ref: main', text)
        self.assertIn('persist-credentials: false', text)
        self.assertIn('permission-contents: write', text)
        self.assertIn('permission-pull-requests: write', text)
        self.assertIn('pull-requests: read', text)
        self.assertIn('scripts/dependabot_safe_merge.py --scan', text)
        self.assertLess(text.index('--scan'), text.index('name: Generate scoped app token'))
        self.assertEqual(text.count("if: steps.scan.outputs.has_candidate == 'true'"), 2)
        self.assertIn("github.event.workflow_run.event == 'pull_request'", text)
        self.assertIn("startsWith(github.event.workflow_run.head_branch, 'dependabot/')", text)
        self.assertIn("cron: '41 * * * *'", text)
        self.assertNotIn('pull_request_target:', text)
        self.assertNotIn('--auto', text)


if __name__ == '__main__':
    unittest.main()
