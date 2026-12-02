import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import hh_issue_probe as hh

class Response:
    def __init__(self, status, data): self.status, self.data = status, data
    def read(self, limit): return self.data[:limit]

class TestHHAppIssue(unittest.TestCase):
    def test_one_post_and_private_token_for_probe(self):
        requests = []
        class Conn:
            def __init__(self, host, timeout): self.host = host
            def request(self, method, path, body, headers): requests.append((self.host, method, path, body, headers))
            def getresponse(self): return Response(200, b'{"access_token":"TOKEN"}')
            def close(self): pass
        captured = []
        result = hh.issue_and_probe('CLIENT', 'SECRET', Conn, lambda token: captured.append(token) or 'ok')
        self.assertEqual(result, 'probe_ok')
        self.assertEqual(captured, ['TOKEN'])
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0][:3], ('api.hh.ru', 'POST', '/token'))
        self.assertNotIn('SECRET', result)

    def test_missing_input_never_contacts_api(self):
        with patch.dict(hh.os.environ, {}, clear=True), patch.object(hh, 'issue_and_probe') as func:
            self.assertEqual(hh.main(), 1)
            func.assert_not_called()

    def test_http_error_does_not_send_vacancy_request(self):
        class Conn:
            def __init__(self, *a, **kw): pass
            def request(self, *a, **kw): pass
            def getresponse(self): return Response(403, b'SECRET')
            def close(self): pass
        with patch.object(hh, 'probe') as p:
            self.assertEqual(hh.issue_and_probe('A', 'B', Conn, p), 'token_http_403')
            p.assert_not_called()

if __name__ == '__main__': unittest.main()
