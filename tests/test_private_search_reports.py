"""Private report entry points must not collect or log without an approved chat."""
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import webmaster_google_performance as performance
import webmaster_google_page_opportunities as opportunities
import webmaster_google_full_inspection as full_inspection
import webmaster_google_inspection as sample_inspection
import webmaster_google_diagnostic as google_diagnostic
import webmaster_yandex_diagnostic as yandex_diagnostic
import yandex_index_coverage as yandex


class PrivateSearchReportTests(unittest.TestCase):
    def env(self, event='schedule'):
        return {'GITHUB_EVENT_NAME': event, 'GITHUB_REF': 'refs/heads/main', 'GITHUB_RUN_ATTEMPT': '1',
                'GITHUB_REPOSITORY_ID': '1102759388', 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true',
                'SCM_WM_GOOGLE_CLIENT_ID': 'id', 'SCM_WM_GOOGLE_CLIENT_SECRET': 'secret',
                'SCM_WM_GOOGLE_REFRESH_TOKEN': 'refresh', 'SCM_WM_YANDEX_ACCESS_TOKEN': 'ytoken'}

    def test_performance_insufficient_data_goes_to_private_chat_not_logs(self):
        log = io.StringIO()
        with mock.patch.dict(os.environ, self.env(), clear=True), \
                mock.patch.object(performance.telegram_report, 'preflight_sensitive', return_value=('bot', 'chat')), \
                mock.patch.object(performance, 'run', return_value={'status': 'insufficient_data'}), \
                mock.patch.object(performance.telegram_report, 'send_sensitive_text', return_value=1) as send, \
                contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            self.assertEqual(performance.main(), 0)
        self.assertIn('не доказывает нулевые', send.call_args.args[0])
        self.assertNotIn('insufficient_data', log.getvalue())
        self.assertNotIn('нулевые', log.getvalue())

    def test_page_triage_goes_to_private_chat_not_logs(self):
        log = io.StringIO()
        sample = {'https://example.invalid/private-page': 'review_snippet'}
        with mock.patch.dict(os.environ, self.env('workflow_dispatch'), clear=True), \
                mock.patch.object(opportunities.telegram_report, 'preflight_sensitive', return_value=('bot', 'chat')), \
                mock.patch.object(opportunities, 'collect', return_value=sample), \
                mock.patch.object(opportunities.telegram_report, 'send_sensitive_text', return_value=1) as send, \
                contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            self.assertEqual(opportunities.main(), 0)
        self.assertIn('private-page', send.call_args.args[0])
        self.assertIn('Отсутствующие строки неизвестны', send.call_args.args[0])
        self.assertNotIn('private-page', log.getvalue())
        self.assertNotIn('review_snippet', log.getvalue())

    def test_manual_diagnostics_are_private(self):
        cases = [(google_diagnostic, {'status': 'connected', 'permission': 'siteOwner'}),
                 (yandex_diagnostic, {'sitemap': 'already_present', 'quota_remaining': 4321})]
        for module, result in cases:
            log = io.StringIO()
            with self.subTest(module=module.__name__), mock.patch.dict(os.environ, self.env('workflow_dispatch'), clear=True), \
                    mock.patch.object(module.telegram_report, 'preflight_sensitive', return_value=('bot', 'chat')), \
                    mock.patch.object(module, 'inspect', return_value=result), \
                    mock.patch.object(module.telegram_report, 'send_sensitive_text', return_value=1) as send, \
                    contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
                self.assertEqual(module.main(), 0)
            marker = 'siteOwner' if module is google_diagnostic else '4321'
            self.assertIn(marker, send.call_args.args[0])
            self.assertNotIn(marker, log.getvalue())

    def test_google_inspections_do_not_log_page_results_or_post_issues(self):
        for module, name, result in ((sample_inspection, 'inspect_pages',
                                      [{'url': sample_inspection.URLS[0], 'verdict': 'UNKNOWN', 'coverage': 'UNKNOWN'}]),
                                     (full_inspection, 'run',
                                      [{'url': full_inspection.URLS[0], 'coverage': 'fixture-private'}])):
            log = io.StringIO()
            # The legacy full report is never scheduled and needs explicit manual confirmation.
            env = (dict(self.env('workflow_dispatch'), SCM_FULL_GSC_REPORT_CONFIRMATION='SEND_FULL_REPORT')
                   if module is full_inspection else self.env())
            with self.subTest(module=module.__name__), mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(module.telegram_report, 'preflight_sensitive', return_value=('bot', 'chat')), \
                    mock.patch.object(module, name, return_value=result), \
                    mock.patch.object(module.telegram_report, 'send_sensitive_text', return_value=1) as send, \
                    contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
                self.assertEqual(module.main(), 1)  # Incomplete data remains a failure.
                self.assertIn(result[0]['url'], send.call_args.args[0])
                self.assertNotIn(result[0]['url'], log.getvalue())
                self.assertNotIn('fixture-private', log.getvalue())

    def test_yandex_sample_report_goes_to_private_chat_not_logs(self):
        log = io.StringIO()
        data = {'in_search': [], 'events': [], 'indexed': []}
        with mock.patch.dict(os.environ, self.env(), clear=True), \
                mock.patch.object(yandex.telegram_report, 'preflight_sensitive', return_value=('bot', 'chat')), \
                mock.patch.object(yandex, 'collect', return_value=data), \
                mock.patch.object(yandex.telegram_report, 'send_sensitive_text', return_value=1) as send, \
                contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            self.assertEqual(yandex.main(), 0)
        self.assertIn('нет в выборке', send.call_args.args[0])
        self.assertIn('не доказывает исключение', send.call_args.args[0])
        self.assertNotIn('NEVER_SEEN', log.getvalue())
        self.assertNotIn('нет в выборке', log.getvalue())

    def test_all_entry_points_block_collection_without_opt_in_or_preflight(self):
        cases = [(performance, 'run', 'schedule'), (opportunities, 'collect', 'workflow_dispatch'),
                 (full_inspection, 'run', 'schedule'), (sample_inspection, 'inspect_pages', 'schedule'),
                 (google_diagnostic, 'inspect', 'workflow_dispatch'), (yandex_diagnostic, 'inspect', 'workflow_dispatch'),
                 (yandex, 'collect', 'schedule')]
        for module, name, event in cases:
            env = self.env(event)
            with self.subTest(module=module.__name__, guard='opt-in'), \
                    mock.patch.dict(os.environ, {**env, 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': ''}, clear=True), \
                    mock.patch.object(module, name) as collect:
                self.assertEqual(module.main(), 1)
                collect.assert_not_called()
            with self.subTest(module=module.__name__, guard='private chat'), \
                    mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(module.telegram_report, 'preflight_sensitive', side_effect=ValueError('private')), \
                    mock.patch.object(module, name) as collect:
                self.assertEqual(module.main(), 1)
                collect.assert_not_called()


if __name__ == '__main__':
    unittest.main()
