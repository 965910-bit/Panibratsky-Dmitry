"""Кабинет MAX → PWA-редактор: вход, указатель материалов с фильтрами,
CRUD новостей в localStorage, установка на телефон (manifest + service worker)."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class CabinetPwaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = (ROOT / 'cabinet.html').read_text(encoding='utf-8')

    def test_head_is_installable_and_private(self):
        self.assertIn('<meta name="robots" content="noindex, nofollow">', self.page)
        self.assertIn('<link rel="manifest" href="cabinet-manifest.json">', self.page)
        self.assertIn('<meta name="theme-color" content="#C22B1E">', self.page)
        self.assertIn('apple-touch-icon', self.page)
        # no third-party requests at all: the PWA must open offline
        self.assertNotIn('fonts.googleapis', self.page)
        self.assertNotIn('fonts.gstatic', self.page)
        self.assertNotIn('https://', self.page)
        self.assertNotIn('http://', self.page)

    def test_login_contract(self):
        for marker in ('id="loginOverlay"', 'id="loginEmail"', 'id="loginPass"',
                       'id="loginBtn"', 'id="loginError"', 'id="logoutBtn"',
                       'redactor@scm-news.ru', 'glavny@scm-news.ru'):
            self.assertIn(marker, self.page)

    def test_list_filters_search_and_counts(self):
        for marker in ('id="artSearch"', 'id="artRubric"', 'id="artList"',
                       'id="artEmpty"', 'id="newArtBtn"', 'data-status="all"',
                       'data-status="published"', 'data-status="draft"',
                       'data-status="urgent"', 'id="cntAll"', 'id="cntPublished"',
                       'id="cntDraft"', 'id="cntUrgent"',
                       'data-act="edit"', 'data-act="toggle"', 'data-act="del"'):
            self.assertIn(marker, self.page)

    def test_editor_crud_and_live_preview(self):
        for marker in ('id="artForm"', 'id="artTitle"', 'id="artRubricSel"',
                       'id="artLead"', 'id="artBody"', 'id="artUrgent"',
                       'id="artStatus"', 'id="saveArtBtn"', 'id="cancelArtBtn"',
                       'id="pvTitle"', 'id="pvBody"', 'id="pvStamp"',
                       'id="formError"', '#/new', '#/edit/'):
            self.assertIn(marker, self.page)
        # delete always confirms; save validates length before writing
        self.assertIn('Удалить материал', self.page)
        self.assertIn('min', self.page)
        self.assertIn('Заголовок — минимум 5 символов', self.page)

    def test_storage_is_local_and_escaped(self):
        self.assertIn("const K_SESSION = 'scmCabinetSession'", self.page)
        self.assertIn("const K_ARTICLES = 'scmCabinetArticles'", self.page)
        self.assertIn('function escapeHtml(', self.page)
        self.assertIn('if (Array.isArray(list)) return list;', self.page)
        self.assertNotIn('eval(', self.page)
        self.assertNotIn('new Function(', self.page)
        # seeded demo data: 7 realistic materials, 4 published
        self.assertIn('function seedArticles()', self.page)
        self.assertIn('Роботизированный склад', self.page)

    def test_pwa_install_path(self):
        self.assertIn("navigator.serviceWorker.register('cabinet-sw.js')", self.page)
        self.assertIn('beforeinstallprompt', self.page)
        self.assertIn('id="installBtn"', self.page)
        manifest = json.loads((ROOT / 'cabinet-manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['start_url'], '/cabinet.html')
        self.assertEqual(manifest['display'], 'standalone')
        sizes = {icon['sizes'] for icon in manifest['icons']}
        self.assertIn('192x192', sizes)
        self.assertIn('512x512', sizes)

    def test_worker_is_network_first_and_tombstone_stays(self):
        sw = (ROOT / 'cabinet-sw.js').read_text(encoding='utf-8')
        self.assertIn("if (request.method !== 'GET') return;", sw)
        self.assertIn('const response = await fetch(request)', sw)
        self.assertIn('cabinet-pwa-', sw)
        # the retiring sw.js must keep purging legacy caches without fetching
        tomb = (ROOT / 'sw.js').read_text(encoding='utf-8')
        self.assertIn('unregister', tomb)
        self.assertNotIn('respondWith', tomb)

    def test_mobile_layout_and_newspaper_style(self):
        self.assertIn('width=device-width', self.page)
        self.assertIn('@media (max-width: 760px)', self.page)
        self.assertIn('#F2EEE6', self.page)   # paper
        self.assertIn('#C22B1E', self.page)   # typographic red
        self.assertIn('::first-letter', self.page)  # буквица в превью


if __name__ == '__main__':
    unittest.main()
