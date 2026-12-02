#!/usr/bin/env python3
"""One read-only /me request; emit only the auth category, never personal details."""
import http.client
import json
import os
import re
import sys


def probe(token, factory=http.client.HTTPSConnection):
    if not token: return 'not_configured'
    if not re.fullmatch(r'[A-Za-z0-9._~+/-]{1,2048}={0,2}', token): return 'invalid_token_format'
    connection = None
    try:
        connection = factory('api.hh.ru', timeout=20)
        connection.request('GET', '/me', headers={'Authorization':'Bearer ' + token, 'Accept':'application/json',
            'User-Agent':'DmitryGerasimovBot/1.0 (dmitry.gerasimov.2026@yandex.ru)'})
        response = connection.getresponse()
        body = response.read(131073)
        if response.status != 200: return 'http_' + str(response.status) if type(response.status) is int and 100 <= response.status <= 599 else 'http_error'
        if len(body) > 131072: return 'invalid_response'
        data = json.loads(body)
        if not isinstance(data, dict): return 'invalid_response'
        if data.get('auth_type') == 'applicant' and data.get('is_application') is not True and data.get('is_employer') is not True:
            return 'applicant_confirmed'
        return 'different_or_unknown_auth_type'
    except Exception:
        return 'unavailable_or_invalid'
    finally:
        if connection:
            try: connection.close()
            except Exception: pass


def main():
    if os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch' or os.environ.get('GITHUB_REF') != 'refs/heads/main' or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388':
        print('HH applicant probe blocked.', file=sys.stderr); return 1
    result = probe(os.environ.pop('HH_APPLICANT_ACCESS_TOKEN', ''))
    print(f'::notice title=HH applicant access::result={result}; requests=at_most_one; profile_not_output; auto_apply=disabled')
    return 0 if result in ('applicant_confirmed', 'not_configured') else 1

if __name__ == '__main__': raise SystemExit(main())
