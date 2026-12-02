import json,sys,unittest,urllib.error
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import google_tagmanager_inventory as p
class GTMTests(unittest.TestCase):
 def test_not_configured(self):self.assertEqual(p.inventory(['','','']),('not_configured',None))
 def test_only_counts(self):
  calls=[]
  class R:
   def __init__(self,body):self.body=body
   def __enter__(self):return self
   def __exit__(self,*a):pass
   def read(self,n):return json.dumps(self.body).encode()
  def op(req,timeout):
   calls.append((req.get_method(),req.full_url));return R({'account':[{'path':'accounts/123','name':'private'}]} if '/accounts?' in req.full_url else {'container':[{'name':'private','publicId':'G-DM41FJYWX0'}]})
  self.assertEqual(p.inventory(['x']*3,refresh=lambda *a:'secret',opener=op),('ok',{'accounts':1,'containers':1,'gtm_containers':0,'google_tag_containers':1,'target_matches':1}))
  self.assertTrue(all(c[0]=='GET' and 'secret' not in c[1] for c in calls));self.assertIn('includeGoogleTags=true',calls[0][1])
 def test_bad_path_fails(self):
  class R:
   def __enter__(self):return self
   def __exit__(self,*a):pass
   def read(self,n):return b'{"account":[{"path":"accounts/1/../../me"}]}'
  with self.assertRaises(ValueError):p.inventory(['x']*3,refresh=lambda *a:'secret',opener=lambda *a,**k:R())
 def test_provider_reason_allowlist(self):
  import io
  e=urllib.error.HTTPError('https://test',403,'hidden',{},io.BytesIO(b'{"error":{"details":[{"reason":"SERVICE_DISABLED","metadata":{"url":"private"}}]}}'))
  self.assertEqual(p.error_category(e),'api_disabled')
  e=urllib.error.HTTPError('https://test',403,'hidden',{},io.BytesIO(b'{"error":{"details":[{"reason":"personal-secret"}]}}'))
  self.assertEqual(p.error_category(e),'denied_unknown')
 def test_guard(self):
  with patch.dict('os.environ',{'GITHUB_EVENT_NAME':'schedule'},clear=True),patch.object(p,'inventory') as f:self.assertEqual(p.main(),1);f.assert_not_called()
