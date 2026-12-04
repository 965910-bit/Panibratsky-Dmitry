#!/usr/bin/env python3
"""Find out exactly what the Yandex token is allowed to do, by asking it.

Why this exists: every write to Webmaster returns HTTP 504 while every read
returns 200. Guessing at the cause is useless, and the error body is thrown
away by the shared client. This asks each endpoint in turn, keeps the raw
status, error_code and message, and prints them where they can be read.

The distinction that matters: Yandex has two scopes, webmaster:hostinfo and
webmaster:verify. Per its own error reference, reads of statistics require
`verify` too. So if a statistics read succeeds, the token already holds
write scope and the 504 is not a permissions problem at all. If it answers
403 ACCESS_FORBIDDEN with a "Required scope" line, the token is missing it.

Read-only for everything except the single recrawl POST, which is the exact
operation that has been failing. It is attempted once, for one url, because
a success there consumes one unit of a quota of fifty that is otherwise
unused, and a failure reveals the real error instead of a guess.

Never prints or stores the token.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

from webmaster_actions import SITE, YANDEX_API

TIMEOUT = 30
BODY_PEEK = 400


def call(url, token, method='GET', body=None, scheme='OAuth'):
    """Return status and a readable error, keeping what the shared client drops."""
    data = json.dumps(body).encode('utf-8') if body is not None else None
    headers = {'Authorization': scheme + ' ' + token, 'Accept': 'application/json'}
    if data is not None:
        headers['Content-Type'] = 'application/json'
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            raw = response.read(200_000)
            # A 202 from the recrawl queue carries task_id and quota_remainder.
            # Keeping them answers 'did anything actually happen' directly,
            # instead of inferring it from the quota later.
            detail = None
            try:
                parsed = json.loads(raw) if raw else {}
                if isinstance(parsed, dict):
                    known = {k: v for k, v in parsed.items()
                             if k in ('task_id', 'quota_remainder', 'state', 'url')}
                    # Anything else that is small enough to read: the owners
                    # answer carries the roles and is the whole point here.
                    rest = {k: v for k, v in parsed.items() if k not in known}
                    if rest and len(json.dumps(rest, ensure_ascii=False)) <= 300:
                        known.update(rest)
                    detail = known
            except ValueError:
                detail = None
            return {'status': response.status, 'error_code': None,
                    'error_message': None, 'detail': detail or None, 'ok': True}
    except urllib.error.HTTPError as error:
        text = ''
        try:
            text = error.read(BODY_PEEK).decode('utf-8', 'replace')
        except OSError:
            pass
        code = message = None
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                code, message = parsed.get('error_code'), parsed.get('error_message')
        except ValueError:
            pass
        return {'status': error.code, 'error_code': code,
                'error_message': message or text[:200] or None, 'ok': False}
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return {'status': None, 'error_code': 'NETWORK',
                'error_message': type(error).__name__, 'ok': False}


def read_json(url, token):
    """Body of a GET that is already known to be allowed, or None."""
    request = urllib.request.Request(url, headers={'Authorization': 'OAuth ' + token})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read())
    except (ValueError, OSError, urllib.error.HTTPError):
        return None


def endpoints(user_id, host_id):
    """(label, url, method, body) for every question worth asking."""
    base = YANDEX_API + '/user/' + str(user_id) + '/hosts/' + urllib.parse.quote(host_id, safe='')
    home = SITE + 'index.html' if not SITE.endswith('/') else SITE
    return [
        ('list_sites', YANDEX_API + '/user/' + str(user_id) + '/hosts', 'GET', None),
        # Who this account is on the host: owner, administrator or observer.
        # A role below owner would explain a refused recrawl with valid scope.
        ('owners', base + '/owners', 'GET', None),
        ('verification', base + '/verification', 'GET', None),
        # These read statistics and, by Yandex's own reference, need verify.
        ('summary', base + '/summary', 'GET', None),
        ('sqi_history', base + '/sqi-history', 'GET', None),
        # order_by is required; without it the API answers 400 FIELD_VALIDATION_ERROR.
        ('popular_queries', base + '/search-queries/popular?order_by=TOTAL_SHOWS'
                            '&query_indicator=TOTAL_SHOWS&limit=5', 'GET', None),
        # The three resources the coverage join reads, each asked alone so a
        # failure can be attributed to one of them instead of all three.
        ('in_search', base + '/search-urls/in-search/samples?offset=0&limit=5', 'GET', None),
        ('search_events', base + '/search-urls/events/samples?offset=0&limit=5', 'GET', None),
        ('indexing_samples', base + '/indexing/samples?offset=0&limit=5', 'GET', None),
        ('indexing_history', base + '/indexing/history', 'GET', None),
        ('recrawl_quota', base + '/recrawl/quota', 'GET', None),
        # The exact write that has been failing.
        ('recrawl_post', base + '/recrawl/queue', 'POST', {'url': home}),
    ]


def verdict(result):
    """One plain phrase per answer, so the table reads without the raw body."""
    if result.get('ok'):
        return 'ok'
    status = result.get('status')
    code = result.get('error_code')
    message = (result.get('error_message') or '').replace('\n', ' ')
    if code == 'ACCESS_FORBIDDEN' or status == 403:
        if 'scope' in message.lower():
            return 'NO_SCOPE: ' + message[:160]
        return 'FORBIDDEN: ' + message[:160]
    if status in (401,):
        return 'TOKEN_EXPIRED'
    if status in (500, 502, 503, 504):
        return f'server_{status}: ' + message[:160]
    return f'{status}:{code}'


def main():
    token = os.environ.pop('SCM_WM_YANDEX_ACCESS_TOKEN', '')
    if not token:
        print('::error title=Permission audit::no token in the environment')
        return 1
    user = read_json(YANDEX_API + '/user', token)
    if not isinstance(user, dict) or type(user.get('user_id')) is not int:
        print('::error title=Permission audit::token rejected at /user')
        return 1
    user_id = user['user_id']
    listed = read_json(YANDEX_API + '/user/' + str(user_id) + '/hosts', token)
    listed = listed.get('hosts') if isinstance(listed, dict) else None
    if not isinstance(listed, list):
        print('::error title=Permission audit::host list unreadable')
        return 1
    verified = [h for h in listed if isinstance(h, dict)
                and h.get('ascii_host_url') == SITE and h.get('verified') is True]
    if len(verified) != 1:
        print('::error title=Permission audit::verified host not found')
        return 1
    host_id = verified[0]['host_id']

    lines = []
    for label, url, method, body in endpoints(user_id, host_id):
        result = call(url, token, method=method, body=body)
        outcome = verdict(result)
        if label == 'owners' and result.get('ok'):
            outcome += ' ' + json.dumps(result.get('detail'), ensure_ascii=False)[:400]
        if result.get('detail'):
            outcome += ' ' + json.dumps(result['detail'], ensure_ascii=False)
        lines.append(f'{label}: {outcome}')
        print(f'::notice title=Permission audit {label}::{outcome}')
    # One compact line with everything, so the whole picture survives in one place.
    print('PERMISSION_AUDIT=' + ' | '.join(lines))
    return 0


if __name__ == '__main__':
    sys.exit(main())
