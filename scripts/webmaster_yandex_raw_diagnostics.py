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
        # /sitemaps is what the crawler reports; /user-added-sitemaps is only
        # the list of what was submitted. They can legitimately differ.
        sitemaps = api(base + '/sitemaps?limit=100', token, 'OAuth')
        added = api(base + '/user-added-sitemaps?limit=100', token, 'OAuth')
    except (ActionError, ApiError, NetworkError) as error:
        print('::error title=Raw diagnostics::' + str(error))
        return 1
    # stdout is invisible from the working environment: CI logs come back
    # empty and artefacts sit on an unreachable host. Annotations and issue
    # comments are the channels that can actually be read.
    raw = json.dumps(
        {'diagnostics': diagnostics, 'crawler_sitemaps': sitemaps,
         'submitted_sitemaps': added},
        ensure_ascii=False, sort_keys=True)
    print('RAW_JSON=' + raw)
    # One annotation carries a single line, so split on the codes that matter.
    print('::notice title=Raw diagnostics::' + raw[:600].replace('\n', ' '))
    print('::warning title=Crawler sitemaps::' + json.dumps(sitemaps, ensure_ascii=False)[:500].replace('\n', ' '))
    print('::warning title=Submitted sitemaps::' + json.dumps(added, ensure_ascii=False)[:300].replace('\n', ' '))
    return 0


if __name__ == '__main__':
    sys.exit(main())
