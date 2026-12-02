#!/usr/bin/env python3
"""One bounded, read-only request for own resume list; never prints its contents."""
import http.client
import json
import os
import re
import sys
from hh_applicant_probe import probe as check_applicant
from hh_analytics import classify_api_error


def inspect(token, factory=http.client.HTTPSConnection):
    if not token: return 'not_configured', None
    if not re.fullmatch(r'[A-Za-z0-9._~+/-]{1,2048}={0,2}', token): return 'invalid_token_format', None
    if check_applicant(token, factory) != 'applicant_confirmed': return 'applicant_not_confirmed', None
    conn = None
    try:
        conn = factory('api.hh.ru', timeout=20)
        conn.request('GET', '/resumes/mine', headers={'Authorization': 'Bearer '+token, 'Accept': 'application/json',
            'User-Agent': 'DmitryGerasimovBot/1.0 (dmitry.gerasimov.2026@yandex.ru)'})
        response = conn.getresponse()
        raw = response.read(2 * 1024 * 1024 + 1)
        if response.status != 200:
            category = classify_api_error(type('Response', (), {'body': lambda self: raw})())
            result = 'http_' + str(response.status) if type(response.status) is int and 100 <= response.status <= 599 else 'http_error'
            return result + ('_' + category if category else ''), None
        if len(raw) > 2 * 1024 * 1024: return 'invalid_response', None
        data = json.loads(raw)
        items = data.get('items') if isinstance(data, dict) else None
        if not isinstance(items, list) or len(items) > 1000: return 'invalid_response', None
        return 'ok', len(items)
    except Exception:
        return 'unavailable_or_invalid', None
    finally:
        if conn:
            try: conn.close()
            except Exception: pass


def main():
    if (os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or not os.environ.get('GITHUB_REF', '').startswith('refs/heads/')
            or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388'):
        print('HH resume probe blocked.', file=sys.stderr); return 1
    result, count = inspect(os.environ.pop('HH_APPLICANT_ACCESS_TOKEN', ''))
    extra = '; resumes_returned=' + str(count) if type(count) is int else ''
    print(f'::notice title=HH resume read access::result={result}{extra}; requests=at_most_two; contents_not_output; changes=0; auto_apply=disabled')
    return 0 if result in ('ok','not_configured') else 1

if __name__ == '__main__': raise SystemExit(main())
