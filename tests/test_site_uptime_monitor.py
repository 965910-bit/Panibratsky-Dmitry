import io
import os
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import site_uptime_monitor as m


class FakeGitHub:
    def __init__(self):
        self.issues = []
        self.writes = []
        self.next_number = 1
        self.bad_write_response = False

    def call(self, url, token, *, method='GET', body=None):
        if method == 'GET' and '/issues?state=open&' in url:
            return [issue.copy() for issue in self.issues if issue['state'] == 'open']
        if method == 'GET' and '/issues' not in url:
            return {'id': m.REPOSITORY_ID, 'has_issues': True}
        if method == 'POST' and url.endswith('/issues'):
            self.writes.append((method, url, body))
            issue = {'number': self.next_number, 'state': 'open', **body,
                     'user': {'login': 'github-actions[bot]', 'type': 'Bot'}}
            self.next_number += 1
            self.issues.append(issue)
            return {} if self.bad_write_response else issue.copy()
        if method == 'PATCH':
            self.writes.append((method, url, body))
            number = int(url.rsplit('/', 1)[-1])
            issue = next(i for i in self.issues if i['number'] == number)
            issue['state'] = body['state']
            return {} if self.bad_write_response else issue.copy()
        raise AssertionError(f'Unexpected request: {method} {url}')


class Tests(unittest.TestCase):
    def setUp(self):
        self.github = FakeGitHub()

    def alert(self, up):
        return m.alert('owner/repo', '123', 'token', up, call=self.github.call)

    def test_retry_and_recovery(self):
        calls = iter([False, False, True])
        waits = []
        self.assertTrue(m.availability(check=lambda: next(calls), wait=waits.append))
        self.assertEqual(waits, [8, 8])
        self.assertFalse(m.availability(check=lambda: False, wait=lambda _: None))

    def test_failure_and_recovery_use_dedicated_issue_only_on_transitions(self):
        self.assertEqual(self.alert(True), 'clear')
        self.assertEqual(self.alert(False), 'created')
        self.assertEqual(self.alert(False), 'already_open')
        self.assertEqual(self.alert(True), 'closed')
        self.assertEqual(self.alert(True), 'clear')
        self.assertEqual([x[0] for x in self.github.writes], ['POST', 'PATCH'])
        self.assertTrue(all('/issues/244' not in url for _, url, _ in self.github.writes))
        self.assertIn(m.MARKER, self.github.issues[0]['body'])
        self.assertEqual(self.github.issues[0]['state'], 'closed')

    def test_foreign_issue_is_not_closed_or_used_as_state(self):
        self.github.issues = [{'number': 77, 'state': 'open', 'title': m.TITLE,
                               'body': m.BODY.format(run='https://github.com/owner/repo/actions/runs/123'),
                               'user': {'login': 'someone', 'type': 'User'}}]
        self.assertEqual(self.alert(True), 'clear')
        self.assertEqual(self.github.writes, [])
        self.assertEqual(self.github.issues[0]['state'], 'open')

    def test_duplicate_bot_alerts_fail_closed(self):
        self.alert(False)
        self.github.issues.append({**self.github.issues[0], 'number': 2})
        self.github.writes.clear()
        with self.assertRaises(m.MonitorError):
            self.alert(True)
        self.assertEqual(self.github.writes, [])

    def test_unconfirmed_write_and_invalid_context_fail(self):
        self.github.bad_write_response = True
        with self.assertRaises(m.MonitorError):
            self.alert(False)
        with self.assertRaises(m.MonitorError):
            m.alert('owner/repo', '123', 'token', True, call=lambda *a, **k: {'id': 1})
        with self.assertRaises(m.MonitorError):
            self.alert(None)
        with self.assertRaises(m.MonitorError):
            m.alert('owner/repo', '123', '', True, call=self.github.call)

    def test_notification_failure_does_not_claim_probe_is_unknown(self):
        env = {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
               'GITHUB_REPOSITORY_ID': str(m.REPOSITORY_ID), 'GITHUB_TOKEN': 'token',
               'GITHUB_REPOSITORY': 'owner/repo', 'GITHUB_RUN_ID': '123'}
        error = io.StringIO()
        with patch.dict(os.environ, env, clear=True), patch.object(m, 'availability', return_value=True), \
                patch.object(m, 'alert', side_effect=m.MonitorError), redirect_stderr(error):
            self.assertEqual(m.main(), 1)
        self.assertIn('alert_failed; reachable=true', error.getvalue())
        self.assertNotIn('availability_unknown', error.getvalue())


if __name__ == '__main__':
    unittest.main()
