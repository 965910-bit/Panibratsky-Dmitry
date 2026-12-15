"""Check the independently authored change-pilot example and its boundaries."""
from decimal import Decimal, localcontext
from fractions import Fraction
from html.parser import HTMLParser
from pathlib import Path
import csv
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from book_coverage_queue import CatalogParser


def section(text, tag, anchor):
    pattern = fr'<{tag}\b[^>]*\bid="{re.escape(anchor)}"[^>]*>.*?</{tag}>'
    found = re.search(pattern, text, flags=re.S)
    if not found:
        raise AssertionError(f'missing {tag}#{anchor}')
    return found.group()


class Extract(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.data = []
        self.links = []

    def handle_data(self, data):
        self.data.append(data)

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.links.append(dict(attrs).get('href'))


def extract(html):
    result = Extract()
    result.feed(html)
    return ' '.join(''.join(result.data).split()), result.links


class ChangePilotTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf8')
        cls.article = section(cls.page, 'article', 'change-pilot-mix')
        cls.body, cls.links = extract(cls.article)

    def test_fraction_example_and_standardization(self):
        before_hard, after_hard = Fraction(90, 1000), Fraction(160, 2000)
        before_simple, after_simple = Fraction(10, 1000), Fraction(0, 100)
        before_total, after_total = Fraction(100, 2000), Fraction(160, 2100)
        self.assertEqual((before_hard, after_hard), (Fraction(9, 100), Fraction(8, 100)))
        self.assertEqual((before_simple, after_simple), (Fraction(1, 100), Fraction(0)))
        self.assertEqual(before_total, Fraction(5, 100))
        self.assertGreater(after_total, before_total)
        self.assertLess(after_hard, before_hard)
        self.assertLess(after_simple, before_simple)
        self.assertEqual((before_hard + before_simple) / 2, Fraction(5, 100))
        self.assertEqual((after_hard + after_simple) / 2, Fraction(4, 100))
        with localcontext() as ctx:
            ctx.prec = 28
            self.assertEqual((Decimal(160) / 2100 * 100).quantize(Decimal('0.1')), Decimal('7.6'))
            self.assertEqual((Decimal(2000) / 2100 * 100).quantize(Decimal('0.1')), Decimal('95.2'))
        for phrase in ('90 операций с ошибкой из 1 000 = 9%', 'после 160 из 2 000 = 8%',
                       'до 10 с ошибкой из 1 000 = 1%', 'после 0 из 100 = 0%',
                       '(90 + 10) / (1 000 + 1 000) = 5%',
                       '(160 + 0) / (2 000 + 100) ≈ 7,6%',
                       '0,5 × 9% + 0,5 × 1% = 5%', '0,5 × 8% + 0,5 × 0% = 4%'):
            self.assertIn(phrase, self.body)

    def test_measurement_limits_and_source_scope(self):
        for phrase in ('хотя бы одно подтверждённое расхождение на операцию',
                       'не дублируются', 'до пилота', 'не доказывает отсутствия риска',
                       'пересчитанные показатели', 'не фактические 5% и 7,6%',
                       'не записывая их в успешные', 'не доказывают, что именно изменение вызвало разницу',
                       'может исказить сравнение', 'не объявляются складским стандартом',
                       'не пересказывает содержимое'):
            self.assertIn(phrase, self.body.lower() if phrase == 'до пилота' else self.body)
        self.assertTrue({
            'https://discovery.cs.illinois.edu/learn/Basics-of-Data-Science-with-Python/Simpsons-Paradox/',
            'https://www.ahrq.gov/sites/default/files/wysiwyg/professionals/systems/hospital/qitoolkit/combined/d7_combo_implementationmeasurement.pdf',
            '#book-30', '#warehouse-change', '#skill-retention',
            'scm-network-operations.html#measurement-improvement',
        }.issubset(set(self.links)))

    def test_link_paths_and_book_metadata(self):
        self.assertEqual(self.page.count('id="change-pilot-mix"'), 1)
        for tag, anchor in [('section', 'chapters'), ('section', 'direction-change'), ('li', 'book-30')]:
            self.assertIn('#change-pilot-mix', extract(section(self.page, tag, anchor))[1])
        book = extract(section(self.page, 'li', 'book-30'))[0]
        self.assertIn('полный текст и упражнения не изучены', book)
        self.assertIn('регистрация сама по себе не даёт права публикации', book)
        network = (ROOT / 'scm-network-operations.html').read_text(encoding='utf8')
        self.assertIn('scm-reading-practice.html#change-pilot-mix', extract(section(network, 'section', 'measurement-improvement'))[1])
        self.assertIn('scm-reading-practice.html#change-pilot-mix', extract((ROOT / 'wiki.html').read_text(encoding='utf8'))[1])
        parser = CatalogParser()
        parser.feed(self.page)
        with (ROOT / 'audit/КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv').open(encoding='utf8', newline='') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([item['id'] for item in parser.entries], list(range(1, 145)))
        self.assertEqual(rows[29]['номер'], '30')
        self.assertEqual(rows[29]['идентификация_по_каталогу'], parser.entries[29]['title'])
        self.assertEqual(rows[29]['ссылки_из_карточки'], ' | '.join(parser.entries[29]['links']))
        self.assertEqual(rows[29]['проверка_полного_содержания'], 'не подтверждена')


if __name__ == '__main__':
    unittest.main()
