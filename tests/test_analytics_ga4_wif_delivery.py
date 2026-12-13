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

    def test_distinct_standard_event_is_queried_and_not_a_key_event(self):
        seen=[]
        def fetch(prop, token, method, body):
            seen.append(body['dimensionFilter']['filter']['stringFilter']['value'])
            return {'rows':[{'dimensionValues':[{'value':d.STANDARD_EVENT}], 'metricValues':[{'value':'1'}]}]}
        self.assertTrue(d.status('token',event=d.STANDARD_EVENT,verify=lambda *_:True,
                                 list_pages=lambda *_:[],fetch=fetch))
        self.assertEqual(seen,[d.STANDARD_EVENT])
        with self.assertRaises(d.DeliveryError):
            d.status('token',event='arbitrary_goal',verify=lambda *_:True)
        with self.assertRaises(d.DeliveryError):
            d.status('token',event=d.STANDARD_EVENT,verify=lambda *_:True,
                     list_pages=lambda *_:[{'eventName':d.STANDARD_EVENT}])

    def test_readback_and_standard_modes_have_strict_context(self):
        from unittest.mock import patch
        base={'GITHUB_RUN_ATTEMPT':'1','GITHUB_SHA':'x','GITHUB_WORKFLOW_SHA':'x'}
        with patch.object(d.identity,'check_config'):
            d.check_context({**base,'SCM_GA4_OPERATION':'ga4_delivery_check','SCM_GA4_APPLY':'false'})
            d.check_context({**base,'SCM_GA4_OPERATION':'ga4_standard_delivery_test','SCM_GA4_APPLY':'true'})
            d.check_context({**base,'SCM_GA4_OPERATION':'ga4_headed_delivery_test','SCM_GA4_APPLY':'true'})
            for operation,apply in [('ga4_delivery_check','true'),('ga4_standard_delivery_test','false'),
                                    ('ga4_headed_delivery_test','false'),('other','true')]:
                with self.subTest(operation=operation), self.assertRaises(d.DeliveryError):
                    d.check_context({**base,'SCM_GA4_OPERATION':operation,'SCM_GA4_APPLY':apply})

    def test_readback_only_reads_and_reports_fixed_categories(self):
        from unittest.mock import patch
        import contextlib,io,os
        env={'SCM_GA4_OPERATION':'ga4_delivery_check','SCM_GA4_APPLY':'false','GA4_WIF_ACCESS_TOKEN':'secret'}
        output=io.StringIO()
        with patch.dict(os.environ,env,clear=True), patch.object(d,'check_context'), \
             patch.object(d,'status',side_effect=[True,False,True]) as status, \
             patch.object(d,'historical_status',side_effect=[(False,False,False),(True,False,False),(False,False,False)]) as history, \
             patch.object(sys,'argv',['script','read']), contextlib.redirect_stdout(output):
            self.assertEqual(d.main(),0)
        self.assertEqual([c.kwargs['event'] for c in status.call_args_list],[d.EVENT,d.STANDARD_EVENT,d.HEADED_EVENT])
        self.assertEqual([c.kwargs['event'] for c in history.call_args_list],[d.EVENT,d.STANDARD_EVENT,d.HEADED_EVENT])
        self.assertIn('debug_in_realtime=true; standard_in_realtime=false; headed_in_realtime=true; no_event_sent',output.getvalue())
        self.assertIn('debug_observed=false; standard_observed=true; headed_observed=false',output.getvalue())
        self.assertNotIn('secret',output.getvalue())

    def test_history_queries_only_fixed_event_and_rejects_malformed_rows(self):
        calls=[]
        def fetch(prop, token, method, body):
            calls.append((method,body))
            return {'rows':[{'dimensionValues':[{'value':d.STANDARD_EVENT}],
                             'metricValues':[{'value':'1'}]}], 'metadata':{'subjectToThresholding':False}}
        self.assertEqual(d.historical_status('t',event=d.STANDARD_EVENT,verify=lambda _:True,fetch=fetch),
                         (True,False,False))
        self.assertEqual(calls[0][0],'runReport')
        self.assertEqual(calls[0][1]['dateRanges'],[{'startDate':'yesterday','endDate':'today'}])
        for event,result in [('goal',{}),(d.EVENT,{'rows':[{'dimensionValues':[{'value':'wrong'}],
                                                            'metricValues':[{'value':'1'}]}]})]:
            with self.assertRaises(d.DeliveryError):
                d.historical_status('t',event=event,verify=lambda _:True,fetch=lambda *_:result)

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
