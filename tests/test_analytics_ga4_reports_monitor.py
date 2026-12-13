import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import analytics_ga4_reports_monitor as m


class Tests(unittest.TestCase):
    def result(self):
        return {'observed': [], 'page_view_observed': False, 'thresholded': False, 'sampled': False}

    def env(self):
        return {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
                'GITHUB_REPOSITORY_ID': '1102759388', 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true'}

    def test_success_empty_is_still_success_not_a_proven_zero(self):
        status, result = m.monitor([], [], read=lambda *args: self.result())
        self.assertEqual(status, 'success')
        self.assertEqual(result['observed'], [])
        self.assertIn('не доказывает ноль', m.private_summary(result))

    def test_report_only_events_are_accepted_without_changing_admin_goals(self):
        result = dict(self.result(), observed=['interest_problems', 'interest_architecture'])
        self.assertEqual(m.monitor([], [], read=lambda *args: result), ('success', result))
        self.assertIn('interest_problems', m.private_summary(result))
        self.assertIn('interest_architecture', m.private_summary(result))

    def test_read_failure_does_not_expose_exception(self):
        def fail(*args):
            raise ValueError('sensitive')
        status, result = m.monitor([], [], read=fail)
        self.assertEqual((status, result), ('failure', None))
        self.assertNotIn('sensitive', m.FAILURE)

    def test_malformed_report_is_not_success(self):
        for data in ({'observed': []}, dict(self.result(), sampled='no'),
                     dict(self.result(), observed=['private'])):
            self.assertEqual(m.monitor([], [], read=lambda *args: data), ('failure', None))

    def test_failure_notice_is_private_and_run_remains_failed(self):
        log = io.StringIO()
        with mock.patch.dict(os.environ, self.env(), clear=True), \
                mock.patch.object(m.telegram_report, 'preflight_sensitive', return_value=('bot', 'chat')), \
                mock.patch.object(m, 'monitor', return_value=('failure', None)), \
                mock.patch.object(m.telegram_report, 'send_sensitive_text', return_value=1) as send, \
                contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            self.assertEqual(m.main(), 1)
            send.assert_called_once_with(m.FAILURE, 'bot', 'chat')
        self.assertNotIn(m.FAILURE, log.getvalue())

    def test_unapproved_never_collects(self):
        for env, preflight in (({**self.env(), 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': ''}, None),
                               (self.env(), ValueError('private'))):
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(m, 'monitor') as monitor, \
                    mock.patch.object(m.telegram_report, 'preflight_sensitive', side_effect=preflight):
                self.assertEqual(m.main(), 1)
                monitor.assert_not_called()


if __name__ == '__main__':
    unittest.main()
