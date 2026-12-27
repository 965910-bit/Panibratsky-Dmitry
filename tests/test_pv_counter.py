"""Свой счётчик посещаемости: провижининг, worker, beacon, деплой-workflow."""
import contextlib
import io
import pathlib
import re
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import pv_counter_provision as pv


class ProvisionTests(unittest.TestCase):
    def test_zone_and_db_and_schema_flow(self):
        calls = []

        def fake_call(token, path, method='GET', body=None):
            calls.append((method, path, body))
            if path.startswith('/zones'):
                return [{'id': 'a' * 32,
                         'name': 'scm-news.ru', 'status': 'active'}]
            if path.endswith('/d1/database') and method == 'GET':
                return []
            if path.endswith('/d1/database') and method == 'POST':
                return {'name': pv.NAME, 'uuid': '11111111-2222-3333-4444-555555555555'}
            if path.endswith('/query'):
                return [{'success': True}]
            raise AssertionError(path)

        self.assertEqual(pv.ensure_zone('t', call=fake_call), 'a' * 32)
        uuid, state = pv.ensure_db('a' * 32, 't', call=fake_call)
        self.assertEqual(state, 'created')
        self.assertEqual(pv.apply_schema('a' * 32, uuid, 't', call=fake_call), 'schema_ok')
        self.assertTrue(any('query' in path for _, path, _ in calls))

    def test_existing_database_is_reused(self):
        def fake_call(token, path, method='GET', body=None):
            if path.endswith('/d1/database') and method == 'GET':
                return [{'name': pv.NAME, 'uuid': 'ffffffff-0000-0000-0000-000000000000'}]
            raise AssertionError(path)

        uuid, state = pv.ensure_db('a' * 32, 't', call=fake_call)
        self.assertEqual(state, 'reused')
        self.assertTrue(pv.UUID_RE.fullmatch(uuid))

    def test_inactive_zone_fails_closed(self):
        def fake_call(token, path, method='GET', body=None):
            return []
        with self.assertRaises(pv.PvError):
            pv.ensure_zone('t', call=fake_call)

    def test_patch_config_replaces_placeholder_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = pathlib.Path(tmp) / 'wrangler.toml'
            config.write_text('database_id = "%s"\n' % pv.PLACEHOLDER, encoding='utf-8')
            uuid = '11111111-2222-3333-4444-555555555555'
            self.assertEqual(pv.patch_config(uuid, path=str(config)), 'config_patched')
            text = config.read_text(encoding='utf-8')
            self.assertIn(uuid, text)
            self.assertNotIn(pv.PLACEHOLDER, text)
            # Re-run keeps the already written id.
            self.assertEqual(pv.patch_config(uuid, path=str(config)), 'config_patched')

    def test_main_accepts_legacy_global_key(self):
        original_api, original_legacy = pv.api, pv._LEGACY
        def blocked(*_args, **_kwargs):
            raise pv.PvError('provider_unreachable')
        pv.api = blocked
        try:
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()) as stderr:
                code = pv.main([], {'CLOUDFLARE_ACCOUNT_ID': 'a' * 32,
                                    'CLOUDFLARE_API_EMAIL': 'x@y.ru',
                                    'CLOUDFLARE_API_KEY': 'global-key'})
        finally:
            pv.api, pv._LEGACY = original_api, original_legacy
        # не missing_account_or_token: легаси-ключ принят, упали уже в zone-шаге
        self.assertEqual(code, 1)
        self.assertIn('provider_unreachable', stderr.getvalue())
        self.assertNotIn('missing_account', stderr.getvalue())

    def test_main_requires_credentials(self):
        self.assertEqual(pv.main([], {'CLOUDFLARE_ACCOUNT_ID': '', 'CLOUDFLARE_API_TOKEN': ''}), 1)


class WorkerFileTests(unittest.TestCase):
    def setUp(self):
        self.worker = (ROOT / 'worker' / 'index.js').read_text(encoding='utf-8')
        self.config = (ROOT / 'worker' / 'wrangler.toml').read_text(encoding='utf-8')

    def test_beacon_and_endpoints(self):
        self.assertIn("'/api/pv.js'", self.worker)
        self.assertIn("'/api/pv/stats'", self.worker)
        self.assertIn('pv_daily', self.worker)
        self.assertIn('ON CONFLICT (day, hour, path)', self.worker)
        self.assertIn('Europe/Moscow', self.worker)

    def test_privacy_pins(self):
        for forbidden in ('localStorage', 'sessionStorage', 'document.cookie',
                          'cf.connecting_ip', 'request.headers.get(\'cookie\')'):
            self.assertNotIn(forbidden, self.worker, forbidden)
        # Beacon sends only the path and an optional cross-site referrer origin.
        self.assertIn('payload = { p: location.pathname }', self.worker)
        # idea: счётчик по категориям - server-side, no client change
        self.assertIn('function catOf(path)', self.worker)
        self.assertIn('byCategory', self.worker)
        self.assertIn("COALESCE(cat, 'portfolio')", self.worker)
        provision = (ROOT / 'scripts' / 'pv_counter_provision.py').read_text(encoding='utf-8')
        self.assertIn('ADD COLUMN cat TEXT', provision)
        self.assertIn('CAT_BACKFILL', provision)

    def test_click_goals_first_party_pipeline(self):
        """Кликабельность: фиксированные цели → pv_events → stats → кабинет."""
        provision = (ROOT / 'scripts' / 'pv_counter_provision.py').read_text(encoding='utf-8')
        self.assertIn('CREATE TABLE IF NOT EXISTS pv_events', provision)
        self.assertIn('EVENTS_SCHEMA', provision)
        self.assertIn('PRIMARY KEY (day, path, ev)', provision)
        # worker: event upsert + graceful degradation when table is missing
        self.assertIn('INSERT INTO pv_events', self.worker)
        self.assertIn("payload.e", self.worker)
        self.assertIn('clicksByPath', self.worker)
        self.assertIn('degrade to empty click stats', self.worker)
        # visitor-events mirrors goals same-origin with DNT/GPC guard
        ve = (ROOT / 'js' / 'visitor-events.js').read_text(encoding='utf-8')
        self.assertIn("'/api/pv'", ve)
        self.assertIn('doNotTrack', ve)
        self.assertIn("e: name", ve)

    def test_bot_filter_and_injection(self):
        self.assertRegex(self.worker, r'const BOT_RE = /bot\|crawl')
        self.assertIn("html.replace('</head>', '<script src=\"/api/pv.js\" defer></script></head>')",
                      self.worker)

    def test_wrangler_config_is_d1_bound_route_free(self):
        # Маршрут вешает provision --attach-route под global key: оба
        # routes-endpoint wrangler дают403 для токена.
        self.assertNotIn('routes =', self.config)
        self.assertIn(pv.ROUTE, (ROOT / 'scripts' / 'pv_counter_provision.py').read_text(encoding='utf-8'))
        self.assertIn('database_name = "scm-pv"', self.config)
        self.assertIn(pv.PLACEHOLDER, self.config)
        self.assertIn(pv.ROUTE, (ROOT / 'scripts' / 'pv_counter_provision.py').read_text(encoding='utf-8'))
        self.assertEqual(pv.ROUTE, 'scm-news.ru/*')

    def test_route_attach_flow(self):
        calls = []
        def fake_call(token, path, method='GET', body=None):
            calls.append((method, path, body))
            if method == 'GET':
                return []
            return {'pattern': pv.ROUTE, 'script': pv.NAME, 'id': 'r1'}
        self.assertEqual(pv.ensure_route('a' * 32, 't', call=fake_call), 'route_created')
        self.assertTrue(any(m == 'POST' and '/workers/routes' in p for m, p, _ in calls))
        def fake_existing(token, path, method='GET', body=None):
            return [{'pattern': pv.ROUTE, 'script': pv.NAME}]
        self.assertEqual(pv.ensure_route('a' * 32, 't', call=fake_existing), 'route_exists')
        def fake_taken(token, path, method='GET', body=None):
            return [{'pattern': pv.ROUTE, 'script': 'other'}]
        with self.assertRaises(pv.PvError):
            pv.ensure_route('a' * 32, 't', call=fake_taken)


class WorkflowTests(unittest.TestCase):
    def test_deploy_workflow_is_pinned_and_uses_existing_secrets(self):
        workflow = (ROOT / '.github' / 'workflows' / 'worker-deploy.yml').read_text(encoding='utf-8')
        for required in ('secrets.CLOUDFLARE_API_TOKEN', 'secrets.CLOUDFLARE_ACCOUNT_ID',
                         'wrangler@4.173.1', 'scripts/pv_counter_provision.py',
                         'WRANGLER_SEND_METRICS', '--attach-route',
                         'api/pv/stats'):
            self.assertIn(required, workflow, required)
        uses = re.findall(r'uses:\s*(\S+)', workflow)
        self.assertTrue(uses)
        for action in uses:
            self.assertRegex(action, r'^actions/[a-z-]+@[0-9a-f]{40}$', action)


class CabinetBlockTests(unittest.TestCase):
    def test_cabinet_reads_own_counter_stats(self):
        page = (ROOT / 'kabinet-demo' / 'index.html').read_text(encoding='utf-8')
        self.assertIn("/api/pv/stats", page)
        self.assertIn('Своя посещаемость', page)


if __name__ == '__main__':
    unittest.main()


class PrivateStatsTests(unittest.TestCase):
    """/api/pv/stats is owner-only: Worker checks the Supabase session."""

    def setUp(self):
        self.worker = (ROOT / 'worker' / 'index.js').read_text(encoding='utf-8')
        self.dash = (ROOT / 'js' / 'cabinet-dashboard.js').read_text(encoding='utf-8')
        self.store = (ROOT / 'js' / 'scm-store.js').read_text(encoding='utf-8')
        self.toml = (ROOT / 'worker' / 'wrangler.toml').read_text(encoding='utf-8')

    def test_worker_rejects_anonymous_stats(self):
        self.assertIn('async function isOwnerSession(request, env)', self.worker)
        self.assertIn('/auth/v1/user', self.worker)
        self.assertIn("handleStats(request, env)", self.worker)
        self.assertIn("json({ ok: false, error: 'unauthorized' }, 401", self.worker)
        # the gate must run before any D1 read
        gate = self.worker.index('if (!(await isOwnerSession(request, env)))')
        read = self.worker.index('env.DB.batch', self.worker.index('async function handleStats'))
        self.assertLess(gate, read)

    def test_worker_has_public_supabase_config_only(self):
        self.assertIn('[vars]', self.toml)
        self.assertIn('SUPABASE_URL', self.toml)
        self.assertIn('SUPABASE_ANON_KEY', self.toml)
        self.assertNotIn('service_role', self.toml.lower())

    def test_cabinet_sends_session_token(self):
        self.assertIn('SCMStore.getAccessToken', self.dash)
        self.assertIn("authorization: 'Bearer ' + token", self.dash)
        self.assertIn('getAccessToken: async function', self.store)

    def test_server_checks_expect_401(self):
        mon = (ROOT / '.github' / 'workflows' / 'site-monitor.yml').read_text(encoding='utf-8')
        self.assertIn('"$st" != "401"', mon)
        self.assertNotIn('"ok":true', mon)
