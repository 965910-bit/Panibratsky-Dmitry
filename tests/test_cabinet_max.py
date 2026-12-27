"""Кабинет MAX: дашборд, канбан PRO (DnD/приоритеты/сроки), модерация
(очереди/поиск/bulk), облачные подписчики и заявки, облачный бэкап.
Плюс PWA-слой: установка кабинета на телефон (manifest + service worker)."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class CabinetMaxTests(unittest.TestCase):
    def test_dashboard_tab_and_script(self):
        page = (ROOT / 'cabinet.html').read_text(encoding='utf-8')
        # tab id is "home": the root container already owns id="dashboard"
        self.assertIn('data-tab="home"', page)
        self.assertIn('id="home"', page)
        self.assertEqual(page.count('id="dashboard"'), 1)  # no duplicates
        self.assertIn('js/cabinet-dashboard.js', page)
        self.assertIn('id="dashViews"', page)
        self.assertIn('id="dashRss"', page)
        self.assertIn('id="dashCloud"', page)

    def test_dashboard_is_defensive(self):
        dash = (ROOT / 'js' / 'cabinet-dashboard.js').read_text(encoding='utf-8')
        self.assertIn('/api/pv/stats', dash)
        self.assertIn('/api/rss', dash)
        self.assertIn('временно недоступны', dash)   # friendly fallbacks (netMessage)
        self.assertIn('fetchJson', dash)             #10s timeouts, no eternal loading
        self.assertIn('ensureAuth', dash)             # cloud counts only after login

    def test_kanban_max_features(self):
        cab = (ROOT / 'cabinet.html').read_text(encoding='utf-8')
        for marker in ('id="kanbanSearch"', 'id="kanbanPriFilter"', 'id="kanbanOverdue"',
                       'id="kanbanPriority"', 'id="kanbanDue"', 'id="kanbanProgress"'):
            self.assertIn(marker, cab)
        js = (ROOT / 'js' / 'cabinet-community.js').read_text(encoding='utf-8')
        self.assertIn('draggable', js)                # drag & drop
        self.assertIn('wireDnD', js)
        self.assertIn('kanban.update', js)            # inline card editor
        self.assertIn('openCardEditor', js)
        self.assertIn('isOverdue', js)
        self.assertIn('boardFilter', js)              # search/priority/overdue filters
        self.assertIn("setTabBadge('kanban'", js)

    def test_moderation_max_features(self):
        cab = (ROOT / 'cabinet.html').read_text(encoding='utf-8')
        for marker in ('data-queue="pending"', 'data-queue="published"', 'data-queue="rejected"',
                       'id="modSearch"', 'id="modApproveAll"', 'id="modRefresh"'):
            self.assertIn(marker, cab)
        js = (ROOT / 'js' / 'cabinet-community.js').read_text(encoding='utf-8')
        self.assertIn('moderation.bulk', js)          # approve-all
        self.assertIn('moderation.remove', js)        # spam cleanup
        self.assertIn('refreshModeration', js)
        self.assertIn('В очередь', js)                # un-publish / restore
        self.assertIn("setTabBadge('moderation'", js)

    def test_cloud_subscribers_and_leads(self):
        page = (ROOT / 'cabinet.html').read_text(encoding='utf-8')
        for marker in ('subsCloudAdd', 'subsCloudList', 'leadsCloudAdd', 'leadsCloudList',
                       'exportCloudBtn', 'js/cabinet-cloud.js'):
            self.assertIn(marker, page)
        store = (ROOT / 'js' / 'scm-store.js').read_text(encoding='utf-8')
        self.assertIn('subscribers: subscribers', store)
        self.assertIn('leads: leadsStore', store)
        self.assertIn('update: async function', store)   # kanban card editor backend
        self.assertIn('normPriority', store)

    def test_schema_has_max_columns_and_tables(self):
        schema = (ROOT / 'supabase' / 'schema.sql').read_text(encoding='utf-8')
        self.assertIn('priority text not null default', schema)
        self.assertIn('due date', schema)
        self.assertIn('create table if not exists subscribers', schema)
        self.assertIn('create table if not exists leads', schema)
        self.assertIn('subscribers_public_insert', schema)

    def test_scripts_cache_busted_v2(self):
        page = (ROOT / 'cabinet.html').read_text(encoding='utf-8')
        for src in ('js/scm-supabase-config.js', 'js/cabinet-hh.js',
                    'js/cabinet-community.js', 'js/cabinet-cloud.js'):
            self.assertIn(src + '?v=20261222', page)
        # scm-store / cabinet-dashboard carry the owner-token change: newer version
        self.assertIn('js/scm-store.js?v=20261228b', page)
        self.assertIn('js/cabinet-dashboard.js?v=20261228c', page)
        self.assertIn('js/cabinet-reviews.js?v=20261228b', page)

    def test_network_never_hangs_forever(self):
        """Вечная «Загрузка…» = дефект: таймаут10с + «Повторить» + резерв конфига."""
        page = (ROOT / 'cabinet.html').read_text(encoding='utf-8')
        # inline fallback config (anon key is publishable) — works even when
        # the config file request is blocked by VPN/adblock
        self.assertIn('window.SCM_SUPABASE = window.SCM_SUPABASE ||', page)
        for f in ('js/cabinet-dashboard.js', 'js/cabinet-hh.js'):
            src = (ROOT / f).read_text(encoding='utf-8')
            self.assertIn('AbortController', src)
            self.assertIn('10000', src)            #10s timeout
            self.assertIn('retry-btn', src)
            self.assertIn('Повторить', src)
        dash = (ROOT / 'js' / 'cabinet-dashboard.js').read_text(encoding='utf-8')
        self.assertIn('Файл конфигурации Supabase не загрузился', dash)

    def test_clickability_and_hh_dashboards(self):
        page = (ROOT / 'cabinet.html').read_text(encoding='utf-8')
        for marker in ('id="dashClicks"', 'id="dashHhIndustries"', 'id="dashHhHistory"',
                       'id="dashHhSkills"', 'js/cabinet-hh.js'):
            self.assertIn(marker, page)
        dash = (ROOT / 'js' / 'cabinet-dashboard.js').read_text(encoding='utf-8')
        self.assertIn('renderClicks', dash)
        self.assertIn('data.clicks', dash)
        hh = (ROOT / 'js' / 'cabinet-hh.js').read_text(encoding='utf-8')
        self.assertIn('data/hh_warehouse.json', hh)
        self.assertIn('data/hh_transport.json', hh)
        self.assertIn('data/hh_history.json', hh)
        # research/ is not deployed to Pages — the cabinet reads the data/ copy
        self.assertIn('data/hh_skills_snapshot.json', hh)
        self.assertNotIn('research/hh_skills_snapshot.json?_', hh)
        self.assertIn('top_key_skills', hh)

    def test_responsive_phone_and_pc(self):
        page = (ROOT / 'cabinet.html').read_text(encoding='utf-8')
        self.assertIn('name="viewport"', page)
        self.assertIn('@media (max-width: 768px)', page)
        # tab strip scrolls horizontally on phones; kanban stacks vertically
        self.assertIn('overflow-x: auto', page)
        self.assertIn('.kanban-board { flex-direction: column; }', page)
        self.assertIn('@media (min-width: 1200px)', page)  # desktop grid
        self.assertIn('data-label', (ROOT / 'js' / 'cabinet-cloud.js').read_text(encoding='utf-8'))

    def test_neon_dashboard_wow_pack(self):
        page = (ROOT / 'cabinet.html').read_text(encoding='utf-8')
        for marker in ('id="paletteOverlay"', 'id="paletteInput"', 'id="toastBox"',
                       'id="dashAttention"', 'id="dashInsights"', 'id="dashCharts"',
                       'id="dashGuardian"', 'id="dashRefresh"', 'id="dashUpdated"',
                       'id="dashIdeas"',
                       'js/cabinet-palette.js', 'js/cabinet-guardian.js',
                       'live-dot', 'dashCatChart', 'dashHourChart', 'dashClickBars'):
            self.assertIn(marker, page)
        dash = (ROOT / 'js' / 'cabinet-dashboard.js').read_text(encoding='utf-8')
        self.assertIn('countUp', dash)                 # rolling numbers
        self.assertIn('forecastNext7', dash)           # regression forecast
        self.assertIn('deltaBadge', dash)              # period deltas ▲▼
        self.assertIn('renderInsights', dash)          # auto-insights
        self.assertIn('60000', dash)                   # live refresh each60s
        self.assertIn('lastStats', dash)               # keep last-good data
        self.assertIn('downloadStatsCsv', dash)
        self.assertIn('renderIdeas', dash)          # content-factory ideas (П3)
        self.assertIn('hh_history', dash)
        palette = (ROOT / 'js' / 'cabinet-palette.js').read_text(encoding='utf-8')
        self.assertIn('ctrlKey', palette)
        self.assertIn('COMMANDS', palette)
        self.assertIn('ArrowDown', palette)
        guardian = (ROOT / 'js' / 'cabinet-guardian.js').read_text(encoding='utf-8')
        self.assertIn('api.github.com', guardian)
        self.assertIn('sitemap.xml', guardian)
        self.assertIn('reloadGuardian', guardian)

    def test_never_silent_empty_kept(self):
        js = (ROOT / 'js' / 'cabinet-community.js').read_text(encoding='utf-8')
        self.assertIn('Компоненты кабинета не загрузились', js)
        self.assertIn('Ctrl+F5', js)
        self.assertIn('Загрузка доски', js)

    def test_pwa_install_layer(self):
        """Полный кабинет устанавливается на телефон (manifest + worker)."""
        page = (ROOT / 'cabinet.html').read_text(encoding='utf-8')
        self.assertIn('<meta name="robots" content="noindex, nofollow">', page)
        self.assertIn('<link rel="manifest" href="cabinet-manifest.json">', page)
        self.assertIn('apple-touch-icon', page)
        self.assertIn('pwaInstallBtn', page)
        self.assertIn("navigator.serviceWorker.register('cabinet-sw.js', { scope: '/cabinet.html' })", page)
        self.assertIn('beforeinstallprompt', page)
        manifest = json.loads((ROOT / 'cabinet-manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['start_url'], '/cabinet.html')
        self.assertEqual(manifest['display'], 'standalone')
        sizes = {icon['sizes'] for icon in manifest['icons']}
        self.assertIn('192x192', sizes)
        self.assertIn('512x512', sizes)
        sw = (ROOT / 'cabinet-sw.js').read_text(encoding='utf-8')
        self.assertIn("if (request.method !== 'GET') return;", sw)
        self.assertIn('const response = await fetch(request)', sw)
        tomb = (ROOT / 'sw.js').read_text(encoding='utf-8')
        self.assertIn('unregister', tomb)
        self.assertNotIn('respondWith', tomb)


if __name__ == '__main__':
    unittest.main()
