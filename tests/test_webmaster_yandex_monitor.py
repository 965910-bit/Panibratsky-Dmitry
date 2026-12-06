import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import webmaster_yandex_monitor as m


class Tests(unittest.TestCase):
    def access(self):
        return {'verified': True, 'sitemap': 'already_present', 'quota_remaining': 50}

    def sitemap(self):
        return {'state': 'found', 'errors': 0, 'urls': 16,
                'sources': ['ROBOTS_TXT'], 'access_date': '2026-10-08'}

    def problems(self):
        return {name: 'ABSENT' for name in m.CODES}

    def env(self):
        return {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REF': 'refs/heads/main',
                'GITHUB_REPOSITORY_ID': '1102759388', 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true'}

    def test_each_stage_is_checked_and_read_only(self):
        readers = [mock.Mock(return_value=self.access()), mock.Mock(return_value=self.sitemap()),
                   mock.Mock(return_value=self.problems())]
        result = m.gather('private', access=readers[0], sitemap=readers[1], problems=readers[2])
        for read in readers:
            read.assert_called_once_with('private')
        self.assertEqual(result['access']['quota_remaining'], 50)
        self.assertEqual(result['sitemap']['urls'], 16)
        self.assertIn('не доказывает отсутствие проблемы', m.summary(result))

    def test_failure_and_malformed_data_remain_unknown_and_do_not_stop_other_stages(self):
        access = mock.Mock(side_effect=ValueError('secret'))
        sitemap = mock.Mock(return_value={'state': 'not_found_in_first_page'})
        problems = mock.Mock(return_value=self.problems())
        result = m.gather('private', access=access, sitemap=sitemap, problems=problems)
        self.assertIsNone(result['access'])
        self.assertIsNotNone(result['diagnostics'])
        self.assertIn('не доказывает её полного отсутствия', m.summary(result))
        self.assertNotIn('secret', m.summary(result))
        for invalid in ({**self.access(), 'quota_remaining': True}, {}, None):
            result = m.gather('private', access=lambda t: invalid,
                              sitemap=lambda t: self.sitemap(), problems=lambda t: self.problems())
            self.assertIsNone(result['access'])
        invalid_problems = {**self.problems(), 'THREATS': 'invented'}
        result = m.gather('private', access=lambda t: self.access(),
                          sitemap=lambda t: self.sitemap(), problems=lambda t: invalid_problems)
        self.assertIsNone(result['diagnostics'])

    def test_partial_report_is_sent_privately_but_run_fails(self):
        result = {'access': None, 'sitemap': self.sitemap(), 'diagnostics': self.problems()}
        log = io.StringIO()
        with mock.patch.dict(os.environ, self.env(), clear=True), \
                mock.patch.object(m.telegram_report, 'preflight_sensitive', return_value=('bot', 'chat')), \
                mock.patch.object(m, 'gather', return_value=result), \
                mock.patch.object(m.telegram_report, 'send_sensitive_text', return_value=1) as send, \
                contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            self.assertEqual(m.main(), 1)
        self.assertIn('данные', send.call_args.args[0])
        self.assertIn('адресов 16', send.call_args.args[0])
        self.assertNotIn('адресов 16', log.getvalue())

    def test_preflight_and_owner_opt_in_before_collection(self):
        for env, error in (({**self.env(), 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': ''}, None),
                           (self.env(), ValueError('secret'))):
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(m.telegram_report, 'preflight_sensitive', side_effect=error), \
                    mock.patch.object(m, 'gather') as gather:
                self.assertEqual(m.main(), 1)
                gather.assert_not_called()


if __name__ == '__main__':
    unittest.main()
