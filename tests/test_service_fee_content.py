import csv
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ServiceFeeContentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8')
        found = re.search(r'<article id="service-fee-scenarios".*?</article>', cls.html, re.S)
        if not found:
            raise AssertionError('No service fee scenario')
        cls.article = found.group()
        with (ROOT / 'audit/КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv').open(encoding='utf-8', newline='') as f:
            cls.queue = {int(row['номер']): row for row in csv.DictReader(f)}

    def test_comparison_and_break_even_use_same_bounded_hours(self):
        def cost_a(hours):
            return 60_000 + 12 * 90_000 + 3_000 * hours
        def cost_b(hours):
            return 12 * 110_000 + 2_000 * hours
        expected = ((0, 1_140_000, 1_320_000), (120, 1_500_000, 1_560_000),
                    (180, 1_680_000, 1_680_000), (240, 1_860_000, 1_800_000))
        for hours, a, b in expected:
            with self.subTest(hours=hours):
                self.assertLessEqual(hours / 12, 20)
                self.assertEqual((cost_a(hours), cost_b(hours)), (a, b))
        self.assertLess(cost_a(179), cost_b(179))
        self.assertEqual(cost_a(180), cost_b(180))
        self.assertGreater(cost_a(181), cost_b(181))
        for phrase in ('1 140 000 + 3 000h', '1 320 000 + 2 000h',
                       'A — 1 500 000 ₽, B — 1 560 000 ₽',
                       'оба варианта стоят 1 680 000 ₽',
                       'A — 1 860 000 ₽, B — 1 800 000 ₽'):
            self.assertIn(phrase, self.article)

    def test_scope_acceptance_and_uncertainty_are_clear(self):
        for phrase in ('до 20 часов согласованных изменений в каждом месяце',
                       'один цикл уточнений', 'повторно начислять его как изменение',
                       'Не присваивайте неизвестным расходам нулевую стоимость',
                       'налоги, поездки, индексирование, стоимость денег во времени и другие расходы не включены',
                       'условную мощность', 'могут требовать разного времени',
                       'не доказывает одинаковой эффективности или результата',
                       'не рыночный тариф', 'не юридическая консультация'):
            self.assertIn(phrase, self.article)
        self.assertIn('только в согласованной сторонами редакции', self.article)
        self.assertIn('заранее опубликованные критерии', self.article)

    def test_external_sources_have_jurisdiction_and_non_attribution_limits(self):
        for url in ('https://procurementjourney.scot/whole-life-and-life-cycle-costing',
                    'https://www.worldbank.org/ext/en/what-we-do/project-procurement/rated-criteria',
                    'https://www.acquisition.gov/far/16.601'):
            self.assertIn(f'href="{url}"', self.article)
        for phrase in ('шотландским публичным закупкам', 'проекты, финансируемые банком',
                       'федеральным закупкам США', 'не переносит эти нормы автоматически',
                       'не пересказ книг', 'полные тексты не изучены'):
            self.assertIn(phrase, self.article)

    def test_reciprocal_navigation_and_book_queue(self):
        self.assertEqual(self.html.count('id="service-fee-scenarios"'), 1)
        toc = re.search(r'<section id="chapters">.*?</section>', self.html, re.S).group()
        self.assertIn('href="#service-fee-scenarios"', toc)
        wiki = (ROOT / 'wiki.html').read_text(encoding='utf-8')
        self.assertEqual(wiki.count('href="scm-reading-practice.html#service-fee-scenarios"'), 1)
        network = (ROOT / 'scm-network-operations.html').read_text(encoding='utf-8')
        self.assertIn('href="scm-reading-practice.html#service-fee-scenarios"', network)
        self.assertIn('href="scm-network-operations.html#contract-obligations"', self.article)
        for number in (38, 50, 79):
            with self.subTest(book=number):
                self.assertIn(f'href="#book-{number}"', self.article)
                card = re.search(fr'<li id="book-{number}">.*?</li>', self.html, re.S).group()
                self.assertIn('href="#service-fee-scenarios"', card)
                self.assertIn('не пересказ книги', card)
                self.assertIn('#service-fee-scenarios', self.queue[number]['ссылки_из_карточки'])
                self.assertEqual(self.queue[number]['проверка_полного_содержания'], 'не подтверждена')


if __name__ == '__main__':
    unittest.main()
