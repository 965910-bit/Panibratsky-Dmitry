"""Content and navigation checks for the responsible ordering scenario."""
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
PAGE = 'scm-reading-practice.html'
ANCHOR = 'buyer-order-feasibility'


class Tags(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = Counter()
        self.links = []
        self.link_attrs = []
        self.text = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get('id'):
            self.ids[attrs['id']] += 1
        if tag == 'a' and attrs.get('href'):
            self.links.append(attrs['href'])
            self.link_attrs.append(attrs)

    def handle_data(self, data):
        self.text.append(data)


def parse(html):
    parser = Tags()
    parser.feed(html)
    return parser


def read(name):
    return (ROOT / name).read_text(encoding='utf-8')


def text(html):
    return ' '.join(''.join(parse(html).text).split())


def number(value):
    return int(value.replace(' ', ''))


class ResponsibleOrderContentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = read(PAGE)
        article = re.search(r'<article id="buyer-order-feasibility"[^>]*>.*?</article>', cls.page, re.S)
        book = re.search(r'<li id="book-130"[^>]*>.*?</li>', cls.page, re.S)
        if not article or not book:
            raise AssertionError('scenario or book entry is missing')
        cls.article = article.group()
        cls.body = text(cls.article)
        cls.book = book.group()

    def test_capacity_and_delivery_arithmetic_are_consistent(self):
        total = re.search(r'нужно изготовить ([\d ]+) годных единиц', self.body)
        capacity = re.search(r'свободная мощность на этот заказ — (\d+) годных единиц в день', self.body)
        produced = re.search(r'(\d+) × (\d+) = (\d+) единиц', self.body)
        gap = re.search(r'([\d ]+) − (\d+) = (\d+) единиц', self.body)
        for match in (total, capacity, produced, gap):
            self.assertIsNotNone(match)
        quantity, daily = number(total.group(1)), int(capacity.group(1))
        days, rate, first_batch = map(int, produced.groups())
        requested, available, missing = map(number, gap.groups())
        self.assertEqual((quantity, daily, days), (1000, 200, 4))
        self.assertEqual(rate, daily)
        self.assertEqual(days * rate, first_batch)
        self.assertEqual((requested, available, missing), (quantity, first_batch, quantity - first_batch))
        self.assertEqual(quantity / daily, 5)  # production through day 5
        self.assertEqual(days + 1, 5)         # first batch arrives day 5
        self.assertEqual(quantity / daily + 1, 6)  # complete delivery on day 6
        for phrase in (
            'готового запаса нет', 'пять последовательных рабочих дней, включая сегодня',
            'обычные смены', 'обычных потерь и проверки качества',
            'доставка занимает весь следующий рабочий день после изготовления партии',
            'Производство и перевозку можно выполнять одновременно',
            'на один рабочий день позже', 'он не выполняет первоначальную дату',
        ):
            self.assertIn(phrase.lower(), self.body.lower(), phrase)
        self.assertRegex(self.body, r'800 единиц в день 5 и ещё 200 — в день 6')
        self.assertIn('при согласии покупателя на частичную приёмку и наличии двух перевозок', self.body)
        self.assertIn('не доказательство нарушения трудовых прав или реальной возможности поставки', self.body)

    def test_late_change_bounds_include_unknowns_once(self):
        groups = re.search(r'из (\d+) заказов по (\d+) позднее изменение подтверждено, по (\d+) подтверждено отсутствие, по (\d+) данных нет', self.body)
        lower = re.search(r'(\d+) / (\d+) = (\d+)%', self.body)
        upper = re.search(r'(\d+) / (\d+) = (\d+)%', self.body[lower.end():] if lower else '')
        for match in (groups, lower, upper):
            self.assertIsNotNone(match)
        total, confirmed, unchanged, unknown = map(int, groups.groups())
        low_n, low_d, low_pct = map(int, lower.groups())
        high_n, high_d, high_pct = map(int, upper.groups())
        self.assertEqual(confirmed + unchanged + unknown, total)
        self.assertEqual((low_n, high_n), (confirmed, confirmed + unknown))
        self.assertEqual((low_d, high_d), (total, total))
        self.assertEqual(low_n * 100, low_d * low_pct)
        self.assertEqual(high_n * 100, high_d * high_pct)
        for phrase in ('заказ с несколькими изменениями считается один раз', 'до общей даты среза',
                       'при нулевом числе заказов доля не определена', 'длительность наблюдения',
                       'не измеряет переработки и не доказывает причину вреда'):
            self.assertIn(phrase, self.body)

    def test_safe_process_and_evidence_are_not_claimed_to_prove_compliance(self):
        for phrase in ('Неизвестную мощность или дату не записывайте как подтверждённую',
                       'свободно выбранными представителями',
                       'не раскрывая личности без оснований и мер защиты',
                       'не доказывают безопасные условия',
                       'не подтверждение соблюдения закона',
                       'не на закрытых главах книги'):
            target = text(self.book) if 'закрытых главах книги' in phrase else self.body
            self.assertIn(phrase, target)
        sources = parse(self.article).links
        self.assertIn('https://www.ilo.org/media/424361/download', sources)
        self.assertIn('https://www.oecd.org/en/publications/oecd-due-diligence-guidance-for-responsible-business-conduct_15f5f4b3-en.html', sources)
        self.assertIn('опросе 2016 года', self.body)
        for attrs in parse(self.article).link_attrs + parse(self.book).link_attrs:
            if attrs['href'].startswith('https://'):
                self.assertEqual(attrs.get('hreflang'), 'en')
                self.assertNotIn('lang', attrs)  # Russian link text, English destination

    def test_navigation_existing_canonical_and_all_local_targets(self):
        parsed_page = parse(self.page)
        for identifier in (ANCHOR, 'book-130', 'responsible-purchasing', 'direction-sustainable'):
            self.assertEqual(parsed_page.ids[identifier], 1, identifier)
        self.assertEqual(len(re.findall(r'id="book-\d+"', self.page)), 144)
        self.assertIn('rel="canonical" href="https://scm-news.ru/scm-reading-practice.html"', self.page)
        self.assertIn('https://scm-news.ru/scm-reading-practice.html', read('sitemap.xml'))
        self.assertIn('#' + ANCHOR, parse(self.book).links)
        self.assertIn('#' + ANCHOR, self.page.split('<section id="direction-sustainable"', 1)[1].split('</section>', 1)[0])
        for name in ('wiki.html', 'scm-procurement-practice.html'):
            self.assertIn(PAGE + '#' + ANCHOR, parse(read(name)).links)
        for href in parse(self.article).links:
            url = urlsplit(href)
            if url.scheme or url.netloc:
                continue
            destination = ROOT / unquote(url.path) if url.path else ROOT / PAGE
            self.assertTrue(destination.is_file(), href)
            if url.fragment:
                self.assertEqual(parse(destination.read_text(encoding='utf-8')).ids[unquote(url.fragment)], 1, href)

    def test_book_edition_and_incomplete_rights_are_explicit(self):
        book_text, links = text(self.book), parse(self.book).links
        for phrase in ('3 июня 2026 года', '9781398625624', 'формата конкретной обложке не проверено',
                       'полный текст второго издания не изучен', 'фрагмент первого издания, 2023'):
            self.assertIn(phrase, book_text)
        self.assertIn('https://www.koganpage.com/logistics-supplychain-operations/sustainable-procurement-9781398625624', links)
        self.assertIn('https://www.koganpage.com/logistics-supplychain-operations/determining-the-direction-of-travel-for-sustainable-procurement', links)
        self.assertIn('полный текст второго издания не изучен', read('audit/КНИГИ-И-ТЕМЫ-ПОРЯДОК-РАБОТЫ.md').lower())


if __name__ == '__main__':
    unittest.main()
