import csv
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]

# Publisher-card metadata checked in the latest catalog pass.
EXPECTED = {
    19: (2, 2023, '9781398612648', 'multimodal-handoffs'),
    20: (3, 2005, '9780749439644', 'network-design'),
    22: (5, 2024, '9781398613799', 'green-purchasing'),
    24: (4, 2024, '9781398615571', 'profit-cash-inventory'),
    25: (1, 2008, '9781843982142', 'skill-retention'),
    26: (6, 2026, '9781398624801', 'warehouse-change'),
    27: (1, 2018, '9780749482183', 'recruitment-labor-risk'),
    29: (4, 2016, '9780749478155', 'warehouse-change'),
    34: (1, 2016, '9780749475185', 'network-design'),
    36: (1, 2016, '9780749475345', 'profit-cash-inventory'),
    37: (1, 2016, '9780749477028', 'fmea-practice'),
    38: (1, 2017, '9780749480646', 'contract-control'),
    40: (1, 2018, '9780749483807', 'green-purchasing'),
    41: (1, 2018, '9780749478032', None),
    42: (1, 2017, '9780749479978', 'demand-buffer'),
    43: (2, 2019, '9780749493318', 'returns-disposition'),
    44: (1, 2020, '9781789664010', 'multimodal-handoffs'),
    45: (1, 2015, '9780749471583', 'supplier-development'),
    50: (2, 2017, '9780749477387', None),
    51: (1, 2018, '9780749482756', 'delivery-failure'),
    52: (1, 2026, '9781398623101', 'change-pilot-mix'),
    53: (1, 2026, '9781398627468', 'hospitality-waste'),
    55: (1, 2017, '9780749474348', 'multimodal-handoffs'),
    56: (1, 2016, '9780749496869', 'port-queues'),
    59: (1, 2018, '9780749480622', 'promo-plan'),
    64: (1, 2020, '9780749494834', 'dispatch-handover'),
    68: (3, 2022, '9781398604193', None),
    70: (9, 2024, '9781398618381', 'recruitment-labor-risk'),
    72: (1, 2017, '9780749480059', None),
    75: (1, 2020, '9781789665604', 'green-purchasing'),
    76: (1, 2020, '9781789663044', 'change-pilot-mix'),
    77: (2, 2018, '9780749482060', 'promo-plan'),
    79: (1, 2019, '9780749475932', 'contract-control'),
    80: (8, 2021, '9781398600003', 'network-design'),
    81: (1, 2018, '9780749478711', 'delivery-failure'),
    89: (1, 2014, '9780749469252', None),
    90: (1, 2025, '9781398622258', 'hospitality-waste'),
    92: (1, 2019, '9780749498269', 'epcis-correction'),
    99: (7, 2024, '9781398618657', 'fmea-practice'),
    100: (10, 2016, '9780749478179', None),
    101: (1, 2011, '9780749461676', None),
    102: (1, 2009, '9780749455187', None),
    103: (3, 2023, '9781398608337', 'skill-retention'),
    107: (1, 2006, '9781789662672', 'warehouse-change'),
    113: (1, 2025, '9781398618046', 'network-design'),
    117: (1, 2019, '9780749484569', None),
    118: (4, 2008, '9780749451073', None),
    119: (1, 2018, '9780749480370', None),
    122: (2, 2025, '9781398622333', None),
    127: (5, 2025, '9781398618701', 'change-pilot-mix'),
    133: (2, 2007, '9781843981787', 'warehouse-change'),
    134: (1, 2025, '9781398623026', None),
    136: (2, 2020, '9781789663488', 'supply-finance'),
    137: (1, 2012, '9780749464677', 'profit-cash-inventory'),
    139: (1, 2014, '9780749471194', 'supplier-development'),
    141: (1, 2019, '9781789663983', 'returnable-packaging-economics'),
}


class CatalogFinalPassTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8')
        with (ROOT / 'audit/КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv').open(encoding='utf-8', newline='') as f:
            cls.rows = {int(row['номер']): row for row in csv.DictReader(f)}

    def card(self, n):
        match = re.search(fr'<li id="book-{n}">.*?</li>', self.html, re.S)
        self.assertIsNotNone(match, f'missing book-{n}')
        return match.group()

    def test_checked_cards_state_edition_and_scope(self):
        self.assertEqual(len(EXPECTED), 56)
        for number, (edition, year, ean, anchor) in EXPECTED.items():
            with self.subTest(book=number):
                text = self.card(number)
                self.assertIn('По карточке издателя:', text)
                self.assertIn(f'{edition}-е изд., {year}', text)
                self.assertIn(ean, text)
                self.assertRegex(text.lower(), r'полный текст (?:книги|кейса|кейсов) не изучен')
                self.assertEqual(self.rows[number]['проверка_полного_содержания'], 'не подтверждена')
                if anchor:
                    self.assertIn(f'href="#{anchor}"', text)
                    self.assertIn(f'id="{anchor}"', self.html)
                    self.assertIn('не пересказ книги или кейса', text)
                    self.assertIn(f'#{anchor}', self.rows[number]['ссылки_из_карточки'])

    def test_formats_are_not_mixed(self):
        for number, shown, cover in ((56, '9780749496869', '9780749475956'),
                                     (107, '9781789662672', '9781843981558'),
                                     (141, '9781789663983', '9780749483708')):
            with self.subTest(book=number):
                text = self.card(number)
                self.assertIn(f'показан EAN {shown}', text)
                self.assertIn(f'на обложке указан {cover}', text)
                self.assertIn('Соответствие форматов нужно уточнить', text)
        for number in (34, 36, 37):
            text = self.card(number)
            self.assertIn('электронный кейс', text)
            self.assertIn('Полный текст кейса не изучен', text)
        self.assertIn('Оглавление связывает кейсы № 33–37 со сборником', self.card(56))

    def test_wrong_risk_book_and_conflicting_author_name_are_distinguished(self):
        risk = self.card(99)
        self.assertIn('Другая книга об операционных рисках', risk)
        self.assertIn('risk-compliance/fundamentals-of-risk-management-9781398618657', risk)
        self.assertIn('не пересказ книги или кейса', risk)
        author = self.card(101)
        self.assertIn('Ann Chapman', author)
        self.assertIn('Ann Cummins', author)
        self.assertIn('Различие имён второго автора', author)

    def test_specific_legal_and_technology_caveats(self):
        for number in (100, 134):
            self.assertIn('зависят от страны и требуют отдельной проверки', self.card(number))
        self.assertIn('правила безопасности зависят', self.card(100))
        self.assertIn('экзаменационные требования зависят', self.card(134))
        self.assertIn('Издатель перечисляет авторов как Clive Thompson, Kate Boothroyd', self.card(99))
        self.assertIn('marketing-communications/risk-issues-and-crisis-management-in-public-relations-9780749451073', self.card(118))
        self.assertIn('События EPCIS не требуют применения блокчейна', self.card(92))
        for number in (25, 26, 27, 29, 101, 103, 107, 133):
            self.assertIn('Оригинальные упражнения и шаблоны не воспроизведены', self.card(number))


if __name__ == '__main__':
    unittest.main()
