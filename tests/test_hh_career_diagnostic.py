import sys, unittest, types, json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import hh_career_diagnostic as p

class CareerDiagnosticTests(unittest.TestCase):
    def test_get_is_read_only_and_fixed_host(self):
        calls=[]
        class Conn:
            def __init__(self,host,timeout): calls.append(host)
            def request(self,method,path,headers): calls.append((method,path))
            def getresponse(self): return types.SimpleNamespace(status=200, read=lambda n: b'{"items":[]}')
            def close(self): pass
        self.assertEqual(p.get('/resumes/mine','token',Conn), (200,{'items':[]}))
        self.assertEqual(calls,['api.hh.ru',('GET','/resumes/mine')])
    def test_public_item_drops_other_fields(self):
        v=p.public_item({'id':'123', 'name':'manager', 'email':'private', 'employer':{'name':'company','contacts':'private'}})
        self.assertNotIn('private',str(v)); self.assertIsNone(p.public_item({'id':'bad'}))
    def test_unknown_errors_not_printed(self):
        def broken(*a,**k): raise Exception('secret')
        self.assertEqual(p.get('/me','token',broken),(None,None))
    def test_manual_only(self):
        with patch.dict('os.environ',{'GITHUB_EVENT_NAME':'schedule','GITHUB_REPOSITORY_ID':'1102759388','GITHUB_REF':'refs/heads/main'},clear=True), patch.object(p,'get') as get:
            self.assertEqual(p.main(),1); get.assert_not_called()
