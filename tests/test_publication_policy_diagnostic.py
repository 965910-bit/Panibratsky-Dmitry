import contextlib
import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import publication_policy_diagnostic as diagnostic

TOKEN = 'app-token-never-print'
ENV = {
    'GITHUB_EVENT_NAME': 'workflow_dispatch',
    'GITHUB_REF': 'refs/heads/arena/test',
    'GITHUB_REPOSITORY': '965910-bit/repo',
    'GITHUB_REPOSITORY_ID': diagnostic.REPOSITORY_ID,
    'GITHUB_REPOSITORY_OWNER_ID': diagnostic.REPOSITORY_OWNER_ID,
    'GH_TOKEN': TOKEN,
}


def ready_state():
    repo = {'allow_auto_merge': True, 'default_branch': 'main'}
    rules = [
        {'ruleset_id': 17, 'type': 'pull_request',
         'parameters': {'required_approving_review_count': 0}},
        {'ruleset_id': 17, 'type': 'required_status_checks', 'parameters': {
            'strict_required_status_checks_policy': True,
            'required_status_checks': [{'context': 'validate', 'integration_id': 15368}]}},
    ]
    details = {17: {'enforcement': 'active', 'current_user_can_bypass': 'never', 'bypass_count': 0}}
    return repo, rules, details


def blocked_state():
    repo, rules, details = ready_state()
    rules.pop()
    details[17]['bypass_count'] = 1
    return repo, rules, details


class DiagnosticTests(unittest.TestCase):
    def run_main(self, env, fetch):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = diagnostic.main(env=env, fetch=fetch)
        return result, out.getvalue(), err.getvalue()

    def test_ready_policy_is_reported_without_secret(self):
        result, out, err = self.run_main(ENV, lambda repository: ready_state())
        self.assertEqual(result, 0)
        self.assertIn('policy_ready=true; blockers=none; candidate_rulesets=1; writes=0', out)
        self.assertNotIn(TOKEN, out + err)

    def test_blockers_are_fixed_codes_and_fail_the_diagnostic(self):
        result, out, err = self.run_main(ENV, lambda repository: blocked_state())
        self.assertEqual(result, 1)
        self.assertIn('policy_ready=false', err)
        self.assertIn('bypass_actor_present_or_unknown', err)
        # `validate` is enforced by the publisher before merging, not by the
        # ruleset, so its absence from the ruleset is not a blocker here.
        self.assertNotIn('strict_validate_check_missing', err)
        self.assertIn('writes=0', err)
        self.assertNotIn(TOKEN, out + err)

    def test_blocked_contexts_make_no_fetch(self):
        for change in (
                {'GITHUB_EVENT_NAME': 'schedule'},
                {'GITHUB_REF': 'refs/heads/main'},
                {'GITHUB_REF': 'refs/tags/v1'},
                {'GITHUB_REPOSITORY_ID': '1'},
                {'GITHUB_REPOSITORY_OWNER_ID': '1'},
                {'GITHUB_REPOSITORY': 'other/repo'},
                {'GH_TOKEN': ''},
                {'GH_TOKEN': 'bad\ntoken'},
        ):
            with self.subTest(change=change):
                calls = []
                result, _, _ = self.run_main(dict(ENV, **change), lambda repo: calls.append(repo))
                self.assertEqual(result, 1)
                self.assertEqual(calls, [])

    def test_fetch_error_is_generic_and_never_leaks_secret(self):
        def broken(repository):
            raise RuntimeError(TOKEN)

        result, out, err = self.run_main(ENV, broken)
        self.assertEqual(result, 1)
        self.assertIn('diagnostic_unconfirmed; writes=0', err)
        self.assertNotIn(TOKEN, out + err)

    def test_workflow_uses_only_the_branch_diagnostic_script(self):
        workflow = (ROOT / '.github/workflows/hh_analytics.yml').read_text(encoding='utf-8')
        job = workflow.split('  publication-diagnostic:\n', 1)[1].split('\n  monitor-diagnostic:', 1)[0]
        self.assertIn("github.ref != 'refs/heads/main'", job)
        self.assertIn('inputs.test_publication_app == true', job)
        self.assertIn('python scripts/publication_policy_diagnostic.py', job)
        self.assertNotIn('from publication_pr import policy', job)
        self.assertNotIn('git push', job)


if __name__ == '__main__':
    unittest.main()
