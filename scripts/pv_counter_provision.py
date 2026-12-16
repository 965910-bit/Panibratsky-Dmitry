#!/usr/bin/env python3
"""Prepare the first-party PV counter: active zone, dedicated D1 database, schema, config id.

Re-runnable: an existing scm-pv database is reused, the schema uses
CREATE TABLE IF NOT EXISTS, and the wrangler config keeps an already
written id. No retries: a failed write may have partially succeeded and
the operator re-dispatches. Reads never receive the token value.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request

NAME = 'scm-pv'
ZONE = 'scm-news.ru'
ROUTE = 'scm-news.ru/*'
PLACEHOLDER = 'REPLACE-WITH-D1-UUID'
CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'worker', 'wrangler.toml')
SCHEMA = ('CREATE TABLE IF NOT EXISTS pv_daily ('
          'day TEXT NOT NULL, hour INTEGER NOT NULL, path TEXT NOT NULL, '
          'cat TEXT, views INTEGER NOT NULL DEFAULT 0, '
          'PRIMARY KEY (day, hour, path))')
# First-party click goals (fixed enum ids from visitor-events.js): same
# privacy model as pv_daily - day/path/goal only, no PII, no identifiers.
EVENTS_SCHEMA = ('CREATE TABLE IF NOT EXISTS pv_events ('
                 'day TEXT NOT NULL, path TEXT NOT NULL, ev TEXT NOT NULL, '
                 'clicks INTEGER NOT NULL DEFAULT 0, '
                 'PRIMARY KEY (day, path, ev))')
# Existing databases predate the category column; SQLite has no
# ADD COLUMN IF NOT EXISTS, so apply_schema upgrades them explicitly.
CAT_BACKFILL = (
    "UPDATE pv_daily SET cat = CASE "
    "WHEN path LIKE '/scm-%' OR path LIKE '/wiki%' OR path LIKE '/blog%' "
    "THEN 'knowledge' "
    "WHEN path LIKE '/calcul%' OR path LIKE '/calc-%' OR path LIKE '/kontur%' "
    "THEN 'tools' "
    "WHEN path LIKE '/trends%' OR path LIKE '/news%' THEN 'news' "
    "WHEN path LIKE '/cabinet%' OR path LIKE '/kabinet%' THEN 'cabinet' "
    "ELSE 'portfolio' END WHERE cat IS NULL")
UUID_RE = re.compile(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}')
ACCOUNT_RE = re.compile(r'[a-fA-F0-9]{32}')


class PvError(Exception):
    pass


_LEGACY = None  # (email, global_key) - set by main() when both are provided


def api(token, path, method='GET', body=None, *, opener=None):
    if _LEGACY:
        pass  # legacy X-Auth-Email/X-Auth-Key carries its own credentials
    elif not isinstance(token, str) or not token or '\n' in token or '\r' in token:
        raise PvError('invalid_token')
    url = 'https://api.cloudflare.com/client/v4' + path
    payload = json.dumps(body).encode() if body is not None else None
    if _LEGACY:
        auth_headers = {'X-Auth-Email': _LEGACY[0], 'X-Auth-Key': _LEGACY[1]}
    else:
        auth_headers = {'Authorization': 'Bearer ' + token}
    request = urllib.request.Request(url, data=payload, method=method, headers=dict(
        auth_headers, **{'Accept': 'application/json',
                         'Content-Type': 'application/json',
                         'User-Agent': 'SCM-pv-counter/1.0'}))
    open_page = opener or urllib.request.urlopen
    try:
        with open_page(request, timeout=20) as response:
            raw = response.read(1024 * 1024 + 1)
    except urllib.error.HTTPError as error:
        # HTTPError is an URLError subclass - surface the status and CF's
        # error body instead of masking them as unreachable.
        try:
            body = error.read(400).decode('utf-8', 'replace').replace('\n', ' ')
        except Exception:
            body = ''
        raise PvError(f'http_{error.code}:{body[:200]}') from None
    except (urllib.error.URLError, OSError, TimeoutError, ValueError):
        raise PvError('provider_unreachable') from None
    if len(raw) > 1024 * 1024:
        raise PvError('oversized_response')
    try:
        data = json.loads(raw)
    except ValueError:
        raise PvError('invalid_response') from None
    if not isinstance(data, dict) or data.get('success') is not True:
        errors = data.get('errors') if isinstance(data, dict) else None
        detail = ''
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            detail = ':' + str(errors[0].get('code', '')) + ':' + str(errors[0].get('message', ''))[:80]
        raise PvError('provider_rejected' + detail)
    return data.get('result')


def ensure_zone(token, *, call=None):
    """The worker route scm-news.ru/* needs the zone active in this account."""
    if call is None:
        call = api  # dynamic: tests may patch module-level api
    result = call(token, '/zones?name=' + ZONE + '&status=active')
    if not isinstance(result, list) or not result:
        raise PvError('zone_not_active')
    zone = result[0]
    if not isinstance(zone, dict) or zone.get('name') != ZONE or zone.get('status') != 'active':
        raise PvError('zone_not_active')
    if not isinstance(zone.get('id'), str) or not ACCOUNT_RE.fullmatch(zone['id']):
        raise PvError('invalid_response')
    return zone['id']


def ensure_db(account, token, *, call=None):
    if call is None:
        call = api  # dynamic: tests may patch module-level api
    if not isinstance(account, str) or not ACCOUNT_RE.fullmatch(account):
        raise PvError('invalid_configuration')
    result = call(token, '/accounts/' + account + '/d1/database')
    if not isinstance(result, list):
        raise PvError('invalid_response')
    for entry in result:
        if isinstance(entry, dict) and entry.get('name') == NAME:
            uuid = entry.get('uuid')
            if not isinstance(uuid, str) or not UUID_RE.fullmatch(uuid):
                raise PvError('invalid_response')
            return uuid, 'reused'
    created = call(token, '/accounts/' + account + '/d1/database', 'POST', {'name': NAME})
    if not isinstance(created, dict):
        raise PvError('invalid_response')
    uuid = created.get('uuid')
    if created.get('name') != NAME or not isinstance(uuid, str) or not UUID_RE.fullmatch(uuid):
        raise PvError('provider_rejected')
    return uuid, 'created'


def apply_schema(account, uuid, token, *, call=None):
    if call is None:
        call = api  # dynamic: tests may patch module-level api
    path = '/accounts/' + account + '/d1/database/' + uuid + '/query'
    result = call(token, path, 'POST', {'sql': SCHEMA})
    if not isinstance(result, list) or not result:
        raise PvError('invalid_response')
    # Click-goal aggregates (idempotent, same call pattern as SCHEMA).
    events = call(token, path, 'POST', {'sql': EVENTS_SCHEMA})
    if not isinstance(events, list) or not events:
        raise PvError('invalid_response')
    # Upgrade pre-existing tables with the category column (idempotent).
    info = call(token, path, 'POST', {'sql': 'PRAGMA table_info(pv_daily)'})
    cols = set()
    if isinstance(info, list) and info and isinstance(info[0], dict):
        for row in info[0].get('results') or []:
            if isinstance(row, dict) and isinstance(row.get('name'), str):
                cols.add(row['name'])
    if 'cat' not in cols:
        call(token, path, 'POST',
             {'sql': 'ALTER TABLE pv_daily ADD COLUMN cat TEXT'})
        call(token, path, 'POST', {'sql': CAT_BACKFILL})
    return 'schema_ok'


def ensure_route(zone, token, *, call=None):
    """Attach scm-news.ru/* to the script via the ZONE-level routes API.

    Wrangler's account-level /workers/scripts/{name}/routes endpoint needs a
    broader grant than Zone/Workers Routes/Edit, so the route is attached
    here after the script upload instead.
    """
    if call is None:
        call = api  # dynamic: tests may patch module-level api
    if not isinstance(zone, str) or not ACCOUNT_RE.fullmatch(zone):
        raise PvError('invalid_configuration')
    result = call(token, '/zones/' + zone + '/workers/routes')
    if not isinstance(result, list):
        raise PvError('invalid_response')
    for entry in result:
        if isinstance(entry, dict) and entry.get('pattern') == ROUTE:
            if entry.get('script') == NAME:
                return 'route_exists'
            raise PvError('route_taken')
    created = call(token, '/zones/' + zone + '/workers/routes', 'POST',
                   {'pattern': ROUTE, 'script': NAME})
    if not isinstance(created, dict) or created.get('pattern') != ROUTE:
        raise PvError('provider_rejected')
    return 'route_created'


def ensure_route_removed(zone, token):
    """Detach scm-news.ru/* so the site is served directly by GitHub Pages."""
    if not isinstance(zone, str) or not ACCOUNT_RE.fullmatch(zone):
        raise PvError('invalid_configuration')
    result = api(token, '/zones/' + zone + '/workers/routes')
    if not isinstance(result, list):
        raise PvError('invalid_response')
    for entry in result:
        if isinstance(entry, dict) and entry.get('pattern') == ROUTE and entry.get('script') == NAME:
            route_id = entry.get('id')
            if not isinstance(route_id, str) or not route_id:
                raise PvError('invalid_response')
            api(token, '/zones/' + zone + '/workers/routes/' + route_id, 'DELETE')
            return 'route_detached'
    return 'route_absent'


def patch_config(uuid, path=CONFIG):
    if not isinstance(uuid, str) or not UUID_RE.fullmatch(uuid):
        raise PvError('invalid_configuration')
    try:
        with open(path, encoding='utf-8') as handle:
            text = handle.read()
    except OSError:
        raise PvError('config_unavailable') from None
    if PLACEHOLDER in text:
        text = text.replace(PLACEHOLDER, uuid)
    elif uuid not in text:
        raise PvError('config_unavailable')
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(text)
    return 'config_patched'


def main(argv=None, env=None):
    argv = sys.argv[1:] if argv is None else argv
    env = os.environ if env is None else env
    if argv not in ([], ['--attach-route'], ['--detach-route']):
        print('usage: pv_counter_provision.py [--attach-route|--detach-route]', file=sys.stderr)
        return 1
    account = env.get('CLOUDFLARE_ACCOUNT_ID', '')
    token = env.get('CLOUDFLARE_API_TOKEN', '')
    email = env.get('CLOUDFLARE_API_EMAIL', '')
    global_key = env.get('CLOUDFLARE_API_KEY', '')
    global _LEGACY
    _LEGACY = (email, global_key) if email and global_key else None
    if not ACCOUNT_RE.fullmatch(account or '') or not (token or _LEGACY):
        print('::error title=PV counter::missing_account_or_token; nothing_written',
              file=sys.stderr)
        return 1
    # Token identity is not a secret: it lets the operator confirm WHICH
    # token in the dashboard carries the policies we exercise below.
    try:
        ident = api(token, '/user/tokens/verify')
        token_id = ident.get('id') if isinstance(ident, dict) else None
    except PvError:
        token_id = None
    print(f'::notice title=PV counter::token_id={token_id or "unavailable"}')
    step = 'zone'
    try:
        zone = ensure_zone(token)
        if argv == ['--detach-route']:
            step = 'route'
            route_state = ensure_route_removed(zone, token)
            print(f'::notice title=PV counter::zone={zone}; {route_state}')
            return 0
        if argv == ['--attach-route']:
            step = 'route'
            route_state = ensure_route(zone, token)
            print(f'::notice title=PV counter::zone={zone}; {route_state}')
            return 0
        step = 'database'
        uuid, db_state = ensure_db(account, token)
        step = 'schema'
        apply_schema(account, uuid, token)
        step = 'config'
        config_state = patch_config(uuid)
    except PvError as error:
        hint = {
            'zone_not_active': 'add scm-news.ru to Cloudflare and change the NS records first',
            'provider_unreachable': 'Cloudflare API unreachable from the runner',
        }.get(str(error), 'bounded provisioning step failed')
        print(f'::error title=PV counter::step={step}; status={error}; hint={hint}; ga4_writes=0',
              file=sys.stderr)
        return 1
    print(f'::notice title=PV counter::zone={zone}; db={db_state}; {config_state}; '
          f'database_id_recorded')
    return 0


if __name__ == '__main__':
    sys.exit(main())
