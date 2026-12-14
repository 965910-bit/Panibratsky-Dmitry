"""Regression tests for public, crawlable links and calculator examples.

These checks validate source markup, not Google's crawl, indexing or rankings.
"""
from html.parser import HTMLParser
import math
from pathlib import Path
import sys
import unittest
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import google_wif_inventory_inspection as inventory


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.canonical = []
        self.robots = []
        self.ids = []
        self.h1_count = 0
        self.text = []
        self.links = []
        self.cards = []
        self.card = None
        self.active_link = None

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if attrs.get('id'):
            self.ids.append(attrs['id'])
        if tag == 'link' and 'canonical' in (attrs.get('rel') or '').lower().split():
            self.canonical.append(attrs.get('href'))
        if tag == 'meta' and (attrs.get('name') or '').lower() in ('robots', 'googlebot'):
            self.robots.append(attrs.get('content') or '')
        if tag == 'h1':
            self.h1_count += 1
        if tag == 'article' and 'data-knowledge-card' in attrs:
            self.card = []
            self.cards.append(self.card)
        if tag == 'a' and attrs.get('href'):
            self.active_link = [attrs['href'], '']
            self.links.append(self.active_link)
            if self.card is not None:
                self.card.append(self.active_link)

    def handle_data(self, data):
        self.text.append(data)
        if self.active_link is not None:
            self.active_link[1] += data

    def handle_endtag(self, tag):
        if tag == 'a':
            self.active_link = None
        if tag == 'article':
            self.card = None


def read(name):
    page = Page()
    page.feed((ROOT / name).read_text(encoding='utf-8'))
    page.close()
    return page


class IndexingAlignmentTests(unittest.TestCase):
    def test_knowledge_map_links_to_relevant_public_materials(self):
        page = read('scm-knowledge.html')
        self.assertEqual(len(page.cards), 8)
        expected = {
            0: ('scm-future-practice.html#forecast',),
            1: ('scm-procurement-practice.html#suppliers',),
            2: ('rop-calculator.html',),
            3: ('scm-improvement-practice.html#lean',),
            4: ('scm-warehouse-equipment.html', 'scm-toolkit-guide.html#warehouse'),
            5: ('scm-flow-practice.html#transport', 'demurrage-calculator.html'),
            6: ('scm-sustainable-practice.html#circular',),
            7: ('scm-data-practice.html#analytics',),
        }
        for card_index, hrefs in expected.items():
            actual = dict(page.cards[card_index])
            for href in hrefs:
                with self.subTest(card=card_index, href=href):
                    self.assertIn(href, actual)
                    self.assertGreater(len(actual[href].strip()), 10)
                    target = urlsplit(href)
                    self.assertTrue((ROOT / target.path).is_file())
                    if target.fragment:
                        self.assertIn(target.fragment, read(target.path).ids)

    def test_public_calculators_are_in_sitemap_and_remain_self_canonical(self):
        ns = {'s': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
        tree = ET.parse(ROOT / 'sitemap.xml')
        entries = {entry.find('s:loc', ns).text: entry for entry in tree.findall('.//s:url', ns)}
        for name in ('rop-calculator.html', 'demurrage-calculator.html'):
            with self.subTest(page=name):
                url = 'https://scm-news.ru/' + name
                self.assertIn(url, entries)
                self.assertIsNone(entries[url].find('s:lastmod', ns))
                page = read(name)
                self.assertEqual(page.canonical, [url])
                self.assertEqual(page.h1_count, 1)
                self.assertTrue(all('noindex' not in value.lower() for value in page.robots))
                self.assertIn('main', page.ids)
        self.assertEqual(len(inventory.URLS), len(inventory.inspection.URLS) + 3)
        self.assertEqual(len(set(inventory.URLS)), len(inventory.URLS))
        self.assertEqual(len(inventory.EXTRA_PAGES), 3)

    def test_examples_agree_with_default_calculator_inputs(self):
        rop = ' '.join(read('rop-calculator.html').text)
        safety = 1.65 * 6 * math.sqrt(7)
        self.assertEqual(math.ceil(safety), 27)
        self.assertEqual(math.ceil(25 * 7 + safety), 202)
        for fact in ('175 единиц', '27 единиц', '202 единицы'):
            self.assertIn(fact, rop)
        demurrage = ' '.join(read('demurrage-calculator.html').text)
        day = 6 * 2.5 * 2500
        self.assertEqual((day, day * 22, day * 22 * 12), (37500, 825000, 9900000))
        for fact in ('37 500 ₽', '825 000 ₽', '9 900 000 ₽', 'учебная оценка'):
            self.assertIn(fact, demurrage)

    def test_related_links_include_terms_and_alternative_reorder_model(self):
        home = dict(read('index.html').links)
        self.assertIn('scm-search-console-terms.html', home)
        self.assertIn('УСЛОВИЯ', home['scm-search-console-terms.html'])
        reorder = dict(read('reorder-point-calculator.html').links)
        statistical = dict(read('rop-calculator.html').links)
        self.assertIn('rop-calculator.html', reorder)
        self.assertIn('reorder-point-calculator.html', statistical)
        self.assertIn('demurrage-calculator.html', dict(read('wiki.html').links))
        self.assertIn('demurrage-calculator.html', dict(read('scm-metrics.html').links))


if __name__ == '__main__':
    unittest.main()
