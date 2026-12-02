"""One-off HH app token issuance and vacancy probe; no token persistence.

Issuing an application token can revoke the previous one. Run only deliberately.
"""
import http.client
import json
import os
import re
import sys
from urllib.parse import urlencode
from hh_auth_probe import probe, USER_AGENT

MAX_BODY = 131072

def issue_and_probe(client_id, client_secret, connection_factory=http.client.HTTPSConnection, vacancy_probe=probe):
    if not all(isinstance(v, str) and re.fullmatch(r'[A-Za-z0-9._~+/-]{1,2048}={0,2}', v) for v in (client_id, client_secret)):
        return 'not_configured_or_invalid'
    connection = None
    try:
        connection = connection_factory('api.hh.ru', timeout=20)
        body = urlencode({'grant_type': 'client_credentials', 'client_id': client_id, 'client_secret': client_secret})
        connection.request('POST', '/token', body=body, headers={'Content-Type': 'application/x-www-form-urlencoded', 'Accept': 'application/json', 'User-Agent': USER_AGENT})
        response = connection.getresponse()
        if response.status != 200:
            return 'token_http_' + str(response.status) if type(response.status) is int and 100 <= response.status <= 599 else 'token_http_error'
        data = response.read(MAX_BODY + 1)
        if len(data) > MAX_BODY:
            return 'token_invalid_response'
        payload = json.loads(data)
        token = payload.get('access_token') if isinstance(payload, dict) else None
        if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9._~+/-]{1,2048}={0,2}', token):
            return 'token_invalid_response'
        return 'probe_' + vacancy_probe(token)
    except Exception:
        return 'token_network_or_parse_error'
    finally:
        if connection:
            try: connection.close()
            except Exception: pass


def main():
    client_id = os.environ.pop('HH_CLIENT_ID', '')
    client_secret = os.environ.pop('HH_CLIENT_SECRET', '')
    if not client_id or not client_secret:
        result = 'not_configured'
    else:
        result = issue_and_probe(client_id, client_secret)
    print('::notice title=HH one-time app check::result=' + result + '; token_not_saved; auto_apply=disabled')
    return 0 if result == 'probe_ok' else 1

if __name__ == '__main__':
    sys.exit(main())
