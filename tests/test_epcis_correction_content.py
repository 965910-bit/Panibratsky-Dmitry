"""Regression checks for the EPCIS example, source scope and book navigation."""
from collections import Counter
import csv
from html.parser import HTMLParser
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from book_coverage_queue import CatalogParser


def read(path):
    return (ROOT / path).read_text(encoding='utf-8')


def element(html, tag, anchor):
    pattern = fr'<{tag}\b[^>]*\bid="{re.escape(anchor)}"[^>]*>.*?</{tag}>'
    match = re.search(pattern, html, re.S)
    if not match:
        raise AssertionError(f'missing {tag}#{anchor}')
    return match.group()


class Extract(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = Counter()
        self.links = []
        self.words = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get('id'):
            self.ids[attrs['id']] += 1
        if tag == 'a' and attrs.get('href'):
            self.links.append(attrs['href'])

    def handle_data(self, data):
        self.words.append(data)


def extract(html):
    parser = Extract()
    parser.feed(html)
    return parser


def words(html):
    return ' '.join(''.join(extract(html).words).split())


class EpcisCorrectionContentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = read('scm-reading-practice.html')
        cls.article = element(cls.page, 'article', 'epcis-correction')
        cls.body = words(cls.article)

    def test_epcis_identity_is_not_the_api_retry_key(self):
        for term in ('eventTime', 'recordTime', 'eventID', 'errorDeclaration',
                     'declarationTime', 'correctiveEventIDs', 'K1', 'K2', 'K3'):
            self.assertIn(term, self.body)
        self.assertIn('не обязательное поле EPCIS и не синоним eventID', self.body)
        self.assertIn('в декларации он тот же; если его нет, декларация тоже остаётся без него', self.body)
        self.assertIn('через EPCIS Capture Interface поле recordTime игнорируется', self.body)
        self.assertIn('при выдаче через Query Interface присутствует', self.body)
        self.assertIn('включая ошибочный eventTime и, при наличии, тот же eventID', self.body)
        self.assertIn('Если в нём задан eventID, он отличается от E1', self.body)
        self.assertIn('только при наличии ID декларация может дополнительно ссылаться на E2', self.body)
        self.assertIn('Сама ссылка не обязательна', self.body)
        self.assertIn('не любую ошибку', self.body.lower())

    def test_same_operation_retries_and_error_are_distinct(self):
        self.assertRegex(self.body, r'приёмку паллеты независимо подтвердили в 10:00')
        self.assertRegex(self.body, r'eventTime 09:00, а репозиторий записал его в 10:03')
        self.assertRegex(self.body, r'Повтор в 10:04.*?K1.*?срок хранения ключа не истёк')
        self.assertRegex(self.body, r'Декларация в 10:12.*?declarationTime 10:12')
        self.assertRegex(self.body, r'ключ K2, а её повтор — снова K2')
        self.assertIn('ключом K3', self.body)
        self.assertIn('не доказательство второй физической приёмки', self.body)
        self.assertIn('не отбрасывается как дубль E1', self.body)
        self.assertIn('внешние эффекты требуют собственной процедуры восстановления', self.body)

    def test_primary_sources_and_disclosure(self):
        links = set(extract(self.article).links)
        self.assertTrue({
            'https://ref.gs1.org/standards/epcis/epcis-ontology.ttl',
            'https://epcisworkbench.gs1.org/ui/faq',
            'https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/',
            '#book-33', '#book-142',
            'scm-network-operations.html#integration-events',
            'scm-network-operations.html#epcis-traceability',
        }.issubset(links))
        self.assertIn('Сценарий самостоятельный, не пересказ платного', self.body)
        self.assertIn('формат не подтверждает правильность данных', self.body)

    def test_bidirectional_navigation_and_single_anchor(self):
        self.assertEqual(extract(self.page).ids['epcis-correction'], 1)
        for anchor, tag in [('chapters', 'section'), ('direction-digital', 'section'),
                            ('book-33', 'li'), ('book-142', 'li')]:
            self.assertIn('#epcis-correction', extract(element(self.page, tag, anchor)).links)
        self.assertIn('scm-reading-practice.html#epcis-correction', extract(read('wiki.html')).links)
        network = read('scm-network-operations.html')
        for anchor in ('integration-events', 'epcis-traceability'):
            block = element(network, 'section', anchor)
            self.assertIn('scm-reading-practice.html#epcis-correction', extract(block).links)
        general = words(element(network, 'section', 'integration-events'))
        self.assertIn('не структуру декларации ошибки EPCIS', general)

    def test_book_source_scope_and_queue_match_catalog(self):
        book33 = words(element(self.page, 'li', 'book-33'))
        book142 = words(element(self.page, 'li', 'book-142'))
        self.assertIn('полный кейс по ней доступен после покупки и не изучен', book33)
        self.assertIn('полный текст не изучен', book142)
        self.assertIn('подзаголовок отличается от карточки', book142)
        parser = CatalogParser()
        parser.feed(self.page)
        self.assertEqual([item['id'] for item in parser.entries], list(range(1, 145)))
        with (ROOT / 'audit/КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv').open(encoding='utf-8', newline='') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 144)
        for number in (33, 142):
            item, row = parser.entries[number - 1], rows[number - 1]
            self.assertEqual(row['номер'], str(number))
            self.assertEqual(row['идентификация_по_каталогу'], item['title'])
            self.assertEqual(row['ссылки_из_карточки'], ' | '.join(item['links']))
            self.assertEqual(row['проверка_полного_содержания'], 'не подтверждена')


if __name__ == '__main__':
    unittest.main()
