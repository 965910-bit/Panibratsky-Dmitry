import json
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import hh_applicant_resume_probe as p

class ResumeProbeTests(unittest.TestCase):
    def test_reads_only_me_and_mine_and_only_returns_count(self):
        calls=[]
        class Conn:
            def __init__(self, host, timeout): calls.append(('host', host))
            def request(self, method, path, headers): calls.append((method,path,headers))
            def getresponse(self):
                content = {'auth_type':'applicant','email':'private'} if calls[-1][1] == '/me' else {'items':[{'id':'private','title':'private'}]}
                return types.SimpleNamespace(status=200,read=lambda size:json.dumps(content).encode())
            def close(self): pass
        self.assertEqual(p.inspect('token', Conn), ('ok', 1))
        self.assertEqual([x[1] for x in calls if x[0]=='GET'], ['/me', '/resumes/mine'])
        self.assertTrue(all('token' not in x[1] for x in calls if x[0]=='GET'))
    def test_refuses_unconfirmed_and_does_not_leak_errors(self):
        with patch.object(p, 'check_applicant', return_value='not_applicant'):
            self.assertEqual(p.inspect('token'), ('applicant_not_confirmed',None))
        with patch.object(p, 'check_applicant', return_value='applicant_confirmed'):
            def broken(*a,**kw): raise RuntimeError('private secret')
            self.assertEqual(p.inspect('token',broken), ('unavailable_or_invalid',None))
        self.assertEqual(p.inspect(''), ('not_configured',None))
    def test_manual_only(self):
        with patch.dict(os.environ, {'GITHUB_EVENT_NAME':'schedule','GITHUB_REF':'refs/heads/main','GITHUB_REPOSITORY_ID':'1102759388'},clear=True), patch.object(p,'inspect') as read:
            self.assertEqual(p.main(),1)
            read.assert_not_called()

if __name__ == '__main__': unittest.main()
