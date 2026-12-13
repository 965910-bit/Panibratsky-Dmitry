import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import analytics_ga4_wif_delivery as d


class DeliveryTests(unittest.TestCase):
    def fetch(self, result, events=()):
        return d.status('token', verify=lambda *_: True, list_pages=lambda *_: list(events),
                        fetch=lambda *_: result)

    def test_baseline_and_one_observed_event(self):
        self.assertFalse(self.fetch({}))
        self.assertTrue(self.fetch({'rows': [{'dimensionValues': [{'value': d.EVENT}],
                                                'metricValues': [{'value': '1'}]}]}))

    def test_rejects_key_event_and_malformed_report(self):
        for result, events in [({}, [{'eventName': d.EVENT}]),
                               ({'rows': [{'dimensionValues': [{'value': 'other'}],
                                           'metricValues': [{'value': '1'}]}]}, []),
                               ({'rows': [{'dimensionValues': [{'value': d.EVENT}],
                                           'metricValues': [{'value': '-1'}]}]}, [])]:
            with self.assertRaises(d.DeliveryError): self.fetch(result, events)

    def test_context_requires_apply_and_first_attempt(self):
        from unittest.mock import patch
        env = {'SCM_GA4_OPERATION': 'ga4_delivery_test', 'SCM_GA4_APPLY': 'true',
               'GITHUB_RUN_ATTEMPT': '1', 'GITHUB_SHA': 'x', 'GITHUB_WORKFLOW_SHA': 'x'}
        with patch.object(d.identity, 'check_config'):
            d.check_context(env)
            for key, value in [('SCM_GA4_APPLY', 'false'), ('GITHUB_RUN_ATTEMPT', '2'),
                               ('SCM_GA4_EVENT_NAME', 'goal'), ('GITHUB_WORKFLOW_SHA', 'y')]:
                with self.subTest(key=key), self.assertRaises(d.DeliveryError):
                    d.check_context({**env, key: value})

if __name__ == '__main__': unittest.main()
