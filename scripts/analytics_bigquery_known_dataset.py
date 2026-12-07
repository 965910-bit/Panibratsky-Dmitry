#!/usr/bin/env python3
"""Read metadata for the owner's previously observed BigQuery dataset.

This explicit, manual diagnostic is independent of GA4 credentials. It cannot
confirm a current GA4-to-BigQuery link and never runs SQL or reads table rows.
Only fixed status categories are emitted; API responses and tokens stay in
memory. The target is fixed to the dataset previously shown by the owner.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request

from google_report_readiness import _valid_credential, refresh_classified
from telegram_report import NoRedirect

REPOSITORY_ID = '1102759388'
PROJECT = 'scm-news-lk'
DATASET = 'analytics_531336422'
DATASET_BASE = 'https://bigquery.googleapis.com/bigquery/v2/projects/' + PROJECT + '/datasets/' + DATASET
# Default responses can include access entries, labels and display names.
# Ask Google to return only the references needed for these fixed checks.
DATASET_URL = (DATASET_BASE + '?datasetView=METADATA&'
               'fields=datasetReference%28projectId%2CdatasetId%29')
TABLES_URL = (DATASET_BASE + '/tables?maxResults=100&'
              'fields=tables%28tableReference%28projectId%2CdatasetId%2CtableId%29%29')
MAX_RESPONSE = 1_048_576

OAUTH_STATUSES = frozenset({
    'ok', 'invalid_configuration', 'invalid_grant', 'invalid_client',
    'unauthorized_client', 'access_denied', 'invalid_request', 'http_400',
    'http_401', 'http_403', 'http_404', 'http_429', 'http_5xx', 'http_other',
    'network_or_unconfirmed', 'invalid_response', 'unconfirmed',
})
READ_FAILURES = frozenset({
    'invalid_request', 'invalid_response', 'unauthorized', 'denied',
    'not_found_or_hidden', 'rate_limited', 'http_other', 'unconfirmed',
})
DATASET_STATUSES = READ_FAILURES | {'ok', 'not_checked'}
TABLE_STATUSES = READ_FAILURES | {'present_first_page', 'not_seen_first_page', 'not_checked'}


def _read_json(url, token, *, opener=None):
    """Make one fixed GET without following redirects or exposing responses."""
    if url not in (DATASET_URL, TABLES_URL) or not _valid_credential(token):
        return 'invalid_request', None
    request = urllib.request.Request(url, method='GET', headers={
        'Authorization': 'Bearer ' + token, 'Accept': 'application/json',
    })
    try:
        open_request = opener or urllib.request.build_opener(NoRedirect).open
        with open_request(request, timeout=20) as response:
            raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            return 'invalid_response', None
        data = json.loads(raw)
        return ('ok', data) if isinstance(data, dict) else ('invalid_response', None)
    except urllib.error.HTTPError as error:
        status = {401: 'unauthorized', 403: 'denied', 404: 'not_found_or_hidden',
                  429: 'rate_limited'}.get(error.code, 'http_other')
        error.close()
        return status, None
    except Exception:
        # Do not copy exception text, API error bodies, URLs or headers to logs.
        return 'unconfirmed', None


def _safe_status(status, allowed):
    return status if isinstance(status, str) and status in allowed else 'unconfirmed'


def inspect(credentials, *, refresh=refresh_classified, request=_read_json):
    """Refresh existing credentials and inspect only the fixed metadata target."""
    result = {'oauth': 'unconfirmed', 'dataset': 'not_checked', 'event_tables': 'not_checked'}
    try:
        oauth, token = refresh(credentials)
        result['oauth'] = _safe_status(oauth, OAUTH_STATUSES)
        if result['oauth'] != 'ok':
            return result
        if not _valid_credential(token):
            result['oauth'] = 'invalid_response'
            return result

        status, payload = request(DATASET_URL, token)
        if status != 'ok':
            result['dataset'] = _safe_status(status, READ_FAILURES)
            return result
        # Fail closed if the provider returns more fields than requested.
        if not isinstance(payload, dict) or set(payload) != {'datasetReference'}:
            result['dataset'] = 'invalid_response'
            return result
        ref = payload.get('datasetReference')
        if (not isinstance(ref, dict) or set(ref) != {'projectId', 'datasetId'}
                or ref.get('projectId') != PROJECT or ref.get('datasetId') != DATASET):
            result['dataset'] = 'invalid_response'
            return result
        result['dataset'] = 'ok'

        status, payload = request(TABLES_URL, token)
        if status != 'ok':
            result['event_tables'] = _safe_status(status, READ_FAILURES)
            return result
        if not isinstance(payload, dict) or set(payload) - {'tables'}:
            result['event_tables'] = 'invalid_response'
            return result
        tables = payload.get('tables', [])
        if not isinstance(tables, list) or len(tables) > 100:
            result['event_tables'] = 'invalid_response'
            return result
        names = []
        for item in tables:
            ref = item.get('tableReference') if isinstance(item, dict) else None
            if (not isinstance(item, dict) or set(item) != {'tableReference'}
                    or not isinstance(ref, dict) or set(ref) != {'projectId', 'datasetId', 'tableId'}
                    or ref.get('projectId') != PROJECT or ref.get('datasetId') != DATASET
                    or not isinstance(ref.get('tableId'), str)):
                result['event_tables'] = 'invalid_response'
                return result
            names.append(ref['tableId'])
        result['event_tables'] = ('present_first_page' if any(
            re.fullmatch(r'events_[0-9]{8}', name) for name in names) else 'not_seen_first_page')
        return result
    except Exception:
        if result['dataset'] == 'ok' and result['event_tables'] == 'not_checked':
            result['event_tables'] = 'unconfirmed'
        return result


def main(env=None):
    env = os.environ if env is None else env
    ref = env.get('GITHUB_REF', '')
    if (env.get('GITHUB_REPOSITORY_ID') != REPOSITORY_ID
            or env.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or env.get('GITHUB_RUN_ATTEMPT') != '1'
            or not isinstance(ref, str) or not re.fullmatch(r'refs/heads/[^\s]{1,255}', ref)):
        print('Known BigQuery dataset check blocked.', file=sys.stderr)
        return 1
    credentials = tuple(env.get('SCM_BQ_READ_' + suffix, '') for suffix in
                        ('CLIENT_ID', 'CLIENT_SECRET', 'REFRESH_TOKEN'))
    state = inspect(credentials)
    # Do not print arbitrary values even if a helper unexpectedly misbehaves.
    state = state if isinstance(state, dict) else {}
    oauth = _safe_status(state.get('oauth'), OAUTH_STATUSES)
    dataset = _safe_status(state.get('dataset'), DATASET_STATUSES)
    tables = _safe_status(state.get('event_tables'), TABLE_STATUSES)
    print('::notice title=Known BigQuery dataset metadata::oauth=' + oauth
          + '; dataset=' + dataset + '; event_tables=' + tables
          + '; one_page_only; ga4_link_unverified; no_sql; no_table_rows; no_changes; no_messages')
    return 0 if (oauth == 'ok' and dataset == 'ok'
                 and tables in ('present_first_page', 'not_seen_first_page')) else 1


if __name__ == '__main__':
    raise SystemExit(main())
