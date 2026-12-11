import base64
import hashlib
import json
import re
import unittest
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from scripts.generate_sitemap import PAGES

ROOT = Path(__file__).resolve().parents[1]


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.ids = []
        self.links = []
        self.canonicals = []
        self.headings = []
        self.images = []
        self.scripts = 0
        self.feed(source)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if 'id' in attrs:
            self.ids.append(attrs['id'])
        if tag == 'a':
            self.links.append(attrs.get('href', ''))
        if tag == 'img':
            self.images.append(attrs)
        if tag == 'link' and 'canonical' in attrs.get('rel', '').lower().split():
            self.canonicals.append(attrs.get('href'))
        if re.fullmatch(r'h[1-6]', tag):
            self.headings.append(tag)
        if tag == 'script' and attrs.get('type', '').lower() != 'application/ld+json':
            self.scripts += 1


class KonturProductTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = (ROOT / 'index.html').read_text(encoding='utf-8')
        cls.source = (ROOT / 'kontur-360.html').read_text(encoding='utf-8')
        cls.page = Page(cls.source)

    def test_home_feature_is_immediately_after_the_book(self):
        book = self.home.index('<section class="book-feature" id="book"')
        product = self.home.index('<section class="kontur-spotlight" id="kontur-360"')
        self.assertEqual(self.home.find('<section', book + 1), product)
        self.assertEqual(self.home.count('id="kontur-360"'), 1)
        spotlight = self.home[product:self.home.index('</section>', product)]
        self.assertIn('href="kontur-360.html"', spotlight)
        self.assertIn('href="mailto:dmitry.gerasimov.2026@yandex.ru?', spotlight)
        self.assertIn('Готовность функций и условия уточняются', spotlight)
        for value in ('скидка съедает маржу', 'выгодное предложение',
                      'сколько стоит поставка', 'рынок, экономику сделки и логистику',
                      'Задачи и отличия'):
            self.assertIn(value, spotlight)

    def test_page_metadata_navigation_and_assets(self):
        self.assertEqual(self.page.canonicals, ['https://scm-news.ru/kontur-360.html'])
        self.assertEqual(self.page.headings.count('h1'), 1)
        self.assertEqual(len(self.page.ids), len(set(self.page.ids)))
        self.assertEqual(self.page.scripts, 0, 'Product page must work without JavaScript')
        schema = re.search(r'<script type="application/ld\+json">(.*?)</script>', self.source, re.S)
        self.assertIsNotNone(schema)
        metadata = json.loads(schema.group(1))
        self.assertEqual((metadata['@type'], metadata['url']),
                         ('WebPage', 'https://scm-news.ru/kontur-360.html'))
        self.assertTrue((ROOT / 'css/kontur-360.css').is_file())
        self.assertIn('href="css/kontur-360.css?v=3"', self.source)
        # The single early style prevents oversized images before the CSS file loads,
        # without permitting arbitrary inline styles in the content-security policy.
        critical = re.search(r'<style>(.*?)</style>', self.source, re.S)
        self.assertIsNotNone(critical)
        self.assertEqual(critical.group(1), 'img{max-width:100%;height:auto}')
        digest = base64.b64encode(hashlib.sha256(critical.group(1).encode()).digest()).decode()
        csp = re.search(r'<meta http-equiv="Content-Security-Policy" content="(.*?)">', self.source)
        self.assertIsNotNone(csp)
        self.assertIn(f"style-src 'self' 'sha256-{digest}'", csp.group(1))
        self.assertIn("script-src 'none'", csp.group(1))
        self.assertNotIn("'unsafe-inline'", csp.group(1))
        self.assertIn('<meta name="twitter:card" content="summary_large_image">', self.source)
        self.assertIn('property="og:image" content="https://scm-news.ru/images/social/kontur-360.png"', self.source)
        card = (ROOT / 'images/social/kontur-360.png').read_bytes()
        self.assertEqual(card[:8], b'\x89PNG\r\n\x1a\n')
        self.assertEqual((int.from_bytes(card[16:20], 'big'), int.from_bytes(card[20:24], 'big')), (1200, 675))
        for href in self.page.links:
            self.assertTrue(href and href != '#')
            parsed = urlsplit(href)
            if parsed.scheme:
                self.assertIn(parsed.scheme, {'mailto', 'tel'})
                continue
            if parsed.path in ('', '/'):
                target = ROOT / 'index.html' if parsed.path == '/' else ROOT / 'kontur-360.html'
            else:
                target = ROOT / unquote(parsed.path)
            self.assertTrue(target.is_file(), href)
            if parsed.fragment:
                target_page = Page(target.read_text(encoding='utf-8'))
                self.assertIn(parsed.fragment, target_page.ids, href)

    def test_illustrations_are_local_responsive_and_not_product_screenshots(self):
        product_images = self.page.images
        self.assertEqual(len(product_images), 7, 'One overview and six scenario illustrations')
        self.assertEqual(sum(image.get('class') == 'scenario-image' for image in product_images), 6)
        self.assertTrue(all(image.get('loading') == 'lazy' and image.get('alt') == ''
                            for image in product_images if image.get('class') == 'scenario-image'))
        hero = next(image for image in product_images if image.get('class') == 'hero-art')
        self.assertIn('Иллюстрация', hero.get('alt', ''))
        start = self.home.index('<section class="kontur-spotlight" id="kontur-360"')
        spotlight = Page(self.home[start:self.home.index('</section>', start)])
        self.assertEqual(len(spotlight.images), 1)
        self.assertEqual(spotlight.images[0].get('loading'), 'lazy')
        self.assertIn('Иллюстрация', spotlight.images[0].get('alt', ''))
        for image in product_images + spotlight.images:
            self.assertTrue(image.get('width') and image.get('height'))
            self.assertIn('alt', image)
            self.assertTrue(image.get('sizes'))
            candidates = [entry.strip().split()[0] for entry in image.get('srcset', '').split(',')]
            self.assertEqual(len(candidates), 2)
            self.assertIn(image.get('src'), candidates)
            for name in candidates:
                self.assertTrue(name.startswith('images/kontur-360/') and name.endswith('.webp'), name)
                data = (ROOT / name).read_bytes()
                self.assertEqual(data[:4], b'RIFF')
                self.assertEqual(data[8:12], b'WEBP')
                self.assertLess(len(data), 100_000, name)
        self.assertIn('не экран работающей системы', self.source)
        self.assertIn('Иллюстрации показывают бизнес-ситуации, а не экраны программы', self.source)

    def test_real_contact_and_subject_are_used(self):
        mail_links = [href for href in self.page.links if href.startswith('mailto:')]
        self.assertGreaterEqual(len(mail_links), 2)
        for href in mail_links:
            parsed = urlsplit(href)
            self.assertEqual(parsed.path, 'dmitry.gerasimov.2026@yandex.ru')
            if parsed.query:
                self.assertIn('SCM Контур 360°', parse_qs(parsed.query)['subject'][0])
        self.assertIn('tel:+79825810787', self.page.links)
        self.assertIn('Кнопка откроет почтовую программу', self.source)

    def test_scenarios_and_example_are_clearly_qualified(self):
        cards = re.findall(r'<article class="scenario-card">(.*?)</article>', self.source, re.S)
        self.assertEqual(len(cards), 6)
        for card in cards:
            for step in ('Боль:', 'Подход:', 'Решение:'):
                self.assertIn(step, card)
        for phrase in ('Скидка съедает прибыль', 'Предложение клиенту готовится долго',
                       'Дешёвая закупка дорожает в пути', 'О спросе узнают слишком поздно',
                       'Новая точка забирает своих клиентов', 'Непонятно, почему ушла сделка'):
            self.assertIn(phrase, self.source)
        self.assertIn('Условный пример из презентации', self.source)
        self.assertIn('не результат внедрения', self.source)
        self.assertEqual(690 / 30, 23)
        self.assertEqual(615 / 25, 24.6)
        self.assertAlmostEqual(615 / 25 - 690 / 30, 1.6)
        for text in ('690 ₽ за 30 кг', '615 ₽ за 25 кг', '24,60', '1,60 ₽ за кг'):
            self.assertIn(text, self.source)
        self.assertIn('Доступность отдельных функций', self.source)
        self.assertIn('а не экран работающей системы', self.source)
        self.assertNotIn('app.scm-news.ru', self.home + self.source)
        for unverified in ('19 900 ₽', '49 000 ₽', '149 000 ₽', '48 часов',
                           '14 дней пилот', '104 коннектора', 'полное соответствие 152-ФЗ'):
            self.assertNotIn(unverified, self.source)
        self.assertNotIn('1kkPTurnFyH-vNy_ji4tQ0gqSEknLrozdo6TkwAcXteY', self.source)

    def test_approach_and_alternatives_are_explained_without_claimed_superiority(self):
        self.assertIn('id="difference"', self.source)
        self.assertIn('Целевая логика, а не описание готового экрана', self.source)
        steps = re.search(r'<ol class="approach-steps">(.*?)</ol>', self.source, re.S)
        self.assertIsNotNone(steps)
        for step in ('ДАННЫЕ', 'СОПОСТАВЛЕНИЕ', 'РЕШЕНИЕ'):
            self.assertIn(step, steps.group(1))
        self.assertIn('способы загрузки и формат результата', self.source)
        alternatives = re.findall(r'<article class="alternative-card">(.*?)</article>', self.source, re.S)
        self.assertEqual(len(alternatives), 3)
        for card in alternatives:
            self.assertIn('Когда подход', card)
            self.assertIn('В чём подход Контура', card)
        for label in ('Excel и ручные сводки', 'Сервис цен конкурентов', 'ERP, CRM или BI'):
            self.assertIn(label, self.source)
        self.assertIn('Другие продукты тоже могут решать часть или все эти задачи', self.source)
        self.assertIn('а не доказанное превосходство', self.source)
        for metric in ('Прибыльность сделки', 'Время подготовки КП', 'Стоимость до склада'):
            self.assertIn(metric, self.source)
        self.assertIn('Эффект нельзя обещать заранее', self.source)

    def test_canonical_page_is_in_generated_sitemap(self):
        self.assertEqual(PAGES.count('kontur-360.html'), 1)
        ns = {'s': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
        root = ET.fromstring((ROOT / 'sitemap.xml').read_bytes())
        locations = [node.text for node in root.findall('s:url/s:loc', ns)]
        self.assertEqual(locations.count('https://scm-news.ru/kontur-360.html'), 1)
        for page in ('scm-book-worksheet.html', 'scm-reading-practice.html',
                     'scm-architect.html', 'tools.html'):
            self.assertIn('href="kontur-360.html"', (ROOT / page).read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
