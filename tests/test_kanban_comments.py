"""Канбан (личный) и комментарии с модерацией: контракт файлов и RLS."""
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class SupabaseSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = (ROOT / 'supabase' / 'schema.sql').read_text(encoding='utf-8')

    def test_rls_enabled_for_both_tables(self):
        # comments + kanban_cards + (cabinet MAX) subscribers + leads
        self.assertEqual(self.schema.count('enable row level security'), 4)

    def test_public_can_only_read_published_comments(self):
        self.assertIn('for select\n  using (status = \'published\')', self.schema)

    def test_public_insert_is_pending_and_honeypot_empty(self):
        self.assertIn('with check (status = \'pending\' and website = \'\')', self.schema)

    def test_no_public_update_or_delete_on_comments(self):
        # Update/delete policies exist only for the authenticated owner.
        for line in self.schema.splitlines():
            if 'for update' in line or 'for delete' in line:
                self.assertIn('to authenticated', line)

    def test_kanban_is_authenticated_only(self):
        self.assertIn('on kanban_cards for all to authenticated', self.schema)
        # no anonymous policy mentions kanban_cards
        for line in self.schema.splitlines():
            if 'kanban_cards' in line and 'create policy' in line:
                self.assertIn('to authenticated', line)


class StoreAndWidgetTests(unittest.TestCase):
    def test_config_ships_only_public_anon_credentials(self):
        import base64
        import json
        import re
        config = (ROOT / 'js' / 'scm-supabase-config.js').read_text(encoding='utf-8')
        self.assertIn("url: 'https://", config)
        self.assertIn('.supabase.co', config)
        self.assertNotIn('service_role', config)
        self.assertNotIn('sb_secret', config)
        self.assertNotIn('sb_publishable', config)  # legacy anon JWT is used
        token = re.search(r'eyJ[\w-]+\.eyJ[\w-]+\.[\w-]+', config)
        self.assertIsNotNone(token, 'anon JWT missing')
        payload = token.group(0).split('.')[1]
        payload += '=' * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        self.assertEqual(claims.get('role'), 'anon')
        # the JWT ref must match the configured project URL
        self.assertIn(claims.get('ref'), config)

    def test_store_has_local_fallback_and_owner_auth(self):
        store = (ROOT / 'js' / 'scm-store.js').read_text(encoding='utf-8')
        self.assertIn('localStorage', store)
        self.assertIn('grant_type=password', store)
        self.assertIn('/auth/v1/signup', store)
        self.assertIn('grant_type=refresh_token', store)
        self.assertIn("'pending'", store)
        self.assertNotIn('service_role', store)

    def test_widget_hides_until_configured_and_has_honeypot(self):
        widget = (ROOT / 'js' / 'comments.js').read_text(encoding='utf-8')
        self.assertIn('SCMStore.configured', widget)
        self.assertIn("name: 'website'", widget)
        self.assertIn('после проверки', widget)  # pending, not instant publish
        self.assertIn('scm_comment_last', widget)  # submit throttle

    def test_widget_renders_user_text_safely(self):
        widget = (ROOT / 'js' / 'comments.js').read_text(encoding='utf-8')
        self.assertIn('textContent', widget)
        self.assertNotIn('innerHTML', widget)

    def test_new_js_files_parse(self):
        for name in ('scm-store.js', 'comments.js', 'cabinet-community.js',
                     'scm-supabase-config.js'):
            result = subprocess.run(['node', '--check', str(ROOT / 'js' / name)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, f'{name}: {result.stderr}')


class PageWiringTests(unittest.TestCase):
    def test_blog_mounts_comments_and_loads_scripts(self):
        page = (ROOT / 'blog.html').read_text(encoding='utf-8')
        self.assertIn('id="scm-comments"', page)
        self.assertIn('js/scm-supabase-config.js', page)
        self.assertIn('js/scm-store.js', page)
        self.assertIn('js/comments.js', page)
        # store must appear before the widget (defer execution order)
        self.assertLess(page.index('js/scm-store.js'), page.index('js/comments.js'))

    def test_cabinet_has_kanban_and_moderation_tabs(self):
        page = (ROOT / 'cabinet.html').read_text(encoding='utf-8')
        self.assertIn('data-tab="kanban"', page)
        self.assertIn('data-tab="moderation"', page)
        self.assertIn('id="kanbanBoard"', page)
        self.assertIn('id="moderationList"', page)
        self.assertIn('js/scm-store.js', page)
        self.assertIn('js/cabinet-community.js', page)
        self.assertIn('Создать доступ', (ROOT / 'js' / 'cabinet-community.js').read_text(encoding='utf-8'))

    def test_auto_reply_templates_and_reply_column(self):
        # Идея «авто-ответы»: reply-колонка + шаблоны в модерации.
        schema = (ROOT / 'supabase' / 'schema.sql').read_text(encoding='utf-8')
        self.assertIn('reply text', schema)
        store = (ROOT / 'js' / 'scm-store.js').read_text(encoding='utf-8')
        self.assertIn('replyWith', store)
        self.assertIn('author,body,reply,created_at', store)
        self.assertIn("status: 'published',\n        reply:", store)
        cab = (ROOT / 'js' / 'cabinet-community.js').read_text(encoding='utf-8')
        self.assertIn('REPLY_TEMPLATES', cab)
        self.assertIn('Одобрить с ответом', cab)
        widget = (ROOT / 'js' / 'comments.js').read_text(encoding='utf-8')
        self.assertIn('scm-comment-reply', widget)
        self.assertIn("'Дмитрий Герасимов'", widget)  # owner's own voice, not 'Редакция'

    def test_cabinet_community_scripts_are_cache_busted(self):
        # Устаревший кэш JS = молчаливая смерть доски: версионные URL принуждают к обновлению.
        page = (ROOT / 'cabinet.html').read_text(encoding='utf-8')
        for src in ('js/scm-supabase-config.js', 'js/scm-store.js', 'js/cabinet-community.js'):
            self.assertIn(src + '?v=', page)

    def test_kanban_never_silently_empty(self):
        # Владелец видел пустой бокс: любая ошибка загрузки должна показать инструкцию.
        cab = (ROOT / 'js' / 'cabinet-community.js').read_text(encoding='utf-8')
        self.assertIn('Компоненты кабинета не загрузились', cab)
        self.assertIn('Ctrl+F5', cab)
        self.assertIn('Загрузка доски', cab)          # мгновенный плейсхолдер
        self.assertIn('showBoardMessage', cab)
        self.assertIn('Auth service unreachable', cab)  # ensureAuth не умирает молча
        self.assertIn('Ошибка инициализации кабинета', cab)
        self.assertIn("col.title + ' · ' + countAll", cab)  # счётчики карточек (эталон с фото)
        page = (ROOT / 'cabinet.html').read_text(encoding='utf-8')
        self.assertIn('.kanban-error', page)
        self.assertIn('.kanban-note', page)

    def test_decision_count_everywhere_keeps_no_page_exclusions(self):
        # Решение: счётчик работает на всех страницах — исключений нет.
        worker = (ROOT / 'worker' / 'index.js').read_text(encoding='utf-8')
        for banned in ('inventory-turnover', 'safety-stock', 'reorder-point',
                       'scm-problems', 'career'):
            self.assertNotIn(banned, worker)


if __name__ == '__main__':
    unittest.main()
