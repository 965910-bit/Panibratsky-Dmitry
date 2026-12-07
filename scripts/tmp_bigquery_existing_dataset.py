#!/usr/bin/env python3
"""Read only the previously observed BigQuery dataset and one metadata page.

The fixed target was shown previously by the owner; this does not establish a
current GA4 link or access to table contents. No SQL or provider writes.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request

from google_report_readiness import refresh_classified, _valid_credential
from telegram_report import NoRedirect

REPOSITORY_ID = '1102759388'
BRANCH = 'refs/heads/arena/7898143a-panibratsky-dmitry'
PROJECT = 'scm-news-lk'
DATASET = 'analytics_531336422'
BASE = 'https://bigquery.googleapis.com/bigquery/v2/projects/' + PROJECT + '/datasets/' + DATASET
TABLES = BASE + '/tables?maxResults=100'
MAX_RESPONSE = 1048576


def read(url, token, *, opener=None):
    if url not in (BASE, TABLES) or not _valid_credential(token):
        return 'invalid_request', None
    request = urllib.request.Request(url, method='GET', headers={
        'Authorization': 'Bearer ' + token, 'Accept': 'application/json'})
    try:
        open_request = opener or urllib.request.build_opener(NoRedirect).open
        with open_request(request, timeout=20) as response:
            raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            return 'invalid_response', None
        payload = json.loads(raw)
        return ('ok', payload) if isinstance(payload, dict) else ('invalid_response', None)
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        return ({401: 'unauthorized', 403: 'denied', 404: 'not_found_or_hidden',
                 429: 'rate_limited'}.get(code, 'http_other')), None
    except Exception:
        return 'unconfirmed', None


def probe(creds, *, refresh=refresh_classified, request=read):
    result = {'oauth': 'unconfirmed', 'dataset': 'not_checked', 'event_tables': 'not_checked'}
    try:
        oauth, token = refresh(creds)
        allowed_oauth = {'ok', 'invalid_configuration', 'invalid_grant', 'invalid_client',
                         'unauthorized_client', 'access_denied', 'invalid_request', 'http_400',
                         'http_401', 'http_403', 'http_404', 'http_429', 'http_5xx', 'http_other',
                         'network_or_unconfirmed', 'invalid_response'}
        result['oauth'] = oauth if isinstance(oauth, str) and oauth in allowed_oauth else 'unconfirmed'
        if result['oauth'] != 'ok' or not _valid_credential(token):
            return result
        status, payload = request(BASE, token)
        allowed = {'ok', 'invalid_request', 'invalid_response', 'unauthorized', 'denied',
                   'not_found_or_hidden', 'rate_limited', 'http_other', 'unconfirmed'}
        if status != 'ok':
            result['dataset'] = status if isinstance(status, str) and status in allowed else 'unconfirmed'
            return result
        ref = payload.get('datasetReference') if isinstance(payload, dict) else None
        if not isinstance(ref, dict) or ref.get('projectId') != PROJECT or ref.get('datasetId') != DATASET:
            result['dataset'] = 'invalid_response'
            return result
        result['dataset'] = 'ok'
        status, payload = request(TABLES, token)
        if status != 'ok':
            result['event_tables'] = status if isinstance(status, str) and status in allowed else 'unconfirmed'
            return result
        tables = payload.get('tables', []) if isinstance(payload, dict) else None
        if not isinstance(tables, list) or len(tables) > 100:
            result['event_tables'] = 'invalid_response'
            return result
        names = []
        for item in tables:
            ref = item.get('tableReference') if isinstance(item, dict) else None
            name = ref.get('tableId') if isinstance(ref, dict) else None
            if (not isinstance(name, str) or ref.get('projectId') != PROJECT
                    or ref.get('datasetId') != DATASET):
                result['event_tables'] = 'invalid_response'
                return result
            names.append(name)
        found = any(re.fullmatch(r'events_[0-9]{8}', name) for name in names)
        # One page only: absence cannot establish that no matching table exists.
        result['event_tables'] = 'present_first_page' if found else 'not_seen_first_page'
        return result
    except Exception:
        return result


def main(env=None):
    env = os.environ if env is None else env
    if (env.get('GITHUB_REPOSITORY_ID') != REPOSITORY_ID
            or env.get('GITHUB_REF') != BRANCH
            or env.get('GITHUB_EVENT_NAME') != 'push'
            or env.get('GITHUB_RUN_ATTEMPT') != '1'):
        print('BigQuery metadata check blocked.', file=sys.stderr)
        return 1
    creds = tuple(env.get('SCM_BQ_READ_' + suffix, '') for suffix in
                  ('CLIENT_ID', 'CLIENT_SECRET', 'REFRESH_TOKEN'))
    state = probe(creds)
    print('::notice title=Existing BigQuery metadata::oauth=' + state['oauth']
          + '; dataset=' + state['dataset'] + '; event_tables=' + state['event_tables']
          + '; one_page_only; no_sql; no_table_contents; no_settings_changes; no_messages')
    return 0 if state['dataset'] == 'ok' else 1


if __name__ == '__main__':
    raise SystemExit(main())
