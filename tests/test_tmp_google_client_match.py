"""Synthetic-only checks for the temporary client comparison."""
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import tmp_google_client_match as diagnostic

PRIVATE = 'synthetic-secret-never-output'


def env():
    values = {'GITHUB_REPOSITORY_ID': diagnostic.REPOSITORY_ID, 'GITHUB_REF': diagnostic.BRANCH,
              'GITHUB_EVENT_NAME': 'push', 'GITHUB_RUN_ATTEMPT': '1'}
    for _, prefix in diagnostic.TARGETS + diagnostic.SOURCES:
        values[prefix + 'CLIENT_ID'] = 'synthetic-same-client'
        values[prefix + 'CLIENT_SECRET'] = PRIVATE
    return values


class ClientMatchTest(unittest.TestCase):
    def test_classifies_only_equality_and_no_values_are_exposed(self):
        values = env()
        target = diagnostic.TARGETS[0][1]
        source = diagnostic.SOURCES[0][1]
        self.assertEqual(diagnostic.classify(values, target, source), 'same_client_secret')
        values[source + 'CLIENT_SECRET'] = 'other-synthetic-secret'
        self.assertEqual(diagnostic.classify(values, target, source), 'different_client_secret')
        values[source + 'CLIENT_ID'] = 'other-synthetic-client'
        self.assertEqual(diagnostic.classify(values, target, source), 'different_client')
        del values[source + 'CLIENT_SECRET']
        self.assertEqual(diagnostic.classify(values, target, source), 'unavailable')
        self.assertNotIn(PRIVATE, diagnostic.classify(values, target, source))

    def test_all_fixed_group_outputs_do_not_include_private_values(self):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(diagnostic.main(env()), 0)
        self.assertEqual(out.getvalue().count('::notice title=Existing client match::'), 3)
        self.assertIn('target=search_console; ga4_users=same_client_secret', out.getvalue())
        self.assertNotIn(PRIVATE, out.getvalue() + err.getvalue())
        self.assertNotIn('synthetic-same-client', out.getvalue() + err.getvalue())

    def test_other_branch_attempt_or_repo_never_inspects_credentials(self):
        for key, value in [('GITHUB_REPOSITORY_ID', '0'), ('GITHUB_REF', 'refs/heads/main'),
                           ('GITHUB_EVENT_NAME', 'workflow_dispatch'), ('GITHUB_RUN_ATTEMPT', '2')]:
            with self.subTest(key=key), mock.patch.object(diagnostic, 'classify') as classify, \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(diagnostic.main({**env(), key: value}), 1)
                classify.assert_not_called()

    def test_arbitrary_errors_or_results_cannot_reach_log(self):
        with mock.patch.object(diagnostic, 'classify', side_effect=RuntimeError(PRIVATE)), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(diagnostic.main(env()), 0)
        self.assertIn('=unconfirmed', out.getvalue())
        self.assertNotIn(PRIVATE, out.getvalue())
        with mock.patch.object(diagnostic, 'classify', return_value=PRIVATE), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(diagnostic.main(env()), 0)
        self.assertNotIn(PRIVATE, out.getvalue())


if __name__ == '__main__':
    unittest.main()
