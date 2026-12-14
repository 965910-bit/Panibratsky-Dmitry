import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from publication_pr import policy_findings, validate_policy


class PublicationPRPolicyTests(unittest.TestCase):
    def setUp(self):
        self.repo = {'allow_auto_merge': True, 'default_branch': 'main'}
        self.rules = [
            {'ruleset_id': 17, 'type': 'pull_request', 'parameters': {'required_approving_review_count': 0}},
            {'ruleset_id': 17, 'type': 'required_status_checks', 'parameters': {
                'strict_required_status_checks_policy': True,
                'required_status_checks': [{'context': 'validate', 'integration_id': 15368}]}},
        ]
        self.details = {17: {'enforcement': 'active', 'current_user_can_bypass': 'never', 'bypass_count': 0}}

    def test_complete_policy_passes(self):
        validate_policy(self.repo, self.rules, self.details)
        self.assertEqual(policy_findings(self.repo, self.rules, self.details), [])

    def test_findings_name_policy_blockers_without_response_data(self):
        self.details[17]['bypass_count'] = 1
        self.rules.pop(1)
        findings = policy_findings(self.repo, self.rules, self.details)
        self.assertIn('bypass_actor_present_or_unknown', findings)
        self.assertIn('strict_validate_check_missing', findings)
        self.assertIn('no_qualifying_ruleset', findings)
        self.assertTrue(all(isinstance(code, str) and code.islower() for code in findings))

    def test_publication_mode_enforces_validate_in_code_not_ruleset(self):
        # The ruleset intentionally has no required status check; without the
        # check rule the publication findings pass, but a bypass still blocks.
        self.rules.pop(1)
        self.assertEqual(policy_findings(self.repo, self.rules, self.details,
                                         require_status_check=False), [])
        validate_policy(self.repo, self.rules, self.details, require_status_check=False)
        self.details[17]['bypass_count'] = 1
        findings = policy_findings(self.repo, self.rules, self.details,
                                   require_status_check=False)
        self.assertIn('bypass_actor_present_or_unknown', findings)
        self.assertNotIn('strict_validate_check_missing', findings)

    def test_findings_cover_repository_and_missing_ruleset_blockers(self):
        findings = policy_findings({'allow_auto_merge': False, 'default_branch': 'other'}, [], {})
        self.assertEqual(set(findings), {
            'auto_merge_disabled', 'default_branch_not_main', 'no_ruleset_applies_to_main'})

    def test_one_qualifying_ruleset_is_enough(self):
        blocked = {'enforcement': 'disabled', 'current_user_can_bypass': 'always', 'bypass_count': 3}
        self.rules.extend([
            {'ruleset_id': 18, 'type': 'pull_request', 'parameters': {'required_approving_review_count': 0}},
            {'ruleset_id': 18, 'type': 'required_status_checks', 'parameters': {
                'strict_required_status_checks_policy': True,
                'required_status_checks': [{'context': 'validate', 'integration_id': 15368}]}},
        ])
        self.details[18] = blocked
        self.assertEqual(policy_findings(self.repo, self.rules, self.details), [])

    def test_rejects_each_missing_safety_condition(self):
        for change in ('disabled', 'bypass', 'loose', 'wrong_app', 'no_pr', 'disabled_auto', 'wrong_branch', 'requires_review', 'unknown_bypass', 'app_bypass'):
            with self.subTest(change=change):
                self.setUp()
                if change == 'disabled': self.details[17]['enforcement'] = 'disabled'
                if change == 'bypass': self.details[17]['bypass_count'] = 1
                if change == 'unknown_bypass': self.details[17]['bypass_count'] = None
                if change == 'app_bypass': self.details[17]['current_user_can_bypass'] = 'always'
                if change == 'loose': self.rules[1]['parameters']['strict_required_status_checks_policy'] = False
                if change == 'wrong_app': self.rules[1]['parameters']['required_status_checks'][0]['integration_id'] = 42
                if change == 'no_pr': self.rules.pop(0)
                if change == 'disabled_auto': self.repo['allow_auto_merge'] = False
                if change == 'wrong_branch': self.repo['default_branch'] = 'other'
                if change == 'requires_review': self.rules[0]['parameters']['required_approving_review_count'] = 1
                with self.assertRaises(ValueError):
                    validate_policy(self.repo, self.rules, self.details)


class ValidateGateTests(unittest.TestCase):
    def fake_call(self, runs):
        return lambda endpoint: {'check_runs': runs}

    def test_requires_github_actions_validate_for_exact_head(self):
        import publication_pr as publisher
        head = 'a' * 40
        good = {'id': 3, 'name': 'validate', 'app': {'id': 15368}, 'head_sha': head,
                'status': 'completed', 'conclusion': 'success'}
        self.assertEqual(publisher.validate_check_state('o/r', head, call=self.fake_call([good])), 'success')
        self.assertEqual(publisher.validate_check_state(
            'o/r', head, call=self.fake_call([dict(good, conclusion='failure')])), 'failure')
        self.assertEqual(publisher.validate_check_state(
            'o/r', head, call=self.fake_call([dict(good, status='in_progress', conclusion=None)])), 'waiting')
        self.assertEqual(publisher.validate_check_state(
            'o/r', head, call=self.fake_call([dict(good, app={'id': 42})])), 'waiting')
        self.assertEqual(publisher.validate_check_state(
            'o/r', head, call=self.fake_call([dict(good, head_sha='b' * 40)])), 'waiting')
        with self.assertRaises(ValueError):
            publisher.validate_check_state('o/r', head, call=lambda endpoint: {})

    def test_wait_polls_until_success_and_never_on_failure_or_timeout(self):
        import publication_pr as publisher
        head = 'a' * 40
        sequence = iter(('waiting', 'success'))
        sleeps = []
        original = publisher.validate_check_state
        try:
            publisher.validate_check_state = lambda *a, **k: next(sequence)
            publisher.wait_for_validate('o/r', head, sleep=sleeps.append, timeout=90, interval=30)
        finally:
            publisher.validate_check_state = original
        self.assertEqual(sleeps, [30])
        with self.assertRaises(ValueError):
            publisher.wait_for_validate('o/r', head, call=self.fake_call([
                {'id': 1, 'name': 'validate', 'app': {'id': 15368}, 'head_sha': head,
                 'status': 'completed', 'conclusion': 'failure'}]), sleep=lambda s: None)
        with self.assertRaises(ValueError):
            publisher.wait_for_validate('o/r', head, call=self.fake_call([]),
                                        sleep=lambda s: None, timeout=0)


class FetchPolicyStateTests(unittest.TestCase):
    def test_reads_ruleset_details_and_graphql_bypass_count(self):
        import publication_pr as publisher
        detail = {'enforcement': 'active', 'current_user_can_bypass': 'never', 'node_id': 'ruleset-node'}
        calls = []
        def fake(endpoint, *args):
            calls.append((endpoint, args))
            if endpoint == 'repos/owner/repo':
                return {'allow_auto_merge': True, 'default_branch': 'main'}
            if endpoint.endswith('/rules/branches/main'):
                return [{'ruleset_id': 17, 'type': 'pull_request', 'parameters': {}}]
            if endpoint.endswith('/rulesets/17'):
                return detail
            if endpoint == 'graphql':
                return {'data': {'node': {'bypassActors': {'totalCount': 0}}}}
            raise AssertionError(endpoint)
        repo, rules, details = publisher.fetch_policy_state('owner/repo', call=fake)
        self.assertEqual(details[17]['bypass_count'], 0)
        self.assertNotIn('bypass_count', detail)
        self.assertEqual([call[0] for call in calls], [
            'repos/owner/repo', 'repos/owner/repo/rules/branches/main',
            'repos/owner/repo/rulesets/17', 'graphql'])

    def test_incomplete_graphql_bypass_count_fails_closed(self):
        import publication_pr as publisher
        def fake(endpoint, *args):
            if endpoint == 'repos/owner/repo':
                return {'allow_auto_merge': True, 'default_branch': 'main'}
            if endpoint.endswith('/rules/branches/main'):
                return [{'ruleset_id': 17, 'type': 'pull_request'}]
            if endpoint.endswith('/rulesets/17'):
                return {'node_id': 'ruleset-node'}
            return {'data': {'node': {}}}
        with self.assertRaises(ValueError):
            publisher.fetch_policy_state('owner/repo', call=fake)


class PaginationTests(unittest.TestCase):
    def test_paginates_on_old_gh_without_slurp_and_stops_on_short_page(self):
        from unittest.mock import patch
        import publication_pr as publisher
        first = [{'number': n} for n in range(100)]
        last = [{'number': 100}]
        with patch.object(publisher, 'api', side_effect=[first, last]) as api:
            self.assertEqual(publisher.api_list('repos/owner/repo/pulls?state=open'), first + last)
        self.assertEqual([call.args[0] for call in api.call_args_list], [
            'repos/owner/repo/pulls?state=open&per_page=100&page=1',
            'repos/owner/repo/pulls?state=open&per_page=100&page=2'])

    def test_malformed_and_truncated_lists_fail_closed(self):
        from unittest.mock import patch
        import publication_pr as publisher
        for response in ({'message': 'bad'}, [None], [{}] * 101):
            with self.subTest(response=response), patch.object(publisher, 'api', return_value=response):
                with self.assertRaises(ValueError):
                    publisher.api_list('repos/owner/repo/pulls')
        with patch.object(publisher, 'api', return_value=[{}] * 100):
            with self.assertRaises(ValueError):
                publisher.api_list('repos/owner/repo/pulls', max_pages=2)
        with self.assertRaises(ValueError):
            publisher.api_list('repos/owner/repo/pulls?page=1')


class PublicationPRIntegrationTests(unittest.TestCase):
    def test_success_path_with_fake_github(self):
        import contextlib
        import io
        import os
        import subprocess
        import tempfile
        from unittest.mock import patch
        import publication_pr as publisher

        with tempfile.TemporaryDirectory() as tmp:
            def git(*args):
                return subprocess.run(['git', '-C', tmp, *args], check=True, capture_output=True, text=True).stdout.strip()
            git('init', '-q')
            git('config', 'user.name', 'Fixture')
            git('config', 'user.email', 'fixture@example.invalid')
            for name in publisher.PATHS['news']:
                path = Path(tmp, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('old')
            marker = Path(tmp, publisher.MARKER)
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text('original marker\n')
            git('add', '.')
            git('commit', '-qm', 'base')
            base = git('rev-parse', 'HEAD')
            Path(tmp, 'data/news.json').write_text('new')
            calls = []
            def fake_api(endpoint, *args):
                calls.append(('api', endpoint))
                if endpoint == 'repos/owner/repo':
                    return {'allow_auto_merge': True, 'default_branch': 'main'}
                if endpoint.endswith('/rules/branches/main'):
                    return [{'ruleset_id': 17, 'type': 'pull_request', 'parameters': {'required_approving_review_count': 0}},
                            {'ruleset_id': 17, 'type': 'required_status_checks', 'parameters': {
                                'strict_required_status_checks_policy': True,
                                'required_status_checks': [{'context': 'validate', 'integration_id': 15368}]}}]
                if endpoint.endswith('/rulesets/17'):
                    return {'enforcement': 'active', 'current_user_can_bypass': 'never', 'node_id': 'ruleset-node'}
                if endpoint == 'repos/owner/repo/branches/main':
                    return {'commit': {'sha': base}, 'protected': True}
                if '?state=open' in endpoint:
                    return []
                if endpoint == 'repos/owner/repo/pulls':
                    return {'number': 7, 'user': {'login': publisher.APP_LOGIN}, 'head': {'sha': git('rev-parse', 'HEAD')},
                            'base': {'ref': 'main'}, 'node_id': 'fixture-node', 'html_url': 'https://example.invalid/pr'}
                if '/check-runs' in endpoint:
                    return {'check_runs': [{'id': 1, 'name': 'validate', 'app': {'id': 15368},
                                            'head_sha': git('rev-parse', 'HEAD'),
                                            'status': 'completed', 'conclusion': 'success'}]}
                if endpoint == 'repos/owner/repo/pulls/7':
                    return {'user': {'login': publisher.APP_LOGIN}, 'head': {'sha': git('rev-parse', 'HEAD')},
                            'base': {'ref': 'main'}, 'state': 'open', 'merged_at': None}
                if endpoint == 'repos/owner/repo/pulls/7/merge':
                    return {'merged': True, 'sha': 'f' * 40}
                if endpoint == 'graphql' and any('bypassActors' in arg for arg in args):
                    return {'data': {'node': {'bypassActors': {'totalCount': 0}}}}
                raise AssertionError(endpoint)
            real_command = publisher.command
            def fake_command(*args, **kwargs):
                if args[:2] == ('git', 'push') or args[:2] == ('gh', 'auth'):
                    calls.append(('command', args))
                    return ''
                return real_command(*args, **kwargs)
            env = {'GITHUB_REPOSITORY': 'owner/repo', 'GITHUB_SHA': base, 'GITHUB_RUN_ID': '123',
                   'GITHUB_RUN_ATTEMPT': '1', 'GITHUB_REF': 'refs/heads/main', 'GH_TOKEN': 'fixture'}
            old = os.getcwd()
            try:
                os.chdir(tmp)
                with patch.dict(os.environ, env), patch.object(sys, 'argv', ['publication_pr', '--kind', 'news']), \
                     patch.object(publisher, 'api', side_effect=fake_api), patch.object(publisher, 'command', side_effect=fake_command), \
                     contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, publisher.main())
                self.assertTrue(any(call[0] == 'command' and call[1][:2] == ('git', 'push') for call in calls))
                self.assertIn(('api', 'graphql'), calls)
                self.assertEqual({publisher.MARKER, 'data/news.json'},
                                 set(git('diff-tree', '--no-commit-id', '--name-only', '-r', 'HEAD').splitlines()))
                import deployment_notification_policy as deployment
                self.assertFalse(deployment.should_notify(git('rev-parse', 'HEAD'), repo=tmp))
                # With unchanged data there is no marker-only commit or push.
                git('reset', '--hard', base)
                calls.clear()
                with patch.dict(os.environ, env), patch.object(sys, 'argv', ['publication_pr', '--kind', 'news']), \
                     patch.object(publisher, 'api', side_effect=fake_api), patch.object(publisher, 'command', side_effect=fake_command), \
                     contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(0, publisher.main())
                self.assertEqual(base, git('rev-parse', 'HEAD'))
                self.assertEqual('original marker\n', marker.read_text())
                self.assertFalse(any(call[0] == 'command' and call[1][:2] == ('git', 'push') for call in calls))
                # A dirty marker blocks publication before a commit or push.
                git('reset', '--hard', base)
                Path(tmp, 'data/news.json').write_text('new')
                marker.write_text('unexpected edit\n')
                calls.clear()
                with patch.dict(os.environ, env), patch.object(sys, 'argv', ['publication_pr', '--kind', 'news']), \
                     patch.object(publisher, 'api', side_effect=fake_api), patch.object(publisher, 'command', side_effect=fake_command), \
                     contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(1, publisher.main())
                self.assertEqual(base, git('rev-parse', 'HEAD'))
                self.assertFalse(any(call[0] == 'command' and call[1][:2] == ('git', 'push') for call in calls))
                # A disabled policy must fail before creating a commit or sending a push.
                git('reset', '--hard', base)
                Path(tmp, 'data/news.json').write_text('new')
                calls.clear()
                def disabled_api(endpoint, *args):
                    if endpoint.endswith('/rules/branches/main'):
                        return []
                    return fake_api(endpoint, *args)
                with patch.dict(os.environ, env), patch.object(sys, 'argv', ['publication_pr', '--kind', 'news']), \
                     patch.object(publisher, 'api', side_effect=disabled_api), patch.object(publisher, 'command', side_effect=fake_command), \
                     contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(1, publisher.main())
                self.assertEqual(base, git('rev-parse', 'HEAD'))
                self.assertFalse(any(call[0] == 'command' and call[1][:2] == ('git', 'push') for call in calls))
                self.assertNotIn(('api', 'graphql'), calls)
                # A main branch advancing after generation must not be pushed.
                calls.clear()
                branch_lookups = []
                def stale_api(endpoint, *args):
                    if endpoint == 'repos/owner/repo/branches/main':
                        branch_lookups.append(1)
                        return {'commit': {'sha': base if len(branch_lookups) == 1 else 'f' * 40}, 'protected': True}
                    return fake_api(endpoint, *args)
                with patch.dict(os.environ, env), patch.object(sys, 'argv', ['publication_pr', '--kind', 'news']), \
                     patch.object(publisher, 'api', side_effect=stale_api), patch.object(publisher, 'command', side_effect=fake_command), \
                     contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(1, publisher.main())
                self.assertFalse(any(call[0] == 'command' and call[1][:2] == ('git', 'push') for call in calls))
                self.assertFalse(any(call[0] == 'command' and call[1][:2] == ('git', 'push') for call in calls))
            finally:
                os.chdir(old)


if __name__ == '__main__':
    unittest.main()
