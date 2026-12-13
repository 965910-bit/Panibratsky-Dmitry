"""Report activation must not activate workflows that can write to providers."""
import ast
import contextlib
import importlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import telegram_report
import webmaster_after_deploy
import webmaster_yandex_recrawl_all
import yandex_permissions_audit
from recipient_fixture import synthetic_policy

TOKEN = '12345:EXAMPLE_token'
CHAT = '123456789'
WORKFLOWS = ROOT / '.github/workflows'

READ_ONLY_REPORTS = {
    'access-audit.yml': 'access_audit.py',
    'analytics-ga4-encrypted-backup.yml': 'analytics_ga4_encrypted_backup.py',
    'analytics-ga4-reports-diagnostic.yml': 'analytics_ga4_reports_diagnostic.py',
    'analytics-ga4-reports-monitor.yml': 'analytics_ga4_reports_monitor.py',
    'analytics-private-snapshot.yml': 'analytics_private_snapshot.py',
    'engine-snapshot.yml': 'engine_snapshot.py',
    'webmaster-google-diagnostic.yml': 'webmaster_google_diagnostic.py',
    'webmaster-google-full-inspection.yml': 'webmaster_google_full_inspection.py',
    'webmaster-google-inspection.yml': 'webmaster_google_inspection.py',
    'webmaster-google-monitor.yml': 'webmaster_google_monitor.py',
    'webmaster-google-page-opportunities.yml': 'webmaster_google_page_opportunities.py',
    'webmaster-google-performance.yml': 'webmaster_google_performance.py',
    'webmaster-yandex-diagnostic.yml': 'webmaster_yandex_diagnostic.py',
    'webmaster-yandex-monitor.yml': 'webmaster_yandex_monitor.py',
    'yandex-index-coverage.yml': 'yandex_index_coverage.py',
}
COLLECTORS = {
    'access_audit': 'search_console',
    'analytics_ga4_encrypted_backup': 'backup',
    'analytics_ga4_reports_diagnostic': 'inspect',
    'analytics_ga4_reports_monitor': 'monitor',
    'analytics_private_snapshot': 'collect',
    'engine_snapshot': 'yandex_snapshot',
    'webmaster_google_diagnostic': 'inspect',
    'webmaster_google_full_inspection': 'run',
    'webmaster_google_inspection': 'inspect_pages',
    'webmaster_google_monitor': 'monitor',
    'webmaster_google_page_opportunities': 'collect',
    'webmaster_google_performance': 'run',
    'webmaster_yandex_diagnostic': 'inspect',
    'webmaster_yandex_monitor': 'gather',
    'yandex_index_coverage': 'collect',
}


class ReportWorkflowActivationTests(unittest.TestCase):
    def test_private_report_workflows_retain_context_and_precollection_preflight(self):
        for filename, script in READ_ONLY_REPORTS.items():
            with self.subTest(workflow=filename):
                workflow = (WORKFLOWS / filename).read_text(encoding='utf-8')
                self.assertIn("github.ref == 'refs/heads/main'", workflow)
                self.assertIn("github.repository_id == '1102759388'", workflow)
                self.assertIn("vars.SCM_PRIVATE_REPORTS_OWNER_CONFIRMED == '' || "
                              "vars.SCM_PRIVATE_REPORTS_OWNER_CONFIRMED == 'true'", workflow)
                self.assertIn("${{ vars.SCM_PRIVATE_REPORTS_OWNER_CONFIRMED || 'true' }}", workflow)
                self.assertIn('secrets.TELEGRAM_REPORT_BOT_TOKEN', workflow)
                self.assertIn('secrets.TELEGRAM_REPORT_CHAT_ID', workflow)
                self.assertNotIn('PRIVATE_REPORT_APPROVED_CHAT_ID', workflow)
                self.assertNotIn('actions/upload-artifact', workflow)
                self.assertIn('scripts/' + script, workflow)
                tree = ast.parse((ROOT / 'scripts' / script).read_text(encoding='utf-8'))
                main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'main')
                calls = [node for node in ast.walk(main) if isinstance(node, ast.Call)]
                self.assertTrue(any(isinstance(node.func, ast.Attribute)
                                    and node.func.attr == 'preflight_sensitive' for node in calls))

    def test_changed_bot_or_chat_blocks_every_sensitive_collector_and_send(self):
        base = {'GITHUB_REPOSITORY_ID': '1102759388', 'GITHUB_REF': 'refs/heads/main',
                'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_RUN_ATTEMPT': '1',
                'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true',
                'TELEGRAM_REPORT_BOT_TOKEN': TOKEN, 'TELEGRAM_REPORT_CHAT_ID': CHAT,
                'SCM_WM_YANDEX_ACCESS_TOKEN': 'synthetic-provider-token',
                'SCM_WM_GOOGLE_CLIENT_ID': 'synthetic-client', 'SCM_WM_GOOGLE_CLIENT_SECRET': 'synthetic-secret',
                'SCM_WM_GOOGLE_REFRESH_TOKEN': 'synthetic-refresh'}
        self.assertEqual({Path(script).stem for script in READ_ONLY_REPORTS.values()}, set(COLLECTORS))
        for module_name, collector in COLLECTORS.items():
            module = importlib.import_module(module_name)
            for changes in ({'TELEGRAM_REPORT_BOT_TOKEN': '12345:OTHER_token'},
                            {'TELEGRAM_REPORT_CHAT_ID': '123456788'}):
                with self.subTest(module=module_name, changes=changes), \
                        mock.patch.dict(os.environ, {**base, **changes}, clear=True), \
                        mock.patch.object(telegram_report.report_recipient, 'POLICY', synthetic_policy(TOKEN, CHAT)), \
                        mock.patch.object(module, collector) as collect, \
                        mock.patch.object(telegram_report, 'send_sensitive_text') as send, \
                        mock.patch.object(telegram_report, 'send_encrypted_bundle') as bundle, \
                        mock.patch('urllib.request.build_opener') as network, \
                        contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(module.main(), 1)
                    collect.assert_not_called()
                    send.assert_not_called()
                    bundle.assert_not_called()
                    network.assert_not_called()

    def test_provider_actions_keep_private_gates_and_enable_authorized_automation(self):
        # Durable state, not Telegram delivery, determines whether an accepted
        # provider request is safe to repeat. Private notification remains best effort.
        for filename in ('recrawl-json-queue-auto.yml', 'yandex-recrawl.yml'):
            with self.subTest(workflow=filename):
                workflow = (WORKFLOWS / filename).read_text(encoding='utf-8')
                self.assertIn("SCM_YANDEX_RECRAWL_AUTHORIZED: 'true'", workflow)
                self.assertIn("vars.SCM_PRIVATE_REPORTS_OWNER_CONFIRMED || 'true'", workflow)
        self.assertIn('PRIVATE_REPORT_APPROVED_CHAT_ID: ${{ secrets.PRIVATE_REPORT_APPROVED_CHAT_ID }}',
                      (WORKFLOWS / 'yandex-recrawl.yml').read_text(encoding='utf-8'))
        audit = (WORKFLOWS / 'yandex-permissions-audit.yml').read_text(encoding='utf-8')
        self.assertIn('PRIVATE_REPORT_APPROVED_CHAT_ID: ${{ secrets.PRIVATE_REPORT_APPROVED_CHAT_ID }}', audit)
        self.assertIn('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED: ${{ vars.SCM_PRIVATE_REPORTS_OWNER_CONFIRMED }}', audit)
        self.assertNotIn("vars.SCM_PRIVATE_REPORTS_OWNER_CONFIRMED || 'true'", audit)
        self.assertIn('inputs[operation]=gsc_sitemap',
                      (WORKFLOWS / 'webmaster-after-pages.yml').read_text(encoding='utf-8'))
        self.assertIn("default: 'false'", (WORKFLOWS / 'yandex-recrawl.yml').read_text(encoding='utf-8'))
        self.assertIn('default: false', audit)

    def test_report_consent_and_even_existing_writer_flag_do_not_alone_permit_writes(self):
        base = {'GITHUB_REPOSITORY_ID': '1102759388', 'GITHUB_REF': 'refs/heads/main',
                'GITHUB_RUN_ATTEMPT': '1', 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true',
                'TELEGRAM_REPORT_BOT_TOKEN': TOKEN, 'TELEGRAM_REPORT_CHAT_ID': CHAT,
                'SCM_WM_YANDEX_ACCESS_TOKEN': 'synthetic-provider-token'}
        cases = [
            (webmaster_after_deploy, 'run', {**base, 'GITHUB_EVENT_NAME': 'workflow_run',
                                             'SCM_WEBMASTER_AUTOMATION': '1'}, None),
            (webmaster_yandex_recrawl_all, 'run', {**base, 'GITHUB_EVENT_NAME': 'workflow_dispatch'}, ['--apply']),
            (yandex_permissions_audit, 'audit', {**base, 'GITHUB_EVENT_NAME': 'workflow_dispatch',
                                                'YANDEX_PERMISSION_RECRAWL_APPLY': 'true'}, None),
        ]
        for module, operation, env, argv in cases:
            with self.subTest(module=module.__name__), mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(telegram_report.report_recipient, 'POLICY', synthetic_policy(TOKEN, CHAT)), \
                    mock.patch.object(module, operation) as action, \
                    mock.patch('urllib.request.build_opener', side_effect=AssertionError('real network forbidden')), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(module.main() if argv is None else module.main(argv), 1)
                action.assert_not_called()


if __name__ == '__main__':
    unittest.main()
