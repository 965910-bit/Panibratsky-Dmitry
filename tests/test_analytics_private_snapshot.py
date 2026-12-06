import contextlib,io,os,sys,unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import analytics_private_snapshot as s
class Tests(unittest.TestCase):
 def sample(self,ga=None,gsc=None):
  def analytics(prop,token,method,body):
   dims=body.get('dimensions')
   if dims and len(dims)==2:
    return {'rows':[{'dimensionValues':[{'value':'Organic Search'},{'value':'google'}],'metricValues':[{'value':'1'}]},
                    {'dimensionValues':[{'value':'Direct'},{'value':'(direct)'}],'metricValues':[{'value':'1'}]}]}
   if dims:return {'rows':[{'dimensionValues':[{'value':s.GOALS[0]}],'metricValues':[{'value':'4'}]}]}
   return {'rows':[{'metricValues':[{'value':'1'},{'value':'2'},{'value':'3'}]}]}
  return s.collect(('a','b','c'),('d','e','f'),('g','h','i'),identify=lambda *a,**k:{'property':'properties/123','domain_matches':True},refresh=lambda *a:'token',ga=ga or analytics,gsc_identify=lambda *a,**k:{'status':'connected','property_type':'domain'},gsc=gsc or (lambda *a:{'rows':[{'clicks':1,'impressions':10,'ctr':.1,'position':3}]}))
 def test_aggregate_only_and_null(self):
  r=self.sample(gsc=lambda *a:{})
  self.assertEqual(r['ga4']['totals']['sessions'],2);self.assertIsNone(r['search_console'][0]['metrics']);self.assertEqual(r['ga4']['events'][s.GOALS[0]],4)
 def test_google_search_source_is_split_out(self):
  r=self.sample()
  self.assertEqual(r['ga4']['sources'][0],{'channel':'Organic Search','source':'google','sessions':1})
  self.assertEqual(sum(x['sessions'] for x in r['ga4']['sources']),2)
 def test_source_split_never_exceeds_totals(self):
  def ga(prop,token,method,body):
   if body.get('dimensions') and len(body['dimensions'])==2:
    return {'rows':[{'dimensionValues':[{'value':'Direct'},{'value':'(direct)'}],'metricValues':[{'value':'99'}]}]}
   if body.get('dimensions'):return {'rows':[{'dimensionValues':[{'value':s.GOALS[0]}],'metricValues':[{'value':'4'}]}]}
   return {'rows':[{'metricValues':[{'value':'1'},{'value':'2'},{'value':'3'}]}]}
  with self.assertRaises(s.SnapshotError):self.sample(ga=ga)
 def test_reject_unapproved_event(self):
  def ga(prop,token,method,body):
   return {'rows':[{'dimensionValues':[{'value':'private'}],'metricValues':[{'value':'1'}]}]} if 'dimensions' in body else {'rows':[]}
  with self.assertRaises(s.SnapshotError):self.sample(ga=ga)
 def test_prepare_only_returns_encrypted_parts(self):
  plaintext=[]
  def seal(data):plaintext.append(data);return {'encrypted':'opaque'}
  result=s.prepare_encrypted({'private':123},seal=seal,workbook=lambda doc:b'PKprivate')
  self.assertEqual(set(result),{'snapshot','workbook'});self.assertEqual(plaintext[1],b'PKprivate')
  self.assertIn(b'123',plaintext[0]);self.assertNotIn('123',str(result));self.assertNotIn('private',str(result))
 def test_control_character_in_source_channel_is_rejected(self):
  def ga(prop,token,method,body):
   if body.get('dimensions') and len(body['dimensions'])==2:
    return {'rows':[{'dimensionValues':[{'value':'bad\x00channel'},{'value':'google'}],'metricValues':[{'value':'1'}]}]}
   return {'rows':[{'metricValues':[{'value':'1'},{'value':'2'},{'value':'3'}]}]}
  with self.assertRaises(s.SnapshotError):self.sample(ga=ga)
 def test_preflight_before_collection_and_private_delivery(self):
  env={'GITHUB_EVENT_NAME':'schedule','GITHUB_REF':'refs/heads/main','GITHUB_REPOSITORY_ID':'1102759388','SCM_PRIVATE_REPORTS_OWNER_CONFIRMED':'true'}
  log=io.StringIO()
  with mock.patch.dict(os.environ,env,clear=True), mock.patch.object(s.telegram_report,'preflight_sensitive',return_value=('bot','chat')), \
       mock.patch.object(s,'collect',return_value={'private':'data'}) as collect, mock.patch.object(s,'prepare_encrypted',return_value={'sealed':'data'}), \
       mock.patch.object(s.telegram_report,'send_encrypted_bundle',return_value=1) as send, contextlib.redirect_stdout(log),contextlib.redirect_stderr(log):
   self.assertEqual(s.main(),0);collect.assert_called_once();send.assert_called_once_with('promotion_snapshot',{'sealed':'data'},'bot','chat')
  self.assertNotIn('private',log.getvalue().lower().replace('private snapshot',''));self.assertNotIn('chat',log.getvalue())
  with mock.patch.dict(os.environ,env,clear=True), mock.patch.object(s.telegram_report,'preflight_sensitive',side_effect=ValueError('secret')), \
       mock.patch.object(s,'collect') as collect, contextlib.redirect_stderr(log):
   self.assertEqual(s.main(),1);collect.assert_not_called()
  self.assertNotIn('secret',log.getvalue())
 def test_unapproved_context_never_collects(self):
  env={'GITHUB_EVENT_NAME':'schedule','GITHUB_REF':'refs/heads/main','GITHUB_REPOSITORY_ID':'1102759388'}
  with mock.patch.dict(os.environ,env,clear=True),mock.patch.object(s,'collect') as collect:
   self.assertEqual(s.main(),1);collect.assert_not_called()
if __name__=='__main__':unittest.main()
