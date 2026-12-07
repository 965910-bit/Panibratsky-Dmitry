"""Synthetic-only tests for a temporary existing-credentials diagnostic."""
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import tmp_existing_google_oauth as diagnostic

PRIVATE = 'synthetic-secret-do-not-emit'


def allowed_env():
    return {'GITHUB_REPOSITORY_ID': diagnostic.REPOSITORY_ID,
            'GITHUB_REF': diagnostic.BRANCH,
            'GITHUB_EVENT_NAME': 'push', 'GITHUB_RUN_ATTEMPT': '1'}


class ExistingGoogleOAuthTest(unittest.TestCase):
    def test_only_four_existing_groups_are_checked(self):
        env = {}
        expected = []
        for _, prefix in diagnostic.GROUPS:
            creds = tuple(prefix + suffix + '-synthetic' for suffix in
                          ('CLIENT_ID', 'CLIENT_SECRET', 'REFRESH_TOKEN'))
            expected.append(creds)
            env.update(zip((prefix + suffix for suffix in
                            ('CLIENT_ID', 'CLIENT_SECRET', 'REFRESH_TOKEN')), creds))
        refresh = mock.Mock(return_value=('ok', PRIVATE))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            statuses = diagnostic.classify(env, refresh=refresh)
        self.assertEqual([call.args[0] for call in refresh.call_args_list], expected)
        self.assertEqual(statuses, {label: 'ok' for label, _ in diagnostic.GROUPS})
        self.assertNotIn(PRIVATE, out.getvalue())

    def test_untrusted_errors_and_statuses_cannot_reach_output(self):
        refresh = mock.Mock(side_effect=[('invalid_grant', None),
                                         (PRIVATE, PRIVATE), RuntimeError(PRIVATE),
                                         ('invalid_configuration', None)])
        with contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            statuses = diagnostic.classify({}, refresh=refresh)
        self.assertEqual(statuses, {'ga4_admin': 'invalid_grant', 'ga4_reports': 'unconfirmed',
                                    'ga4_users': 'unconfirmed', 'bigquery': 'invalid_configuration'})
        self.assertNotIn(PRIVATE, str(statuses) + out.getvalue() + err.getvalue())

    def test_blocked_without_exact_repository_ref_event_and_first_attempt(self):
        for key, value in [('GITHUB_REPOSITORY_ID', '0'), ('GITHUB_REF', 'refs/heads/main'),
                           ('GITHUB_EVENT_NAME', 'workflow_dispatch'), ('GITHUB_RUN_ATTEMPT', '2')]:
            with self.subTest(key=key), \
                    mock.patch.object(diagnostic, 'classify') as classify, \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(diagnostic.main({**allowed_env(), key: value}), 1)
                classify.assert_not_called()

    def test_main_emits_only_fixed_categories_not_credentials_or_access_tokens(self):
        statuses = {'ga4_admin': 'ok', 'ga4_reports': 'invalid_grant',
                    'ga4_users': 'unconfirmed', 'bigquery': 'ok'}
        with mock.patch.object(diagnostic, 'classify', return_value=statuses), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(diagnostic.main({**allowed_env(), 'SOME_SECRET': PRIVATE}), 0)
        self.assertIn('ga4_admin=ok; ga4_reports=invalid_grant', out.getvalue())
        self.assertIn('no_resource_requests; no_secret_changes; no_messages', out.getvalue())
        self.assertNotIn(PRIVATE, out.getvalue())


if __name__ == '__main__':
    unittest.main()
