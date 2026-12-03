#!/usr/bin/env python3
"""Print the raw Yandex diagnostics payload so unknown states stop being opaque.

The bridge reported four codes as UNKNOWN_STATE, which means the API sends a
value this codebase never anticipated. Without the raw body there is no way to
tell whether that is a real problem or an expected answer. Read-only.
"""
import json
import os
import sys
import urllib.parse

from webmaster_actions import ActionError, ApiError, NetworkError, SITE, YANDEX_API, api


def find_host(token, request=api):
    uid = request(YANDEX_API + '/user', token, 'OAuth').get('user_id')
    root = YANDEX_API + '/user/' + str(uid) + '/hosts'
    hosts = request(root, token, 'OAuth').get('hosts')
    hosts = [h for h in hosts if isinstance(h, dict)
             and h.get('ascii_host_url') == SITE and h.get('verified') is True]
    if len(hosts) != 1:
        raise ActionError('verified exact host unavailable')
    return root + '/' + urllib.parse.quote(hosts[0]['host_id'], safe='')


def main():
    token = os.environ.pop('SCM_WM_YANDEX_ACCESS_TOKEN', '')
    try:
        base = find_host(token)
        diagnostics = api(base + '/diagnostics', token, 'OAuth')
        sitemaps = api(base + '/user-added-sitemaps?limit=100', token, 'OAuth')
    except (ActionError, ApiError, NetworkError) as error:
        print('::error title=Raw diagnostics::' + str(error))
        return 1
    # The whole point is to see values this repository does not model.
    print('RAW_DIAGNOSTICS=' + json.dumps(diagnostics, ensure_ascii=False, sort_keys=True))
    print('RAW_SITEMAPS=' + json.dumps(sitemaps, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
