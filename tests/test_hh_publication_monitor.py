import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from hh_publication_monitor import classify, inspect, APP

NOW = datetime(2026, 11, 22, 6, 0, tzinfo=timezone.utc)
def run(**kw):
    result = {'id': 123, 'run_attempt': 1, 'event': 'schedule', 'head_branch':'main',
              'created_at': (NOW - timedelta(hours=5)).isoformat(), 'status':'completed', 'conclusion':'success'}
    result.update(kw)
    return result
def pr(**kw):
    result = {'head': {'ref': 'scm-publication/hh/123-1'}, 'base': {'ref':'main'},
              'user': {'login':APP}, 'state':'closed', 'merged_at':'2026-11-22T03:00:00Z'}
    result.update(kw)
    return result

class MonitorTests(unittest.TestCase):
    def test_requires_scheduled_run_and_its_own_merged_app_pr(self):
        self.assertEqual(classify([], [], NOW), 'waiting')
        self.assertEqual(classify([run(created_at=(NOW-timedelta(days=11)).isoformat())], [], NOW, NOW-timedelta(days=2)), 'waiting')
        self.assertEqual(classify([], [], NOW, NOW-timedelta(days=10)), 'failure')
        self.assertEqual(classify([run()], [pr()], NOW), 'success')
        self.assertEqual(classify([run()], [], NOW), 'failure')
        self.assertEqual(classify([run()], [pr(user={'login':'other'})], NOW), 'failure')
        self.assertEqual(classify([run()], [pr(merged_at=None, state='closed')], NOW), 'failure')
        self.assertEqual(classify([run(conclusion='failure')], [], NOW), 'failure')
        self.assertEqual(classify([run(created_at=(NOW-timedelta(days=10)).isoformat())], [pr()], NOW), 'failure')
    def test_waits_for_recent_pending_and_refuses_invalid(self):
        recent = run(created_at=(NOW-timedelta(hours=1)).isoformat())
        self.assertEqual(classify([recent], [], NOW), 'waiting')
        self.assertEqual(classify([recent], [pr(merged_at=None, state='open')], NOW), 'waiting')
        self.assertEqual(classify([run(status='in_progress')], [], NOW), 'failure')
        with self.assertRaises(ValueError): classify([run(id='bad')], [], NOW)
        with self.assertRaises(ValueError): classify([run()], [pr(), pr()], NOW)
    def test_branch_diagnostic_never_writes_alert(self):
        from unittest.mock import patch
        import hh_publication_monitor as m
        env = {'GITHUB_EVENT_NAME':'workflow_dispatch', 'GITHUB_REF':'refs/heads/arena/test',
               'GITHUB_REPOSITORY_ID':'1102759388', 'GITHUB_REPOSITORY':'owner/repo', 'GITHUB_TOKEN':'test'}
        with patch.dict('os.environ', env, clear=True), patch.object(m, 'inspect', return_value='failure'), patch.object(m, 'sync') as alert:
            self.assertEqual(m.main(), 1)
            alert.assert_not_called()

    def test_inspection_limits_lookup_to_exact_run(self):
        urls = []
        def call(url, token):
            urls.append(url)
            return {'workflow_runs':[run()]} if '/actions/' in url else [pr()]
        self.assertEqual(inspect('owner/repo', 'token', call=call, now=NOW), 'success')
        self.assertIn('scm-publication%2Fhh%2F123-1', urls[1])
        self.assertNotIn('token', ' '.join(urls))

if __name__ == '__main__': unittest.main()
