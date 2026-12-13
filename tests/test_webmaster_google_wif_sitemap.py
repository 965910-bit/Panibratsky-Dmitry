import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import webmaster_google_wif_sitemap as s


class SitemapTests(unittest.TestCase):
    def run_action(self, items, apply=True, now=None, fail_write=False):
        calls = []
        def request(url, token, scheme, method='GET'):
            calls.append(method)
            if method == 'PUT':
                if fail_write: raise OSError('unknown')
                return {}
            return {'sitemap': items}
        result = s.reconcile('fake', apply, verify=lambda _: 'siteOwner', request=request,
                             validate=lambda _: None, preflight=lambda: None, now=now)
        return result, calls

    def test_missing_and_stale_submit_once_but_plan_does_not_write(self):
        now = datetime(2026, 12, 13, tzinfo=timezone.utc)
        self.assertEqual(self.run_action([]), ('submitted', ['GET', 'PUT']))
        self.assertEqual(self.run_action([], False), ('would_submit', ['GET']))
        stale = {'path': s.MAP, 'isPending': False, 'lastSubmitted': (now-timedelta(days=2)).isoformat()}
        self.assertEqual(self.run_action([stale], now=now), ('submitted', ['GET', 'PUT']))

    def test_pending_recent_and_unknown_do_not_write(self):
        now = datetime(2026, 12, 13, tzinfo=timezone.utc)
        self.assertEqual(self.run_action([{'path': s.MAP, 'isPending': True}], now=now), ('already_pending', ['GET']))
        recent = {'path': s.MAP, 'isPending': False, 'lastSubmitted': (now-timedelta(hours=1)).isoformat()}
        self.assertEqual(self.run_action([recent], now=now), ('recently_submitted', ['GET']))
        with self.assertRaises(s.SitemapError): self.run_action([{'path': s.MAP}])
        with self.assertRaises(s.SitemapError): self.run_action([recent, recent], now=now)

    def test_does_not_retry_write_error(self):
        calls=[]
        def request(url, token, scheme, method='GET'):
            calls.append(method)
            if method == 'PUT': raise OSError('unknown')
            return {'sitemap': []}
        with self.assertRaises(OSError):
            s.reconcile('fake', True, verify=lambda _: 'siteOwner', request=request,
                        validate=lambda _: None, preflight=lambda: None)
        self.assertEqual(calls, ['GET', 'PUT'])

    def test_context_is_first_attempt_and_rejects_other_inputs(self):
        from unittest.mock import patch
        env={'SCM_GA4_OPERATION':'gsc_sitemap','SCM_GA4_APPLY':'true','GITHUB_RUN_ATTEMPT':'1',
             'GITHUB_SHA':'a','GITHUB_WORKFLOW_SHA':'a'}
        with patch.object(s.identity, 'check_config'):
            s.check_context(env)
            for key,val in [('GITHUB_RUN_ATTEMPT','2'),('SCM_GA4_EVENT_NAME','x'),('SCM_GA4_APPLY','bad')]:
                with self.assertRaises(s.SitemapError): s.check_context({**env,key:val})

if __name__ == '__main__': unittest.main()

class AutoDispatchTests(unittest.TestCase):
    def test_deploy_dispatch_checks_policy_and_current_main(self):
        workflow=(Path(__file__).resolve().parents[1]/'.github/workflows/webmaster-after-pages.yml').read_text()
        job=workflow.split('\n  google_sitemap:\n',1)[1]
        self.assertIn("steps.policy.outputs.notify == 'true'", job)
        self.assertIn('github.event.workflow_run.run_attempt == 1', job)
        self.assertIn('actions: write', job)
        self.assertIn('test "$current" = "$DEPLOYED_SHA"', job)
        self.assertIn("inputs[operation]=gsc_sitemap",job)
        self.assertIn('provider_result_in_separate_run',job)
