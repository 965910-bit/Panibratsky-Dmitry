import io,json,sys,unittest,urllib.error
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import analytics_bigquery_dataset_probe as p
class Response:
 def __enter__(self):return self
 def __exit__(self,*a):pass
 def read(self,*a):return json.dumps({'datasetReference':{'datasetId':'analytics_123'}}).encode()
class Tests(unittest.TestCase):
 def run_probe(self,project='projects/456',opener=lambda req,timeout:Response()):
  return p.probe(('a','b','c'),('d','e','f'),refresh=lambda *a:'bq-token',identify=lambda *a,**k:{'property':'properties/123','domain_matches':True,'token':'safe'},read_pages=lambda *a,**k:[{'project':project}],open_url=opener)
 def test_get_target(self):
  def get(req,timeout):
   self.assertEqual(req.get_method(),'GET');self.assertEqual(req.full_url,'https://bigquery.googleapis.com/bigquery/v2/projects/456/datasets/analytics_123?datasetView=METADATA&fields=datasetReference%2FdatasetId');return Response()
  self.assertEqual(self.run_probe(opener=get),'metadata_accessible')
 def test_denial_is_inconclusive(self):
  def deny(req,timeout):raise urllib.error.HTTPError(req.full_url,403,'private',{},io.BytesIO(b'private'))
  self.assertEqual(self.run_probe(opener=deny),'access_or_scope_or_service_denied')
 def test_host_injection_blocked(self):
  with self.assertRaises(p.ProbeError):self.run_probe('projects/456@evil.example')
 def test_unrequested_acl_response_is_refused(self):
  class FullResponse(Response):
   def read(self,*a):return json.dumps({'datasetReference':{'datasetId':'analytics_123'},'access':[{'userByEmail':'private@example.invalid'}]}).encode()
  with self.assertRaisesRegex(p.ProbeError,'unexpected_fields'):self.run_probe(opener=lambda req,timeout:FullResponse())
 def test_extra_reference_fields_are_refused(self):
  class FullReference(Response):
   def read(self,*a):return json.dumps({'datasetReference':{'datasetId':'analytics_123','projectId':'private-project'}}).encode()
  with self.assertRaisesRegex(p.ProbeError,'dataset_mismatch'):self.run_probe(opener=lambda req,timeout:FullReference())
if __name__=='__main__':unittest.main()
