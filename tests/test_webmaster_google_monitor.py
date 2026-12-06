import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import webmaster_google_monitor as m


class Tests(unittest.TestCase):
    def test_known_health_states_are_preserved(self):
        for health in ('healthy', 'missing', 'error', 'pending', 'unknown'):
            with self.subTest(health=health):
                result = m.monitor(('id', 'secret', 'refresh'),
                                   read=lambda *a: {'status': 'connected', 'sitemap_health': health})
                self.assertEqual(result, ('success', health))

    def test_failed_or_invalid_read_is_unknown(self):
        for value in ({'status': 'property_missing'}, {'status': 'connected', 'sitemap_health': 'bogus'}):
            self.assertEqual(m.monitor(('a', 'b', 'c'), read=lambda *a: value), ('failure', 'unknown'))
        def fail(*a):
            raise ValueError('private')
        self.assertEqual(m.monitor(('a', 'b', 'c'), read=fail), ('failure', 'unknown'))

    def test_private_notice_and_preflight_before_collection(self):
        env = {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
               'GITHUB_REPOSITORY_ID': '1102759388', 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true'}
        log = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(m.telegram_report, 'preflight_sensitive', return_value=('bot', 'chat')), \
                mock.patch.object(m, 'monitor', return_value=('success', 'missing')), \
                mock.patch.object(m.telegram_report, 'send_sensitive_text', return_value=1) as send, \
                contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            self.assertEqual(m.main(), 0)
        self.assertIn('не найдена', send.call_args.args[0])
        self.assertNotIn('не найдена', log.getvalue())
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(m.telegram_report, 'preflight_sensitive', side_effect=ValueError('secret')), \
                mock.patch.object(m, 'monitor') as collect, contextlib.redirect_stderr(log):
            self.assertEqual(m.main(), 1)
            collect.assert_not_called()
        self.assertNotIn('secret', log.getvalue())

    def test_owner_opt_in_required(self):
        env = {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
               'GITHUB_REPOSITORY_ID': '1102759388'}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(m, 'monitor') as collect:
            self.assertEqual(m.main(), 1)
            collect.assert_not_called()


if __name__ == '__main__':
    unittest.main()
