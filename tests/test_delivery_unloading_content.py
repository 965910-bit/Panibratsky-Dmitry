"""Focused arithmetic, scope and navigation checks for delivery unloading."""
from collections import Counter
import csv
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
PAGE = 'scm-reading-practice.html'
ANCHOR = 'delivery-unloading'


class Tags(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = Counter()
        self.links = []
        self.data = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get('id'):
            self.ids[attrs['id']] += 1
        if tag == 'a' and attrs.get('href'):
            self.links.append(attrs)

    def handle_data(self, data):
        self.data.append(data)


def parse(html):
    parser = Tags()
    parser.feed(html)
    return parser


def read(name):
    return (ROOT / name).read_text(encoding='utf-8')


def text(html):
    return ' '.join(''.join(parse(html).data).split())


def section(html, tag, anchor):
    match = re.search(fr'<{tag} id="{anchor}"[^>]*>.*?</{tag}>', html, re.S)
    if not match:
        raise AssertionError(f'missing {tag}#{anchor}')
    return match.group()


class DeliveryUnloadingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = read(PAGE)
        cls.article = section(cls.page, 'article', ANCHOR)
        cls.body = text(cls.article)
        cls.book = section(cls.page, 'li', 'book-39')

    def test_example_calculations_and_assumptions(self):
        examples = re.findall(
            r'(?:DAP|DPU):\s*([\d ]+)\s*\+\s*([\d ]+)\s*\+\s*([\d ]+)\s*=\s*([\d ]+)\s*₽',
            self.body,
        )
        self.assertEqual(len(examples), 2)
        dap, dpu = [[int(x.replace(' ', '')) for x in row] for row in examples]
        self.assertEqual(dap, [110000, 6000, 8000, 124000])
        self.assertEqual(dpu, [113000, 0, 8000, 121000])
        self.assertEqual(sum(dap[:3]), dap[3])
        self.assertEqual(sum(dpu[:3]), dpu[3])
        difference = re.search(r'дешевле покупателю на ([\d ]+) ₽', self.body)
        self.assertIsNotNone(difference)
        self.assertEqual(int(difference.group(1).replace(' ', '')), dap[3] - dpu[3])
        for phrase in (
            'Для одной партии, маршрута и названного места',
            'не включена в цену и не оплачена в перевозке продавца',
            'В цене DPU согласованная разгрузка уже включена',
            'Условные импортные расходы покупателя в обоих вариантах',
            'повторно прибавлять 6 000 ₽ нельзя',
            'пример не определяет ответственность за повреждение',
        ):
            self.assertIn(phrase, self.body)

    def test_standard_terms_not_confused_with_contract_or_cargo_title(self):
        for phrase in (
            'DAP и DDP продавец предоставляет товар',
            'готовым к разгрузке',
            'При DPU поставка происходит после разгрузки',
            'риск при разгрузке, как правило, у покупателя',
            'на DPU продавец несёт риск до поставки после разгрузки',
            'Расходы могут',  # checked case-insensitively below
            'При применимости оформления',
            'DAP и DPU оно относится к обязанностям покупателя',
            'DDP — продавца',
            'DPU не означает «с оформлением»',
            'применимое право',
            'не равен праву собственности',
            'не выбор условия за стороны или юридическое заключение',
        ):
            self.assertIn(phrase.lower(), self.body.lower())

    def test_book_scope_and_sources_are_honest(self):
        self.assertIn('Полный текст не изучен', text(self.book))
        self.assertIn('не выдаётся за пересказ книги', text(self.book))
        self.assertIn('Фрагмент книги не является основанием считать её полностью изученной', self.body)
        article_links = [x['href'] for x in parse(self.article).links]
        self.assertIn('https://academy.iccwbo.org/incoterms/article/incoterms-2020-dpu-or-dap/', article_links)
        self.assertIn('https://academy.iccwbo.org/incoterms/article/incoterms-2020-dap-or-ddp/', article_links)
        self.assertIn('https://library.iccwbo.org/content/clp/Others/incoterms_2020_checklist_2024-update.pdf', article_links)
        self.assertIn('https://www.trade.gov/know-your-incoterms', article_links)
        book_links = [x['href'] for x in parse(self.book).links]
        self.assertIn('https://cdn.koganpage.com/media/public/document/cross-border-logistic_grai_01_9781789666724_pre.pdf', book_links)
        with (ROOT / 'audit/КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv').open(encoding='utf-8') as f:
            row = next(row for row in csv.DictReader(f) if row['номер'] == '39')
        self.assertEqual(row['проверка_полного_содержания'], 'не подтверждена')
        self.assertIn('#delivery-unloading', row['ссылки_из_карточки'])

    def test_reciprocal_navigation_and_local_anchor_integrity(self):
        parsed = parse(self.page)
        self.assertEqual(parsed.ids[ANCHOR], 1)
        self.assertIn('#delivery-unloading', [x['href'] for x in parse(section(self.page, 'section', 'chapters')).links])
        self.assertIn('#delivery-unloading', [x['href'] for x in parse(section(self.page, 'section', 'direction-international')).links])
        self.assertIn('#delivery-unloading', [x['href'] for x in parse(section(self.page, 'article', 'customs-import')).links])
        self.assertIn('#delivery-unloading', [x['href'] for x in parse(self.book).links])
        self.assertIn('#book-39', [x['href'] for x in parse(self.article).links])
        target = f'{PAGE}#{ANCHOR}'
        for name in ('wiki.html', 'scm-practical-guides.html'):
            self.assertIn(target, [x['href'] for x in parse(read(name)).links])
        for link in parse(self.article).links:
            url = urlsplit(link['href'])
            if url.scheme or url.netloc:
                continue
            path = url.path or PAGE
            self.assertTrue((ROOT / path).is_file(), link['href'])
            if url.fragment:
                ids = parse(read(path)).ids
                self.assertEqual(ids[unquote(url.fragment)], 1, link['href'])


if __name__ == '__main__':
    unittest.main()
