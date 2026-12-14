import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import hh_publication_monitor as m
from hh_publication_monitor import APP, classify, deployment_confirmed, inspect

NOW = datetime(2026, 11, 22, 6, 0, tzinfo=timezone.utc)
MERGE_SHA = 'a' * 40
BUILD_SHA = 'b' * 40
REPO_ID = 1102759388


def run(**kw):
    result = {'id': 123, 'run_attempt': 1, 'event': 'schedule', 'head_branch': 'main',
              'created_at': (NOW - timedelta(hours=5)).isoformat(), 'status': 'completed',
              'conclusion': 'success'}
    result.update(kw)
    return result


def repo(repo_id=REPO_ID):
    return {'id': repo_id}


def pr(**kw):
    result = {
        'head': {'ref': 'scm-publication/hh/123-1', 'repo': repo()},
        'base': {'ref': 'main', 'repo': repo()},
        'user': {'login': APP, 'type': 'Bot'},
        'state': 'closed',
        'merged_at': '2026-11-22T03:00:00Z',
        'merge_commit_sha': MERGE_SHA,
    }
    result.update(kw)
    return result


def build_payload(sha):
    return json.dumps({'status': 'built', 'commit': sha}).encode()


class ClassificationTests(unittest.TestCase):
    def test_merged_pr_is_only_the_pipeline_stage_not_publication_success(self):
        self.assertEqual(classify([run()], [pr()], NOW), 'success')
        self.assertEqual(classify([run()], [], NOW), 'failure')
        self.assertEqual(classify([run(conclusion='failure')], [], NOW), 'failure')
        self.assertEqual(classify([run(created_at=(NOW - timedelta(days=10)).isoformat())], [pr()], NOW), 'failure')

    def test_pr_must_be_the_app_bot_pr_in_the_same_repository(self):
        cases = (
            pr(user={'login': 'other', 'type': 'Bot'}),
            pr(user={'login': APP, 'type': 'User'}),
            pr(head={'ref': 'scm-publication/hh/123-1', 'repo': repo(1)}),
            pr(base={'ref': 'main', 'repo': repo(1)}),
            pr(head={'ref': 'scm-publication/hh/999-1', 'repo': repo()}),
            pr(base={'ref': 'develop', 'repo': repo()}),
        )
        for pull in cases:
            with self.subTest(pull=pull):
                self.assertEqual(classify([run()], [pull], NOW), 'failure')
        self.assertEqual(
            classify([run()], [pr(merged_at=None, state='closed')], NOW), 'failure')

    def test_waits_only_within_bounds_and_rejects_ambiguous_or_invalid_evidence(self):
        recent = run(created_at=(NOW - timedelta(hours=1)).isoformat())
        self.assertEqual(classify([recent], [], NOW), 'waiting')
        self.assertEqual(classify([recent], [pr(merged_at=None, state='open')], NOW), 'waiting')
        self.assertEqual(classify([run(status='in_progress')], [], NOW), 'failure')
        self.assertEqual(classify([], [], NOW), 'waiting')
        self.assertEqual(classify([], [], NOW, NOW - timedelta(days=10)), 'failure')
        with self.assertRaises(ValueError):
            classify([run(id='bad')], [], NOW)
        with self.assertRaises(ValueError):
            classify([run(id=True)], [], NOW)
        with self.assertRaises(ValueError):
            classify([run()], [pr(), pr()], NOW)
        with self.assertRaises(ValueError):
            classify([run()], [pr() for _ in range(100)], NOW)
        with self.assertRaises(ValueError):
            classify([run()], [pr(merge_commit_sha='main')], NOW)
        with self.assertRaises(ValueError):
            classify([run()], [pr(merged_at='2026-11-22T00:30:00Z')], NOW)


class DeploymentTests(unittest.TestCase):
    def fake_read(self, *, build=MERGE_SHA, public=None, build_sequence=None):
        public = {name: (name + ':built').encode() for name in m.live.FILES} if public is None else public
        builds = iter(build_sequence) if build_sequence is not None else None
        calls = []

        def read(url, token=''):
            calls.append((url, token))
            if url == m.live.BUILD_URL:
                self.assertEqual(token, 'token')
                return build_payload(next(builds) if builds is not None else build)
            self.assertEqual(token, '')
            return public[url.removeprefix(m.live.SITE)]

        return read, calls, public

    def test_exact_merged_built_and_public_bytes_confirm(self):
        read, calls, public = self.fake_read()
        blobs = []

        def blob(sha, name):
            blobs.append((sha, name))
            return public[name]

        self.assertTrue(deployment_confirmed(
            MERGE_SHA, 'token', read=read, blob=blob, ancestor=lambda a, b: a == b))
        self.assertEqual(blobs, [(MERGE_SHA, name) for name in m.live.FILES])
        self.assertEqual([url for url, _ in calls if url.startswith(m.live.SITE)],
                         [m.live.SITE + name for name in m.live.FILES])
        self.assertEqual(sum(url == m.live.BUILD_URL for url, _ in calls), 2)

    def test_later_build_with_different_hh_bytes_does_not_confirm(self):
        read, calls, _ = self.fake_read(build=BUILD_SHA)

        def blob(sha, name):
            return (name + (':merged' if sha == MERGE_SHA else ':built')).encode()

        self.assertFalse(deployment_confirmed(
            MERGE_SHA, 'token', read=read, blob=blob, ancestor=lambda a, b: True))
        self.assertFalse(any(url.startswith(m.live.SITE) for url, _ in calls))

    def test_unrelated_build_and_public_mismatch_do_not_confirm(self):
        read, _, public = self.fake_read(build=BUILD_SHA)
        self.assertFalse(deployment_confirmed(
            MERGE_SHA, 'token', read=read, blob=lambda sha, name: public[name],
            ancestor=lambda a, b: False))

        changed = dict(public)
        changed[m.live.FILES[-1]] = b'older-public-bytes'
        read, _, _ = self.fake_read(public=changed)
        self.assertFalse(deployment_confirmed(
            MERGE_SHA, 'token', read=read, blob=lambda sha, name: public[name],
            ancestor=lambda a, b: a == b))

    def test_unknown_or_changing_deployment_evidence_raises(self):
        read, _, public = self.fake_read(build_sequence=(MERGE_SHA, BUILD_SHA))
        with self.assertRaises(ValueError):
            deployment_confirmed(MERGE_SHA, 'token', read=read,
                                 blob=lambda sha, name: public[name], ancestor=lambda a, b: True)

        read, _, public = self.fake_read()
        with self.assertRaises(ValueError):
            deployment_confirmed(MERGE_SHA, 'token', read=read,
                                 blob=lambda sha, name: public[name], ancestor=lambda a, b: 1)
        with self.assertRaises(ValueError):
            deployment_confirmed(MERGE_SHA, 'token', read=read,
                                 blob=lambda sha, name: 'not-bytes', ancestor=lambda a, b: True)
        with self.assertRaises(ValueError):
            deployment_confirmed(MERGE_SHA, 'bad\ntoken', read=read,
                                 blob=lambda sha, name: public[name], ancestor=lambda a, b: True)


class FakeGitHub:
    def __init__(self, run_pages, pull_pages):
        self.run_pages = list(run_pages)
        self.pull_pages = list(pull_pages)
        self.urls = []

    def __call__(self, url, token):
        self.urls.append(url)
        self.assert_token = token
        if '/actions/workflows/' in url:
            page = self.run_pages.pop(0) if len(self.run_pages) > 1 else self.run_pages[0]
            return {'workflow_runs': page}
        page = self.pull_pages.pop(0) if len(self.pull_pages) > 1 else self.pull_pages[0]
        return page


class InspectTests(unittest.TestCase):
    def test_merged_pr_waits_for_deployment_inside_grace_period(self):
        api = FakeGitHub([[run()]], [[pr(merged_at=(NOW - timedelta(hours=1)).isoformat())]])
        deployments = []
        result = inspect('owner/repo', 'token', call=api, now=NOW,
                         deployment=lambda sha, token: deployments.append(sha) or False)
        self.assertEqual(result, 'waiting')
        self.assertEqual(deployments, [MERGE_SHA])
        self.assertEqual(len(api.urls), 2)

    def test_merged_pr_fails_after_deployment_grace_period(self):
        api = FakeGitHub([[run()]], [[pr(merged_at='2026-11-22T02:30:00Z')]])
        result = inspect('owner/repo', 'token', call=api, now=NOW, deployment=lambda sha, token: False)
        self.assertEqual(result, 'failure')
        self.assertEqual(len(api.urls), 4)  # Initial check plus race re-check.

    def test_success_requires_deployment_to_still_match_after_race_recheck(self):
        api = FakeGitHub([[run()]], [[pr()]])
        deployments = iter((True, True))
        result = inspect('owner/repo', 'token', call=api, now=NOW,
                         deployment=lambda sha, token: next(deployments))
        self.assertEqual(result, 'success')
        self.assertEqual(len(api.urls), 4)
        self.assertIn('scm-publication%2Fhh%2F123-1', api.urls[1])
        self.assertNotIn('token', ' '.join(api.urls))

        api = FakeGitHub([[run()]], [[pr()]])
        deployments = iter((True, False))
        with self.assertRaises(ValueError):
            inspect('owner/repo', 'token', call=api, now=NOW,
                    deployment=lambda sha, token: next(deployments))

    def test_changed_run_or_pr_during_inspection_is_unknown_not_success(self):
        changed_run = run(id=124)
        api = FakeGitHub([[run()], [changed_run]], [[pr()]])
        with self.assertRaises(ValueError):
            inspect('owner/repo', 'token', call=api, now=NOW, deployment=lambda sha, token: True)

        changed_pr = pr(merge_commit_sha=BUILD_SHA)
        api = FakeGitHub([[run()]], [[pr()], [changed_pr]])
        with self.assertRaises(ValueError):
            inspect('owner/repo', 'token', call=api, now=NOW, deployment=lambda sha, token: True)

    def test_deployment_error_never_becomes_success(self):
        api = FakeGitHub([[run()]], [[pr()]])

        def broken(sha, token):
            raise RuntimeError('offline test')

        with self.assertRaises(RuntimeError):
            inspect('owner/repo', 'token', call=api, now=NOW, deployment=broken)


class MainAndWorkflowTests(unittest.TestCase):
    def test_branch_diagnostic_never_writes_alert(self):
        env = {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/arena/test',
               'GITHUB_REPOSITORY_ID': '1102759388', 'GITHUB_REPOSITORY': 'owner/repo',
               'GITHUB_RUN_ID': '999', 'GITHUB_TOKEN': 'test'}
        with patch.dict('os.environ', env, clear=True), patch.object(m, 'inspect', return_value='failure'), \
                patch.object(m, 'sync') as alert:
            self.assertEqual(m.main(), 1)
            alert.assert_not_called()

    def test_main_success_uses_v2_for_new_alerts_and_recognizes_v1(self):
        env = {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
               'GITHUB_REPOSITORY_ID': '1102759388', 'GITHUB_REPOSITORY': 'owner/repo',
               'GITHUB_RUN_ID': '999', 'GITHUB_TOKEN': 'test'}
        with patch.dict('os.environ', env, clear=True), patch.object(m, 'inspect', return_value='success'), \
                patch.object(m, 'sync', return_value='closed') as alert:
            self.assertEqual(m.main(), 0)
        _, kwargs = alert.call_args
        self.assertIs(kwargs['body_template'], m.BODY)
        self.assertEqual(kwargs['legacy_body_templates'], (m.LEGACY_BODY,))

    def test_workflows_have_read_only_history_and_pages_access_for_monitor(self):
        workflow = (ROOT / '.github/workflows/hh-publication-monitor.yml').read_text(encoding='utf-8')
        self.assertIn('pages: read', workflow)
        self.assertIn('issues: write', workflow)
        self.assertIn('fetch-depth: 0', workflow)
        self.assertNotIn('HH_APP_ACCESS_TOKEN', workflow)
        analytics = (ROOT / '.github/workflows/hh_analytics.yml').read_text(encoding='utf-8')
        monitor = analytics.split('  monitor-diagnostic:\n', 1)[1].split('\n  live-data-diagnostic:', 1)[0]
        self.assertIn('pages: read', monitor)
        self.assertIn('fetch-depth: 0', monitor)
        self.assertNotIn('issues: write', monitor)


if __name__ == '__main__':
    unittest.main()
