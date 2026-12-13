"""A protected WIF report must keep search queries private and read-only."""
import contextlib
import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import demand_exports
import google_wif_demand as demand
from demand_paths import data_path

TOKEN = 'valid_WifToken_123'
SHA = 'a' * 40
META = {'requested': {'from': '2026-11-26', 'to': '2026-12-02'},
        'actual': None, 'row_limit_reached': False}


def valid_env():
    return {
        'GITHUB_ACTIONS': 'true', 'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REF': 'refs/heads/main', 'GITHUB_REF_PROTECTED': 'true',
        'GITHUB_REPOSITORY': 'fixture/repository',
        'GITHUB_REPOSITORY_ID': '1102759388', 'GITHUB_REPOSITORY_OWNER_ID': '243865161',
        'GITHUB_WORKFLOW_REF': 'fixture/repository/.github/workflows/analytics-ga4-wif.yml@refs/heads/main',
        'GITHUB_RUN_ATTEMPT': '1', 'GITHUB_SHA': SHA, 'SCM_WIF_WORKFLOW_SHA': SHA,
        'SCM_WIF_DEMAND_OPERATION': 'gsc_demand_report', 'SCM_WIF_DEMAND_APPLY': 'true',
        'SCM_WIF_DEMAND_EVENT_NAME': '', 'SCM_DEMAND_REPORTS_OWNER_CONFIRMED': '',
    }


class ContextTests(unittest.TestCase):
    def test_manual_report_requires_exact_protected_context_and_apply(self):
        demand.check_context(valid_env())
        for key, value in (
            ('GITHUB_ACTIONS', 'false'), ('GITHUB_EVENT_NAME', 'schedule'),
            ('GITHUB_REF', 'refs/heads/other'), ('GITHUB_REF_PROTECTED', 'false'),
            ('GITHUB_REPOSITORY_ID', '1'), ('GITHUB_REPOSITORY_OWNER_ID', '1'),
            ('GITHUB_WORKFLOW_REF', 'owner/repo/.github/workflows/other.yml@refs/heads/main'),
            ('GITHUB_RUN_ATTEMPT', '2'), ('GITHUB_SHA', 'not-a-sha'),
            ('SCM_WIF_WORKFLOW_SHA', 'b' * 40), ('SCM_WIF_DEMAND_OPERATION', 'check'),
            ('SCM_WIF_DEMAND_APPLY', 'false'), ('SCM_WIF_DEMAND_EVENT_NAME', 'unexpected'),
            ('SCM_DEMAND_REPORTS_OWNER_CONFIRMED', 'false'),
        ):
            with self.subTest(key=key), self.assertRaises(demand.DemandError):
                demand.check_context({**valid_env(), key: value})
        demand.check_context({**valid_env(), 'SCM_DEMAND_REPORTS_OWNER_CONFIRMED': 'true'})

    def test_weekly_schedule_requires_exact_cron_and_wif_switch(self):
        scheduled = {**valid_env(), 'GITHUB_EVENT_NAME': 'schedule',
                     'SCM_WIF_DEMAND_OPERATION': '', 'SCM_WIF_DEMAND_APPLY': '',
                     'SCM_WIF_DEMAND_SCHEDULE_CRON': '0 0 * * 0',
                     'SCM_WIF_SCHEDULES_ENABLED': 'true'}
        demand.check_context(scheduled)
        for key, value in (
            ('SCM_WIF_DEMAND_SCHEDULE_CRON', '0 1 * * 0'),
            ('SCM_WIF_DEMAND_SCHEDULE_CRON', ''),
            ('SCM_WIF_SCHEDULES_ENABLED', ''),
            ('SCM_WIF_SCHEDULES_ENABLED', 'false'),
            ('SCM_WIF_SCHEDULES_ENABLED', 'TRUE'),
            ('GITHUB_RUN_ATTEMPT', '2'), ('GITHUB_REF_PROTECTED', 'false'),
            ('SCM_DEMAND_REPORTS_OWNER_CONFIRMED', 'false'),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(demand.DemandError):
                demand.check_context({**scheduled, key: value})

    def test_config_preflight_has_no_google_read_or_delivery(self):
        env = {**valid_env(), 'GSC_DEMAND_WIF_ACCESS_TOKEN': TOKEN}
        out = io.StringIO()
        with mock.patch.object(demand, 'collect') as collect, contextlib.redirect_stdout(out):
            self.assertEqual(demand.main(['--check-config'], env), 0)
        collect.assert_not_called()
        self.assertNotIn('GSC_DEMAND_WIF_ACCESS_TOKEN', env)
        self.assertIn('google_requests=0; telegram_writes=0', out.getvalue())
        self.assertNotIn(TOKEN, out.getvalue())

    def test_cli_masks_sensitive_exceptions_and_consumes_token(self):
        env = {**valid_env(), 'GSC_DEMAND_WIF_ACCESS_TOKEN': TOKEN}
        err = io.StringIO()
        with mock.patch.object(demand, 'collect', side_effect=RuntimeError('private-query ' + TOKEN)) as collect, \
                contextlib.redirect_stderr(err):
            self.assertEqual(demand.main(['--collect-google'], env), 1)
        collect.assert_called_once_with(TOKEN)
        self.assertNotIn('private-query', err.getvalue())
        self.assertNotIn(TOKEN, err.getvalue())
        self.assertNotIn('GSC_DEMAND_WIF_ACCESS_TOKEN', env)
        self.assertIn('google_writes=0; indexing_requests=0', err.getvalue())

    def test_bad_context_never_calls_collection(self):
        env = {**valid_env(), 'SCM_WIF_DEMAND_APPLY': 'false', 'GSC_DEMAND_WIF_ACCESS_TOKEN': TOKEN}
        with mock.patch.object(demand, 'collect') as collect, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(demand.main(['--collect-google'], env), 1)
        collect.assert_not_called()
        self.assertNotIn('GSC_DEMAND_WIF_ACCESS_TOKEN', env)


class CollectionTests(unittest.TestCase):
    def test_recipient_precedes_identity_query_and_private_file_writes(self):
        calls = []
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp, 'queries.csv')
            def preflight():
                calls.append('recipient')
            def verify(token):
                self.assertEqual(token, TOKEN)
                calls.append('identity')
                return 'siteOwner'
            def fetch(token, prop):
                self.assertEqual(token, TOKEN)
                self.assertEqual(prop, 'sc-domain:scm-news.ru')
                calls.append('query')
                return [('private-query-xyz', 3)], META
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                demand.collect(TOKEN, preflight=preflight, verify=verify, fetch=fetch, output=path)
            self.assertEqual(calls, ['recipient', 'identity', 'query'])
            self.assertIn('private-query-xyz', path.read_text(encoding='utf-8'))
            payload = demand_exports.read(data_path(path), expected_source='google')
            self.assertEqual(payload['rows'], [['private-query-xyz', 3]])
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(data_path(path).stat().st_mode & 0o777, 0o600)
            self.assertNotIn('private-query-xyz', out.getvalue() + err.getvalue())
            self.assertNotIn(TOKEN, out.getvalue() + err.getvalue())

    def test_no_read_or_write_if_approval_or_identity_is_missing(self):
        for preflight, token, verified in (
            (mock.Mock(side_effect=RuntimeError('private')), TOKEN, 'siteOwner'),
            (mock.Mock(), 'bad', 'siteOwner'),
            (mock.Mock(), TOKEN, 'siteFullUser'),
        ):
            verify = mock.Mock(return_value=verified)
            fetch, csv_write, export_write = mock.Mock(), mock.Mock(), mock.Mock()
            with self.subTest(token=token, verified=verified), self.assertRaises(Exception):
                demand.collect(token, preflight=preflight, verify=verify, fetch=fetch,
                               csv_write=csv_write, export_write=export_write)
            fetch.assert_not_called()
            csv_write.assert_not_called()
            export_write.assert_not_called()


class WorkflowTests(unittest.TestCase):
    @staticmethod
    def job(text, name):
        import re
        section = text.split('\n  ' + name + ':\n', 1)[1]
        return re.split(r'\n  [a-z][a-z0-9_]*:\n', section, maxsplit=1)[0]

    def test_manual_and_scheduled_job_is_explicit_bounded_and_private(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-wif.yml').read_text(encoding='utf-8')
        self.assertIn('          - gsc_demand_report', workflow)
        job = self.job(workflow, 'gsc_demand_report')
        for text in ("github.event_name == 'workflow_dispatch'", 'github.run_attempt == 1',
                     "github.ref == 'refs/heads/main'", "github.repository_id == '1102759388'",
                     "github.repository_owner_id == '243865161'", "inputs.operation == 'gsc_demand_report'",
                     'inputs.apply == true', "inputs.event_name == ''", 'group: weekly-demand',
                     "github.event_name == 'schedule'", "github.event.schedule == '0 0 * * 0'",
                     "vars.SCM_WIF_SCHEDULES_ENABLED == 'true'", 'SCM_WIF_DEMAND_SCHEDULE_CRON',
                     'access_token_scopes: https://www.googleapis.com/auth/webmasters.readonly',
                     'create_credentials_file: false', 'export_environment_variables: false',
                     'persist-credentials: false', '--require-demand-approval',
                     'SCM_DEMAND_REPORTS_OWNER_CONFIRMED', "QUERIES_WINDOW_DAYS: '7'",
                     'name: Remove temporary private report files\n        if: always()'):
            self.assertIn(text, job)
        # The runner context is unavailable in job-level env: GitHub rejects
        # the entire workflow before any job can start. demand_paths instead
        # resolves the built-in RUNNER_TEMP environment variable at runtime.
        self.assertNotIn('runner.', job.split('    steps:\n', 1)[0])
        self.assertLess(job.index('--check-config'), job.index('--check-demand-approval'))
        self.assertLess(job.index('--check-demand-approval'), job.index('scripts/yandex_queries.py'))
        self.assertLess(job.index('--check-demand-approval'), job.index('id: auth'))
        self.assertLess(job.index('id: clean'), job.index('scripts/yandex_queries.py'))
        for text in ('issues: write', 'actions: write', 'analytics.edit', 'upload-artifact',
                     'GITHUB_STEP_SUMMARY', 'SCM_WM_GOOGLE_REFRESH_TOKEN'):
            self.assertNotIn(text, job)
        self.assertIn("steps.google.outcome == 'success' && 'success' || 'failure'", job)
        self.assertIn("steps.yandex.outcome == 'success' && 'success' || 'failure'", job)
        google_doc = job.split('      - name: Send the Google JSON export privately\n', 1)[1]
        google_doc = google_doc.split('      - name: Mark unavailable sources\n', 1)[0]
        self.assertIn("steps.message.outcome == 'success'", google_doc)
        self.assertIn("(steps.yandex.outcome != 'success' || steps.yandex_document.outcome == 'success')", google_doc)

    def test_only_wif_is_scheduled_while_legacy_is_manual_and_uses_shared_lock(self):
        weekly = (ROOT / '.github/workflows/weekly-demand.yml').read_text(encoding='utf-8')
        wif = (ROOT / '.github/workflows/analytics-ga4-wif.yml').read_text(encoding='utf-8')
        job = self.job(wif, 'gsc_demand_report')
        triggers = weekly.split('\non:\n', 1)[1].split('\npermissions:', 1)[0]
        self.assertEqual(re.findall(r'^  ([a-z_]+):', triggers, flags=re.MULTILINE), ['workflow_dispatch'])
        self.assertIn("github.event_name == 'workflow_dispatch'", weekly)
        self.assertNotIn('SCM_WIF_SCHEDULES_ENABLED', weekly)
        self.assertEqual(wif.count("    - cron: '0 0 * * 0'"), 1)
        self.assertIn("github.event_name == 'schedule'", job)
        self.assertIn("github.event.schedule == '0 0 * * 0'", job)
        self.assertIn("vars.SCM_WIF_SCHEDULES_ENABLED == 'true'", job)
        self.assertIn("github.event_name == 'workflow_dispatch'", job)
        for text in (weekly, job):
            self.assertIn('group: weekly-demand', text)
            self.assertIn('cancel-in-progress: false', text)

    def test_other_wif_jobs_cannot_be_selected_by_weekly_schedule(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-wif.yml').read_text(encoding='utf-8')
        jobs = workflow.split('\njobs:\n', 1)[1]
        names = re.findall(r'^  ([a-z][a-z0-9_]*):\n', jobs, flags=re.MULTILINE)
        self.assertIn('gsc_demand_report', names)
        self.assertGreater(len(names), 1)
        for name in names:
            if name == 'gsc_demand_report':
                continue
            with self.subTest(job=name):
                job = self.job(workflow, name)
                condition = job.split('    if: >-\n', 1)[1]
                condition = re.split(r'\n    [a-z_-]+:', condition, maxsplit=1)[0]
                if "github.event_name == 'schedule'" in condition:
                    match = re.search(r"github\.event_name == 'schedule' &&\s*"
                                      r"github\.event\.schedule == '([^']+)'", condition)
                    self.assertIsNotNone(match)
                    self.assertNotEqual(match.group(1), demand.SCHEDULE_CRON)
                    self.assertEqual(condition.count('github.event.schedule'), 1)
                else:
                    self.assertIn("github.event_name == 'workflow_dispatch' &&", condition)


if __name__ == '__main__':
    unittest.main()
