import contextlib
import os
import sys
import unittest
import io
import urllib.error
from pathlib import Path
from unittest import mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import analytics_ga4_reports_diagnostic as r
class Tests(unittest.TestCase):
    def find(self,*a,**kw):return {'property':'properties/123','domain_matches':True}
    def fetch(self,prop,token,method,body):
        self.assertEqual(prop,'properties/123');self.assertEqual(token,'report-token');self.assertEqual(method,'runReport')
        self.assertEqual(body['dateRanges'][0]['endDate'],'yesterday')
        return {'rows':[{'dimensionValues':[{'value':'presentation_download'}],'metricValues':[{'value':'12'}]}]}
    def test_find_only_observed_and_no_counts(self):
        res=r.inspect(('a','b','c'),('d','e','f'),identify=self.find,refresh=lambda *a:'report-token',fetch=self.fetch)
        self.assertEqual(res['observed'],['presentation_download']);self.assertNotIn('12',str(res))
    def test_page_view_is_separate_from_goal_events(self):
        res=r.inspect(('a','b','c'),('d','e','f'),identify=self.find,refresh=lambda *a:'t',fetch=lambda *a:{'rows':[{'dimensionValues':[{'value':'page_view'}],'metricValues':[{'value':'1'}]}]})
        self.assertTrue(res['page_view_observed']);self.assertEqual(res['observed'],[])
    def test_absence_is_not_zero(self):
        res=r.inspect(('a','b','c'),('d','e','f'),identify=self.find,refresh=lambda *a:'t',fetch=lambda *a:{})
        self.assertEqual(res['observed'],[])
    def test_unknown_names_or_invalid_metric_fail(self):
        for name,value in [('private','2'),('presentation_download','-1')]:
            with self.assertRaises(r.ReportError):r.inspect(('a','b','c'),('d','e','f'),identify=self.find,refresh=lambda *a:'t',fetch=lambda *a:{'rows':[{'dimensionValues':[{'value':name}],'metricValues':[{'value':value}]}]})
    def test_duplicate_zero_count_rows_are_rejected(self):
        row={'dimensionValues':[{'value':'page_view'}],'metricValues':[{'value':'0'}]}
        with self.assertRaises(r.ReportError):
            r.inspect(('a','b','c'),('d','e','f'),identify=self.find,refresh=lambda *a:'t',fetch=lambda *a:{'rows':[row,row]})
    def test_property_and_endpoint_allowlist(self):
        for prop,method in [('https://evil','runReport'),('properties/1','other')]:
            with self.assertRaises(r.ReportError):r.request(prop,'token',method,{})
    def test_http_reason_allowlisted_and_raw_body_not_exposed(self):
        payload=b'{"error":{"details":[{"reason":"SERVICE_DISABLED","metadata":{"secret":"private"}}]}}'
        error=urllib.error.HTTPError('https://private',403,'private',{},io.BytesIO(payload))
        with mock.patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect=error
            with self.assertRaises(r.ReportError) as raised:r.request('properties/123','token','runReport',{})
        self.assertEqual(raised.exception.stage,'http_403_service_disabled')
        self.assertNotIn('private',str(raised.exception))
    def test_domain_mismatch_stops_before_report(self):
        def wrong(*a,**kw):return {'property':'properties/123','domain_matches':False}
        fetch=mock.Mock()
        with self.assertRaises(r.ReportError):r.inspect(('a','b','c'),('d','e','f'),identify=wrong,refresh=lambda *a:'t',fetch=fetch)
        fetch.assert_not_called()
    def test_diagnostic_only_delivers_private_summary_and_does_not_log_events(self):
        env={'GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_REF':'refs/heads/main','GITHUB_REPOSITORY_ID':'1102759388','SCM_PRIVATE_REPORTS_OWNER_CONFIRMED':'true'}
        result={'observed':[r.GOALS[0]],'page_view_observed':False,'thresholded':False,'sampled':False}
        log=io.StringIO()
        with mock.patch.dict(os.environ,env,clear=True),mock.patch.object(r.telegram_report,'preflight_sensitive',return_value=('bot','chat')), \
             mock.patch.object(r,'inspect',return_value=result),mock.patch.object(r.telegram_report,'send_sensitive_text',return_value=1) as send, \
             contextlib.redirect_stdout(log),contextlib.redirect_stderr(log):
            self.assertEqual(r.main(),0)
        self.assertIn(r.GOALS[0],send.call_args.args[0]);self.assertNotIn(r.GOALS[0],log.getvalue())
        with mock.patch.dict(os.environ,env,clear=True),mock.patch.object(r.telegram_report,'preflight_sensitive',side_effect=ValueError('private')), \
             mock.patch.object(r,'inspect') as inspect,contextlib.redirect_stderr(log):
            self.assertEqual(r.main(),1);inspect.assert_not_called()
        self.assertNotIn('ValueError',log.getvalue())
if __name__=='__main__':unittest.main()
