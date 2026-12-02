import json, sys, unittest, urllib.error
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import analytics_ga4_users_probe as p
class TestUsersProbe(unittest.TestCase):
    def test_no_user_credentials_no_request(self):
        self.assertEqual(p.probe(['a']*3,['']*3),('not_configured',None))
    def test_read_only_counts_never_exposes_identity(self):
        calls=[]
        class Response:
            def __enter__(self): return self
            def __exit__(self,*a): pass
            def read(self,n): return json.dumps({'accessBindings':[{'user':'private','roles':['administrator']}]}).encode()
        def open_(req,timeout): calls.append((req.get_method(),req.full_url));return Response()
        result=p.probe(['x']*3,['y']*3,find=lambda *a,**k:{'property':'properties/123','domain_matches':True},refresh=lambda *a:'secret',opener=open_)
        self.assertEqual(result,('property_list_accessible',1));self.assertEqual(calls[0][0],'GET'); self.assertNotIn('secret',calls[0][1]);self.assertNotIn('private',str(result))
    def test_403_classified(self):
        def deny(req,timeout): raise urllib.error.HTTPError(req.full_url,403,'private',{},None)
        result=p.probe(['x']*3,['y']*3,find=lambda *a,**k:{'property':'properties/1','domain_matches':True},refresh=lambda *a:'token',opener=deny)
        self.assertEqual(result,('denied_scope_or_role',None))
    def test_workflow_guard(self):
        with patch.dict('os.environ',{'GITHUB_EVENT_NAME':'schedule'},clear=True),patch.object(p,'probe') as f:
            self.assertEqual(p.main(),1);f.assert_not_called()
