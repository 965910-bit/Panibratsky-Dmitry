"""Regression checks for the local OTIF explanation and its internal routes."""
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


class Tags(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = Counter()
        self.links = []
        self.by_id = {}
        self.text = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if 'id' in attrs:
            self.ids[attrs['id']] += 1
            self.by_id[attrs['id']] = (tag, attrs)
        if tag == 'a' and 'href' in attrs:
            self.links.append(attrs['href'])

    def handle_data(self, data):
        self.text.append(data)


def parsed(html):
    result = Tags()
    result.feed(html)
    return result


def article(html, start):
    match = re.search(start + r'[\s\S]*?</article>', html)
    if not match:
        raise AssertionError('article not found: ' + start)
    return match.group()


class OtifContentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.encyclopedia = (ROOT / 'scm-encyclopedia.html').read_text(encoding='utf-8')
        cls.metrics = (ROOT / 'scm-metrics.html').read_text(encoding='utf-8')
        cls.explanation = article(cls.encyclopedia, r'<article id="metrics"\s')
        cls.otif_card = article(cls.metrics, r'<article class="metric-entry"><h3>OTIF по заказам</h3>')
        cls.perfect_card = article(cls.metrics, r'<article class="metric-entry"><h3>Идеальный заказ</h3>')

    def test_example_counts_and_comparison_are_coherent(self):
        counts = [int(x) for x in re.findall(r'<li><strong>(\d+) заказов</strong> —', self.explanation)]
        self.assertEqual(counts, [80, 10, 5, 5])
        both, on_time_only, full_only, neither = counts
        self.assertEqual(sum(counts), 100)
        self.assertEqual(both + on_time_only, 90)
        self.assertEqual(both + full_only, 85)
        text = ' '.join(parsed(self.explanation).text)
        for phrase in ('от 75 до 85 заказов', 'дате среза', 'отмен', 'открытый заказ',
                       'неизвестными данными', 'частичных поставок', 'Unit Fill Rate'):
            self.assertIn(phrase, text)
        self.assertIn('получение клиентом', text)

    def test_calculator_is_linked_and_has_accessible_descriptions(self):
        page = parsed(self.encyclopedia)
        for identifier in ('metrics', 'otif-explanation', 'otif-calculator', 'otif-input-help', 'otif-total', 'otif-completed', 'otif-output'):
            self.assertEqual(page.ids[identifier], 1, identifier)
        self.assertIn('#otif-calculator', parsed(self.explanation).links)
        for identifier in ('otif-total', 'otif-completed'):
            tag, attrs = page.by_id[identifier]
            self.assertEqual(tag, 'input')
            self.assertEqual(attrs.get('aria-describedby'), 'otif-input-help')
            self.assertEqual(attrs.get('max'), '9007199254740991')
        self.assertEqual(page.by_id['otif-output'][1].get('role'), 'status')
        self.assertEqual(page.by_id['otif-output'][1].get('aria-live'), 'polite')
        self.assertIn('<noscript>', self.explanation)
        self.assertIn('rel="canonical" href="https://scm-news.ru/scm-encyclopedia.html"', self.encyclopedia)
        links = parsed(self.otif_card).links
        self.assertIn('scm-encyclopedia.html#otif-explanation', links)
        self.assertIn('scm-encyclopedia.html#otif-calculator', links)

    def test_every_local_link_in_the_explanation_resolves_to_an_existing_id(self):
        for href in parsed(self.explanation).links:
            url = urlsplit(href)
            if url.scheme or url.netloc:
                continue
            destination = ROOT / unquote(url.path) if url.path else ROOT / 'scm-encyclopedia.html'
            self.assertTrue(destination.is_file(), href)
            if url.fragment:
                target = parsed(destination.read_text(encoding='utf-8'))
                self.assertEqual(target.ids[unquote(url.fragment)], 1, href)

    def test_sources_distinguish_joint_counts_from_apqc_product(self):
        links = parsed(self.explanation).links
        self.assertIn('https://www.mckinsey.com/capabilities/operations/our-insights/defining-on-time-in-full-in-the-consumer-sector', links)
        self.assertIn('https://www.apqc.org/what-we-do/benchmarking/open-standards-benchmarking/measures/order-fill-rate', links)
        source = 'https://www.apqc.org/resources/benchmarking/open-standards-benchmarking/measures/perfect-order-performance'
        self.assertIn(source, links)
        self.assertIn(source, parsed(self.perfect_card).links)
        self.assertIn('произведен', ' '.join(parsed(self.perfect_card).text))
        cycle = self.metrics.split('id="method-cycle"', 1)[1].split('id="method-stock"', 1)[0]
        self.assertIn(source, parsed(cycle).links)
        self.assertIn('фактическ', ' '.join(parsed(cycle).text))


if __name__ == '__main__':
    unittest.main()
