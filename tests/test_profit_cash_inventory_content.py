import csv
from decimal import Decimal
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ProfitCashInventoryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reading = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8')
        match = re.search(r'<article id="profit-cash-inventory".*?</article>', cls.reading, re.S)
        if not match:
            raise AssertionError('finance article not found')
        cls.article = match.group()

    def test_example_reconciles_profit_and_cash_without_double_counting(self):
        units, cost, sold, price = map(Decimal, ('100', '10', '60', '20'))
        paid, received = Decimal('600'), Decimal('300')
        purchases, revenue = units * cost, sold * price
        profit = revenue - sold * cost
        inventory = (units - sold) * cost
        debtors, creditors = revenue - received, purchases - paid
        direct = received - paid
        indirect = profit - inventory - debtors + creditors
        self.assertEqual((profit, inventory, debtors, creditors, direct, indirect),
                         tuple(map(Decimal, ('600', '400', '900', '400', '-300', '-300'))))
        for phrase in ('1 200 ₽ выручки − 600 ₽', 'получено 300 ₽ − уплачено поставщику 600 ₽',
                       '600 ₽ − прирост запаса 400 ₽ − прирост дебиторской задолженности 900 ₽ + прирост кредиторской задолженности 400 ₽',
                       'в учебном примере нет других операций', 'налогов, иных расходов и операций нет'):
            self.assertIn(phrase, self.article)

    def test_disclosures_and_primary_source_links(self):
        for phrase in ('контроль товара перешёл', 'признаков уценки нет',
                       'Срок оплаты сам по себе не устанавливает момент передачи контроля',
                       'просрочка, возвраты и потери не заданы',
                       'Не превращайте неизвестные даты или невозвраты в ноль',
                       'изменения бухгалтерских остатков не всегда равны денежным движениям',
                       'не является бухгалтерской или налоговой консультацией',
                       'не пересказывает книгу'):
            self.assertIn(phrase, self.article)
        for url in ('https://www.ifrs.org/issued-standards/list-of-standards/ias-2-inventories/',
                    'https://www.ifrs.org/issued-standards/list-of-standards/ias-7-statement-of-cash-flows/',
                    'https://www.ifrs.org/issued-standards/list-of-standards/ifrs-15-revenue-from-contracts-with-customers/'):
            self.assertIn(f'href="{url}"', self.article)

    def test_cross_navigation_and_book_scope(self):
        self.assertEqual(self.reading.count('id="profit-cash-inventory"'), 1)
        card = re.search(r'<li id="book-49">.*?</li>', self.reading, re.S).group()
        self.assertIn('полный текст книги не изучен', card)
        self.assertIn('других открытых источниках и не пересказывает книгу', card)
        self.assertIn('href="#profit-cash-inventory"', card)
        self.assertIn('href="#book-49"', self.article)
        adjacent = re.search(r'<section id="direction-adjacent">.*?</section>', self.reading, re.S).group()
        self.assertIn('href="#profit-cash-inventory"', adjacent)
        advanced = (ROOT / 'scm-advanced-practice.html').read_text(encoding='utf-8')
        self.assertIn('href="scm-reading-practice.html#profit-cash-inventory"', advanced)
        wiki = (ROOT / 'wiki.html').read_text(encoding='utf-8')
        self.assertEqual(wiki.count('href="scm-reading-practice.html#profit-cash-inventory"'), 1)
        with (ROOT / 'audit/КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv').open(encoding='utf-8', newline='') as f:
            row = next(row for row in csv.DictReader(f) if row['номер'] == '49')
        self.assertIn('#profit-cash-inventory', row['ссылки_из_карточки'])
        self.assertEqual('не подтверждена', row['проверка_полного_содержания'])


if __name__ == '__main__':
    unittest.main()
