#!/usr/bin/env python3
"""Verify GA4 property identity and reported Editor access using a short-lived token.

The token may have edit scope, but this readiness check only sends GET requests.
It does not configure Cloud, grant roles, write to GA4, or send reports. Cloud-side
Workload Identity Federation restrictions are still required.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

REPOSITORY_ID = '1102759388'
OWNER_ID = '243865161'
MAIN_WORKFLOW = '.github/workflows/analytics-ga4-wif.yml'
BRANCH_WORKFLOW = '.github/workflows/analytics-ga4-users-probe.yml'
BRANCH_PREFIX = 'refs/heads/arena/7898143a-'
REPO_PATTERN = re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z')
PROPERTY = 'properties/531336422'
MEASUREMENT = 'G-DM41FJYWX0'
DOMAIN = 'scm-news.ru'
API = 'https://analyticsadmin.googleapis.com/v1beta/'
MAX_RESPONSE = 1024 * 1024
MAX_PAGES = 10
PAGE_SIZE = 100
STREAM_FIELDS = 'dataStreams(name,webStreamData(measurementId,defaultUri)),nextPageToken'
ACCOUNT_FIELDS = 'accountSummaries(propertySummaries(property,canEdit)),nextPageToken'

# These identifiers are public metadata, not credentials. Authorization must
# come from the Cloud provider's OIDC conditions and service-account binding.
PROVIDER = ('projects/321281212756/locations/global/workloadIdentityPools/'
            'scm-ga4-github/providers/scm-ga4-github')
SERVICE_ACCOUNT = ('github-ga4-automation@my-portfolio-analytics-d36ff.'
                   'iam.gserviceaccount.com')
TOKEN = re.compile(r'[A-Za-z0-9._~+/=-]{8,8192}\Z')
STREAM_NAME = re.compile(re.escape(PROPERTY) + r'/dataStreams/[1-9][0-9]{0,19}\Z')


class ProbeError(Exception):
    """A fixed classification that never includes credentials or response data."""

    def __init__(self, code, stage):
        super().__init__(code)
        self.code = code
        self.stage = stage


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check_config(env, *, branch_probe=False):
    repository = env.get('GITHUB_REPOSITORY', '')
    if not isinstance(repository, str) or not REPO_PATTERN.fullmatch(repository):
        raise ProbeError('context_rejected', 'config')
    # Derive the branch and workflow names instead of duplicating mutable
    # repository names; immutable repository and owner IDs remain required.
    ref = (BRANCH_PREFIX + repository.split('/', 1)[1].lower()
           if branch_probe else 'refs/heads/main')
    workflow = BRANCH_WORKFLOW if branch_probe else MAIN_WORKFLOW
    expected = {
        'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REF': ref,
        'GITHUB_REPOSITORY_ID': REPOSITORY_ID,
        'GITHUB_REPOSITORY_OWNER_ID': OWNER_ID,
        'GITHUB_WORKFLOW_REF': repository + '/' + workflow + '@' + ref,
    }
    if any(env.get(name) != value for name, value in expected.items()):
        raise ProbeError('context_rejected', 'config')
    if not branch_probe and env.get('GITHUB_REF_PROTECTED') != 'true':
        raise ProbeError('context_rejected', 'config')
    if branch_probe:
        # Cloud must also enforce both signed claims against the same pinned
        # commit. This local check prevents checking out a different revision.
        sha = env.get('GITHUB_SHA', '')
        if not re.fullmatch(r'[0-9a-f]{40}', sha) or env.get('GITHUB_WORKFLOW_SHA') != sha:
            raise ProbeError('context_rejected', 'config')


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key] = value
    return result


def _read_json(stage, token, page_token='', *, opener=None):
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        raise ProbeError('invalid_token', stage)
    if stage == 'property':
        path, params = PROPERTY, {'fields': 'name'}
    elif stage == 'streams':
        path = PROPERTY + '/dataStreams'
        params = {'pageSize': PAGE_SIZE, 'fields': STREAM_FIELDS}
        if page_token:
            params['pageToken'] = page_token
    elif stage == 'permissions':
        path = 'accountSummaries'
        params = {'pageSize': PAGE_SIZE, 'fields': ACCOUNT_FIELDS}
        if page_token:
            params['pageToken'] = page_token
    else:
        raise ProbeError('invalid_stage', 'config')
    url = API + path + '?' + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, method='GET', headers={
        'Authorization': 'Bearer ' + token,
        'Accept': 'application/json',
    })
    try:
        open_request = opener or urllib.request.build_opener(NoRedirect).open
        with open_request(request, timeout=20) as response:
            raw = response.read(MAX_RESPONSE + 1)
    except urllib.error.HTTPError as error:
        code = {401: 'unauthorized', 403: 'forbidden_or_api_disabled',
                404: 'not_found_or_hidden', 429: 'rate_limited'}.get(error.code, 'http_error')
        error.close()
        raise ProbeError(code, stage) from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise ProbeError('network_error', stage) from None
    if not isinstance(raw, bytes) or len(raw) > MAX_RESPONSE:
        raise ProbeError('invalid_response', stage)
    try:
        data = json.loads(raw, object_pairs_hook=_unique_object)
    except (ValueError, UnicodeError, RecursionError):
        raise ProbeError('invalid_response', stage) from None
    if not isinstance(data, dict):
        raise ProbeError('invalid_response', stage)
    return data


def _matches_domain(uri):
    if (not isinstance(uri, str) or len(uri) > 2048
            or any(ord(char) < 32 or ord(char) == 127 for char in uri)):
        return False
    try:
        parsed = urllib.parse.urlsplit(uri)
        return (parsed.scheme in ('http', 'https') and parsed.hostname == DOMAIN
                and parsed.username is None and parsed.password is None
                and parsed.port in (None, 80, 443) and parsed.path in ('', '/')
                and not parsed.query and not parsed.fragment)
    except ValueError:
        return False


def _confirm_editor(token, *, opener=None):
    """Require GA4's canEdit flag for the exact target, without printing data."""
    page_token = ''
    seen_pages = set()
    matches = []
    for _ in range(MAX_PAGES):
        data = _read_json('permissions', token, page_token, opener=opener)
        accounts = data.get('accountSummaries', [])
        next_page = data.get('nextPageToken', '')
        if (not isinstance(accounts, list) or len(accounts) > PAGE_SIZE
                or not isinstance(next_page, str) or len(next_page) > 4096
                or any(ord(char) < 32 or ord(char) == 127 for char in next_page)):
            raise ProbeError('invalid_response', 'permissions')
        for account in accounts:
            if not isinstance(account, dict):
                raise ProbeError('invalid_response', 'permissions')
            properties = account.get('propertySummaries', [])
            if not isinstance(properties, list) or len(properties) > 200:
                raise ProbeError('invalid_response', 'permissions')
            for item in properties:
                if not isinstance(item, dict) or not isinstance(item.get('property'), str):
                    raise ProbeError('invalid_response', 'permissions')
                if item['property'] == PROPERTY:
                    can_edit = item.get('canEdit', False)
                    if type(can_edit) is not bool:
                        raise ProbeError('invalid_response', 'permissions')
                    matches.append(can_edit)
        if not next_page:
            break
        if next_page in seen_pages:
            raise ProbeError('pagination_error', 'permissions')
        seen_pages.add(next_page)
        page_token = next_page
    else:
        raise ProbeError('pagination_error', 'permissions')
    if len(matches) != 1:
        raise ProbeError('permission_not_confirmed', 'permissions')
    if not matches[0]:
        raise ProbeError('editor_required', 'permissions')


def verify(token, *, opener=None, include_stream=False):
    """GET only; optionally return the verified stream for a targeted operation."""
    prop = _read_json('property', token, opener=opener)
    if prop.get('name') != PROPERTY:
        raise ProbeError('property_mismatch', 'property')

    page_token = ''
    seen_pages = set()
    seen_streams = set()
    matches = 0
    matched_stream = ''
    for _ in range(MAX_PAGES):
        data = _read_json('streams', token, page_token, opener=opener)
        streams = data.get('dataStreams', [])
        next_page = data.get('nextPageToken', '')
        if (not isinstance(streams, list) or len(streams) > PAGE_SIZE
                or not isinstance(next_page, str) or len(next_page) > 4096
                or any(ord(char) < 32 or ord(char) == 127 for char in next_page)):
            raise ProbeError('invalid_response', 'streams')
        for stream in streams:
            if not isinstance(stream, dict):
                raise ProbeError('invalid_response', 'streams')
            name = stream.get('name')
            if not isinstance(name, str) or not STREAM_NAME.fullmatch(name) or name in seen_streams:
                raise ProbeError('invalid_response', 'streams')
            seen_streams.add(name)
            web = stream.get('webStreamData', {})
            if not isinstance(web, dict):
                raise ProbeError('invalid_response', 'streams')
            if web.get('measurementId') == MEASUREMENT:
                if not _matches_domain(web.get('defaultUri')):
                    raise ProbeError('stream_mismatch', 'streams')
                matches += 1
                matched_stream = name
        if not next_page:
            break
        if next_page in seen_pages:
            raise ProbeError('pagination_error', 'streams')
        seen_pages.add(next_page)
        page_token = next_page
    else:
        raise ProbeError('pagination_error', 'streams')
    if matches != 1:
        raise ProbeError('stream_mismatch', 'streams')
    _confirm_editor(token, opener=opener)
    return matched_stream if include_stream else True


def main(argv=None, env=None):
    argv = sys.argv[1:] if argv is None else argv
    env = os.environ if env is None else env
    if argv not in ([], ['--check-config'], ['--branch-probe'], ['--check-branch-config']):
        print('::error title=GA4 WIF check::invalid_arguments; ga4_writes=0', file=sys.stderr)
        return 1
    branch_probe = argv in (['--branch-probe'], ['--check-branch-config'])
    try:
        check_config(env, branch_probe=branch_probe)
        if argv in (['--check-config'], ['--check-branch-config']):
            print('::notice title=GA4 WIF configuration::context_ok; google_requests=0')
            return 0
        token = env.pop('GA4_WIF_ACCESS_TOKEN', '')
        verify(token)
        print('::notice title=GA4 WIF readiness::property_confirmed=true; '
              'stream_confirmed=true; editing_allowed_reported=true; ga4_writes=0')
        return 0
    except ProbeError as error:
        print('::error title=GA4 WIF read-only check::stage=' + error.stage
              + '; status=' + error.code + '; ga4_writes=0', file=sys.stderr)
        return 1
    except Exception:
        print('::error title=GA4 WIF read-only check::status=internal_failure; '
              'ga4_writes=0', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
