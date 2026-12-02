import json,sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import analytics_bigquery_tables_probe as p
class TestTables(unittest.TestCase):
    def test_metadata_only(self):
        calls=[]
        class R:
            def __enter__(self): return self
            def __exit__(self,*a): pass
            def read(self,n): return json.dumps({'tables':[{'tableReference':{'tableId':'events_20261101'}},{'tableReference':{'tableId':'secret'}}]}).encode()
        def op(req,timeout):calls.append((req.get_method(),req.full_url));return R()
        status,counts=p.inspect(['a']*3,['b']*3,identify=lambda *a,**k:{'property':'properties/123','domain_matches':True,'token':'token'},list_pages=lambda *a,**k:[{'project':'projects/555'}],refresh=lambda *a:'secret',opener=op)
        self.assertEqual((status,counts),('listed',{'daily_tables':1,'intraday_tables':0,'latest_daily_date':'2026-11-01'}));self.assertEqual(calls[0][0],'GET');self.assertNotIn('secret',calls[0][1]);self.assertTrue(calls[0][1].startswith('https://bigquery.googleapis.com/bigquery/v2/projects/555/datasets/analytics_123/tables?'))
    def test_injection_blocked(self):
        with self.assertRaises(ValueError): p.inspect(['a']*3,['b']*3,identify=lambda *a,**k:{'property':'properties/123','domain_matches':True,'token':'t'},list_pages=lambda *a,**k:[{'project':'projects/123/../../foo'}])
    def test_guard(self):
        with patch.dict('os.environ',{'GITHUB_EVENT_NAME':'schedule'},clear=True), patch.object(p,'inspect') as f: self.assertEqual(p.main(),1); f.assert_not_called()
