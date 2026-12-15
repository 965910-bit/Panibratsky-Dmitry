import csv
from decimal import Decimal
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


def element(html, tag, anchor):
    found = re.search(fr'<{tag}\b[^>]*\bid="{re.escape(anchor)}"[^>]*>.*?</{tag}>', html, re.S)
    if not found:
        raise AssertionError(f'No {tag} with id {anchor}')
    return found.group()


def card(html, number):
    return element(html, 'li', f'book-{number}')


class ResourceAndAirFreightContentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8')
        cls.model = element(cls.html, 'article', 'capacity-allocation-model')
        cls.air = element(cls.html, 'article', 'air-chargeable-weight')
        cls.network = (ROOT / 'scm-network-operations.html').read_text(encoding='utf-8')
        cls.wiki = (ROOT / 'wiki.html').read_text(encoding='utf-8')
        with (ROOT / 'audit/КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv').open(encoding='utf-8', newline='') as f:
            cls.queue = {int(row['номер']): row for row in csv.DictReader(f)}
        with (ROOT / 'audit/КНИГИ-ПРОВЕРКА-КАРТОЧЕК.csv').open(encoding='utf-8', newline='') as f:
            cls.review = {int(row['номер']): row for row in csv.DictReader(f)}

    @staticmethod
    def feasible(min_b=0):
        # 12 preparation hours bound x <= 4 and y <= 6; inclusive ranges
        # therefore enumerate every nonnegative integer combination.
        return [(x, y) for x in range(5) for y in range(7)
                if 3*x + 2*y <= 12 and 2*x + y <= 7 and y >= min_b]

    def test_all_integer_solutions_and_alternative_objectives(self):
        solutions = self.feasible()
        best_value = max(80*x + 45*y for x, y in solutions)
        best = [(x, y) for x, y in solutions if 80*x + 45*y == best_value]
        best_count = max(x + y for x, y in solutions)
        most_parties = [(x, y) for x, y in solutions if x + y == best_count]
        self.assertEqual((best_value, best), (295, [(2, 3)]))
        self.assertEqual((3*2 + 2*3, 2*2 + 3), (12, 7))
        self.assertEqual((best_count, most_parties, 80*0 + 45*6), (6, [(0, 6)], 270))
        self.assertEqual(max((80*x + 45*y, x, y) for x, y in self.feasible(4)), (270, 0, 6))
        self.assertEqual(self.feasible(7), [])
        for phrase in ('3x + 2y ≤ 12', '2x + y ≤ 7', 'целые неотрицательные',
                       'x = 2, y = 3', 'вклад 80×2 + 45×3 = <strong>295</strong>',
                       'шесть B', 'вклад 270', 'y ≥ 4', 'y ≥ 7', 'не имеет допустимого решения',
                       'спрос и материалы для рассматриваемых вариантов достаточны',
                       'не проверяет последовательность операций или календарный график',
                       'Вклад — не бухгалтерская прибыль и не денежный поток',
                       'не прогноз или производственное распоряжение'):
            self.assertIn(phrase, self.model)

    def test_independence_and_edition_boundaries_are_explicit(self):
        for url in ('https://www.koganpage.com/logistics-supplychain-operations/supply-chain-modelling-resource-allocation-model-spreadsheets',
                    'https://www.koganpage.com/logistics-supplychain-operations/using-business-analytics-in-supply-chain-systems'):
            self.assertIn(f'href="{url}"', self.model)
        for phrase in ('главы 7 <em>первого</em> издания 2021 года',
                       'числа, модель и сравнение целей составлены самостоятельно',
                       'полное содержание <a href="#book-8">книги № 8</a> не изучено'):
            self.assertIn(phrase, self.model)
        text = card(self.html, 8)
        for phrase in ('2-е изд., 2025', '9781398620759', 'первого издания 2021 года',
                       '9780749498603', 'не подтверждают содержание второго издания',
                       'не воспроизводит пример автора', 'Полный текст в этом проходе не изучен'):
            self.assertIn(phrase, text)
        self.assertIn('первого издания 2021 года', self.review[8]['примечание'])

    def test_chargeable_weight_and_separate_costs(self):
        count, length, width, height, gross = 3, 100, 80, 60, 60
        volume = count * length * width * height
        total_gross = count * gross
        charge_6000 = max(Decimal(total_gross), Decimal(volume) / 6000)
        charge_5000 = max(Decimal(total_gross), Decimal(volume) / 5000)
        rate = Decimal('2.50')
        self.assertEqual((volume, total_gross), (1440000, 180))
        self.assertEqual((charge_6000, charge_5000), (Decimal(240), Decimal(288)))
        self.assertEqual((charge_6000 * rate, charge_5000 * rate), (Decimal(600), Decimal(720)))
        self.assertEqual((charge_5000 - charge_6000) * rate, Decimal(120))
        for phrase in ('массу брутто', '1 440 000 см³', '1 440 000 / 6 000 = 240',
                       '<strong>240 кг</strong>', '<strong>288 кг</strong>', 'равна 600 и 720',
                       'разница 120', 'не сравнение предложений перевозчиков',
                       'суммирование объёмов трёх мест до сравнения',
                       'не посчитаны; это не означает, что они равны нулю',
                       'может отличаться от фактической массы', 'не заменяет её для загрузки самолёта',
                       'не заменяет тариф, договор'):
            self.assertIn(phrase, self.air)
        for url in ('https://www.iata.org/en/publications/newsletters/iata-knowledge-hub/air-cargo-tariffs-and-rules-what-you-need-to-know/',
                    'https://www.dhl.com/discover/en-za/ship-with-dhl/start-shipping/chargeable-weight--why-your-parcel-costs-more-than-its-weigh'):
            self.assertIn(f'href="{url}"', self.air)
        self.assertIn('IATA: общий пример', self.air)
        self.assertIn('DHL Express в ЮАР', self.air)

    def test_gs1_not_attributed_the_carrier_tariff_method(self):
        section = element(self.network, 'section', 'packaging-protection')
        h3 = section.index('<h3>Габариты, тариф и неопределённость</h3>')
        excerpt = section[h3:]
        self.assertIn('GS1: измерение упаковки</a> — не источник тарифной методики', excerpt)
        self.assertIn('DHL Express в ЮАР</a> описывает сравнение', excerpt)
        self.assertIn('округление и повреждения здесь условные', excerpt)
        self.assertIn('при условном округлении вверх до целого килограмма', excerpt)

    def test_independent_examples_and_navigation_do_not_imply_book_reading(self):
        toc = element(self.html, 'section', 'chapters')
        for anchor, numbers, network_anchor in (
                ('capacity-allocation-model', (8, 127, 140), 'capacity-planning'),
                ('air-chargeable-weight', (21, 55, 117), 'freight-modes')):
            with self.subTest(anchor=anchor):
                practice = element(self.html, 'article', anchor)
                self.assertEqual(self.html.count(f'id="{anchor}"'), 1)
                self.assertIn(f'href="#{anchor}"', toc)
                self.assertEqual(self.wiki.count(f'href="scm-reading-practice.html#{anchor}"'), 1)
                self.assertIn(f'href="scm-network-operations.html#{network_anchor}"', practice)
                self.assertIn(f'href="scm-reading-practice.html#{anchor}"',
                              element(self.network, 'section', network_anchor))
                for number in numbers:
                    self.assertIn(f'href="#book-{number}"', practice)
                    self.assertIn(f'href="#{anchor}"', card(self.html, number))
                    self.assertIn(f'#{anchor}', self.queue[number]['ссылки_из_карточки'])
                    self.assertEqual(self.queue[number]['проверка_полного_содержания'], 'не подтверждена')
        self.assertIn('не является их пересказом', self.air)
        self.assertIn('полные тексты книг не изучены', self.air)

    def test_publisher_fragment_review_does_not_claim_completed_chapters(self):
        for number in (8, 12, 16, 18, 21, 23, 43, 129, 136):
            with self.subTest(number=number):
                self.assertTrue(self.review[number]['примечание'])
                self.assertEqual(self.queue[number]['проверка_полного_содержания'], 'не подтверждена')
        for number in (12, 16, 18, 21, 23, 43, 136):
            self.assertRegex(card(self.html, number).lower(), r'главы(?: и кейсы)? не изучены', f'book {number}')
        self.assertIn('авторы глав 4 и 10 не полностью совпадают', card(self.html, 16))
        self.assertIn('название главы 3 в PDF отличается', card(self.html, 136))
        self.assertIn('в выходных данных указаны ISBN paperback 9781789662627', card(self.html, 129))


if __name__ == '__main__':
    unittest.main()
