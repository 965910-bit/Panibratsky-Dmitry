"""Offline checks for the SCM Search Console application and its public documents."""
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
PAGES = (
    'scm-search-console.html',
    'scm-search-console-privacy.html',
    'scm-search-console-terms.html',
)


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = []
        self.links = []
        self.meta = []
        self.canonicals = []
        self.headings = []
        self.forbidden_elements = []
        self.text = []
        self.html_lang = None

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == 'html':
            self.html_lang = attrs.get('lang')
        if attrs.get('id'):
            self.ids.append(attrs['id'])
        if tag in ('a', 'link') and attrs.get('href'):
            self.links.append(attrs['href'])
        if attrs.get('src'):
            self.links.append(attrs['src'])
        if tag == 'meta':
            self.meta.append(attrs)
        if tag == 'link' and 'canonical' in (attrs.get('rel') or '').lower().split():
            self.canonicals.append(attrs.get('href'))
        if re.fullmatch(r'h[1-6]', tag):
            self.headings.append(tag)
        # JSON-LD is inert metadata (type=application/ld+json); CSP script-src 'none' still applies.
        if tag == 'script' and (attrs.get('type') or '').lower() == 'application/ld+json':
            return
        if tag in {'script', 'iframe', 'form'}:
            self.forbidden_elements.append(tag)

    def handle_data(self, data):
        self.text.append(data)


def read_page(name):
    parser = Page()
    parser.feed((ROOT / name).read_text(encoding='utf-8'))
    parser.close()
    return parser


class SearchConsolePublicPagesTests(unittest.TestCase):
    def test_published_metadata_and_no_draft_placeholders(self):
        for name in PAGES:
            with self.subTest(page=name):
                page = read_page(name)
                text = (ROOT / name).read_text(encoding='utf-8').lower()
                self.assertEqual(page.html_lang, 'ru')
                self.assertEqual(page.headings.count('h1'), 1)
                self.assertIn('main', page.ids)
                self.assertEqual(len(page.ids), len(set(page.ids)), 'duplicate id')
                self.assertEqual(page.canonicals, ['https://scm-news.ru/' + name])
                self.assertTrue(any(m.get('name') == 'viewport' for m in page.meta))
                self.assertTrue(any(m.get('name') == 'description' and m.get('content') for m in page.meta))
                self.assertTrue(any(m.get('name') == 'robots' and
                                    m.get('content', '').startswith('index, follow') for m in page.meta))
                self.assertNotIn('черновик', text)
                self.assertNotIn('должны быть подтверждены до публикации', text)
                self.assertEqual(page.forbidden_elements, [])
                self.assertTrue(any(m.get('http-equiv', '').lower() == 'content-security-policy' and
                                    "script-src 'none'" in m.get('content', '') for m in page.meta))

    def test_all_local_assets_and_fragments_exist(self):
        for name in PAGES:
            page = read_page(name)
            for link in page.links:
                with self.subTest(page=name, link=link):
                    parts = urlsplit(link)
                    if parts.scheme or parts.netloc:
                        self.assertIn(parts.scheme, ('https', 'mailto'))
                        continue
                    target = ROOT / (unquote(parts.path) if parts.path else name)
                    self.assertTrue(target.is_file(), f'missing local target: {link}')
                    if parts.fragment:
                        self.assertIn(unquote(parts.fragment), read_page(target.name).ids)

    def test_app_home_links_to_both_documents_and_describes_usage(self):
        home = read_page(PAGES[0])
        text = ' '.join(home.text).lower()
        for target in PAGES[1:]:
            self.assertIn(target, home.links)
        for phrase in ('google search console', 'scm-news.ru', 'telegram', 'карт'):
            self.assertIn(phrase, text)
        self.assertIn('не гарантируют индексацию', text)

    def test_privacy_discloses_access_storage_and_transfer(self):
        page = read_page(PAGES[1])
        text = ' '.join(page.text).lower()
        for phrase in ('webmasters.readonly', 'webmasters', 'других доступных ресурсов',
                       'поисковые фразы', 'github actions', 'telegram bot api',
                       'сквозным секретным чатом', 'удал', 'сроки хранения', 'limited use'):
            self.assertIn(phrase, text)
        self.assertIn('scm-search-console-terms.html', page.links)
        self.assertIn('mailto:965910@bk.ru', page.links)
        self.assertIn('https://developers.google.com/terms/api-services-user-data-policy', page.links)

    def test_terms_link_to_privacy_and_do_not_promise_indexing(self):
        page = read_page(PAGES[2])
        text = ' '.join(page.text).lower()
        self.assertIn('scm-search-console-privacy.html', page.links)
        self.assertIn('не гарантирует обход, индексацию', text)
        self.assertIn('отдельном включении', text)

    def test_all_public_pages_describe_the_known_google_integrations(self):
        for name in PAGES:
            text = ' '.join(read_page(name).text).lower()
            for service in ('google search console', 'google analytics', 'bigquery', 'tag manager'):
                with self.subTest(page=name, service=service):
                    self.assertIn(service, text)
        home = ' '.join(read_page(PAGES[0]).text).lower()
        self.assertIn('тот же oauth-клиент', home)
        self.assertIn('отдельного сценария и его условий', home)

    def test_privacy_distinguishes_permissions_from_actual_actions(self):
        privacy = read_page(PAGES[1])
        text = ' '.join(privacy.text).lower()
        for phrase in ('analytics.readonly', 'analytics.edit', 'analytics.manage.users',
                       'bigquery.readonly', 'tagmanager.edit.containers',
                       'при соответствующей роли',
                       'проверка доступа пользователей не изменяет их права',
                       'а не для выгрузки строк таблиц',
                       'кроме управления версиями и публикации',
                       'обычные отчёты выбирают настроенный ресурс',
                       'фактически выданные разрешения зависят',
                       'для отдельных зашифрованных снимков и копий',
                       'не применяется ко всем сообщениям'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)
        self.assertIn('github issues', text)

    def test_google_service_terms_remain_conditional(self):
        text = ' '.join(read_page(PAGES[2]).text).lower()
        self.assertIn('отдельные сценарии предусматривают изменение настроек ga4', text)
        self.assertIn('не подтверждает выгрузку содержимого таблиц', text)
        self.assertIn('отдельном включении соответствующего действия', text)

    def test_logo_and_style_are_local_and_bounded(self):
        image = ROOT / 'images/scm-search-console-logo.jpg'
        style = ROOT / 'css/scm-search-console.css'
        self.assertTrue(image.is_file())
        self.assertLess(image.stat().st_size, 100_000)
        self.assertTrue(style.is_file())
        self.assertNotIn('@import', style.read_text(encoding='utf-8').lower())
        for name in PAGES:
            page = read_page(name)
            self.assertIn('images/scm-search-console-logo.jpg', page.links)
            self.assertIn('css/scm-search-console.css', page.links)

    def test_site_home_links_to_the_app_and_its_privacy_policy(self):
        site_home = read_page('index.html')
        self.assertIn(PAGES[0], site_home.links)
        self.assertIn(PAGES[1], site_home.links)
        self.assertIn('scm-search-console-privacy.html', read_page(PAGES[0]).links)


if __name__ == '__main__':
    unittest.main()
