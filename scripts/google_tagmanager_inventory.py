#!/usr/bin/env python3
"""Read GTM account/container counts without emitting identities or changing tags.

Ask only for the account paths, container/tag IDs and pagination needed to
calculate the counts. Responses with unrequested fields are rejected, though
such data would already have reached memory if the provider ignored the mask.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

from webmaster_after_deploy import refresh_google
from webmaster_readonly import NoRedirect

BASE = 'https://tagmanager.googleapis.com/tagmanager/v2/'
MAX_RESPONSE = 1_048_576
MAX_ITEMS = 1000
MAX_PAGES = 10
MAX_PAGE_TOKEN = 4096
ACCOUNT_FIELDS = 'account(path),nextPageToken'
CONTAINER_FIELDS = 'container(publicId,tagIds),nextPageToken'
TARGET = 'G-DM41FJYWX0'


def _unique_object(pairs):
    """Reject duplicate keys, including a hidden second copy of a field."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('invalid response')
        result[key] = value
    return result


def error_category(error):
    """Only return fixed provider reason identifiers, never error text or URLs."""
    try:
        raw = error.read(16385)
        if len(raw) > 16384:
            return 'denied_unknown'
        data = json.loads(raw)
        details = data.get('error', {}).get('details', []) if isinstance(data, dict) else []
        if not isinstance(details, list):
            return 'denied_unknown'
        allowed = {'SERVICE_DISABLED': 'api_disabled',
                   'ACCESS_TOKEN_SCOPE_INSUFFICIENT': 'scope_insufficient',
                   'IAM_PERMISSION_DENIED': 'permission_denied',
                   'API_KEY_SERVICE_BLOCKED': 'api_blocked',
                   'CONSUMER_INVALID': 'consumer_invalid'}
        for item in details[:20]:
            if isinstance(item, dict) and item.get('reason') in allowed:
                return allowed[item['reason']]
    except Exception:
        pass
    return 'denied_unknown'


def inventory(creds, *, refresh=refresh_google, opener=None):
    if not all(creds):
        return 'not_configured', None
    token = refresh(*creds)
    if not isinstance(token, str) or not token or '\n' in token or '\r' in token:
        raise ValueError('token')
    op = opener or urllib.request.build_opener(NoRedirect).open

    def list_items(path, key):
        is_accounts = path == 'accounts' and key == 'account'
        is_containers = (key == 'container' and
                         re.fullmatch(r'accounts/[1-9][0-9]{0,24}/containers', path))
        if not is_accounts and not is_containers:
            raise ValueError('path')
        result = []
        page = ''
        seen = set()
        for _ in range(MAX_PAGES):
            params = {'fields': ACCOUNT_FIELDS if is_accounts else CONTAINER_FIELDS}
            if is_accounts:
                params['includeGoogleTags'] = 'true'
            if page:
                params['pageToken'] = page
            url = BASE + path + '?' + urllib.parse.urlencode(params)
            req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + token,
                                                       'Accept': 'application/json'}, method='GET')
            with op(req, timeout=20) as response:
                raw = response.read(MAX_RESPONSE + 1)
            if len(raw) > MAX_RESPONSE:
                raise ValueError('size')
            data = json.loads(raw, object_pairs_hook=_unique_object)
            if not isinstance(data, dict) or set(data) - {key, 'nextPageToken'}:
                raise ValueError('response')
            items = data.get(key, [])
            if (not isinstance(items, list) or len(items) > MAX_ITEMS
                    or any(not isinstance(item, dict) for item in items)):
                raise ValueError('items')
            if is_accounts:
                if any(set(item) != {'path'} for item in items):
                    raise ValueError('account fields')
            elif any(set(item) - {'publicId', 'tagIds'} for item in items):
                raise ValueError('container fields')
            result.extend(items)
            if len(result) > MAX_ITEMS:
                raise ValueError('limit')
            page = data.get('nextPageToken', '')
            if not isinstance(page, str) or len(page) > MAX_PAGE_TOKEN:
                raise ValueError('page')
            if not page:
                return result
            if page in seen:
                raise ValueError('pagination')
            seen.add(page)
        raise ValueError('pagination limit')

    try:
        accounts = list_items('accounts', 'account')
        containers = target_matches = gtm_count = google_tag_count = 0
        for account in accounts:
            path = account.get('path', '')
            if not isinstance(path, str) or not re.fullmatch(r'accounts/[1-9][0-9]{0,24}', path):
                raise ValueError('identity')
            items = list_items(path + '/containers', 'container')
            containers += len(items)
            for item in items:
                public = item.get('publicId', '')
                ids = item.get('tagIds', [])
                if (not isinstance(public, str) or not isinstance(ids, list)
                        or any(not isinstance(value, str) for value in ids)):
                    raise ValueError('container')
                if public.startswith('GTM-'):
                    gtm_count += 1
                if public.startswith(('G-', 'GT-')):
                    google_tag_count += 1
                if TARGET == public or TARGET in ids:
                    target_matches += 1
        return 'ok', {'accounts': len(accounts), 'containers': containers,
                      'gtm_containers': gtm_count, 'google_tag_containers': google_tag_count,
                      'target_matches': target_matches}
    except urllib.error.HTTPError as error:
        try:
            status = (error_category(error) if error.code == 403 else
                      {401: 'unauthorized', 404: 'not_found', 429: 'rate_limited'}.get(error.code, 'http_other'))
        finally:
            error.close()
        return status, None


def main():
    if (os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or not os.environ.get('GITHUB_REF', '').startswith('refs/heads/')
            or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388'):
        return 1
    credentials = [os.environ.pop('SCM_GTM_' + key, '') for key in
                   ('CLIENT_ID', 'CLIENT_SECRET', 'REFRESH_TOKEN')]
    try:
        status, counts = inventory(credentials)
        suffix = '; ' + '; '.join(key + '=' + str(value) for key, value in counts.items()) if counts is not None else ''
        print('::notice title=Google Tag Manager inventory::status=' + status + suffix
              + '; identities_not_output; match_checks_only_public_id_and_tag_ids; edit_role_unverified; writes=0')
        return 0 if status in ('ok', 'not_configured') else 1
    except Exception:
        print('::error title=Google Tag Manager inventory::read_failed; writes=0', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
