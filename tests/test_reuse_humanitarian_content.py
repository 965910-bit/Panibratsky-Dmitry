import csv
from decimal import Decimal
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


def article(html, anchor):
    found = re.search(fr'<article id="{re.escape(anchor)}".*?</article>', html, re.S)
    if not found:
        raise AssertionError(f'No article {anchor}')
    return found.group()


def card(html, number):
    found = re.search(fr'<li id="book-{number}">.*?</li>', html, re.S)
    if not found:
        raise AssertionError(f'No book {number}')
    return found.group()


class ReuseHumanitarianContentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8')
        cls.reuse = article(cls.html, 'returnable-packaging-economics')
        cls.humanitarian = article(cls.html, 'humanitarian-allocation')
        cls.wiki = (ROOT / 'wiki.html').read_text(encoding='utf-8')

    def test_packaging_cohort_reconciles_and_unknown_is_not_lost(self):
        first = (80, 5, 10, 5)  # ready, repair, unconfirmed, scrapped
        second = (64, 8, 4, 4)
        self.assertEqual(sum(first), 100)
        self.assertEqual(sum(second), first[0])
        self.assertEqual(64 + first[1] + second[1] + first[2] + second[2] + first[3] + second[3], 100)
        self.assertEqual(sum((100, 80, 64)), 244)
        for phrase in ('80 / 100 = 80%', '64 / 80 = 80%', '100 + 80 + 64 = 244',
                       '64 у получателя + 13 в ремонте + 14 с неподтверждённым возвратом + 9 списаны = 100',
                       'Неизвестное местонахождение не равно доказанной утрате',
                       'он не является гарантированным сроком службы или средним числом завершённых возвратных циклов',
                       'Доля готовых к повтору не равна доле физически возвращённых'):
            self.assertIn(phrase, self.reuse)

    def test_cost_comparison_and_first_integer_threshold(self):
        purchase, processing, repeats, shipments, single_cost = 50, 3, 80 + 64, 244, 10
        reusable = 100 * purchase + repeats * processing
        disposable = shipments * single_cost
        self.assertEqual((reusable, disposable, reusable - disposable), (5432, 2440, 2992))
        self.assertEqual((Decimal(reusable) / Decimal(shipments)).quantize(Decimal('0.01')), Decimal('22.26'))
        def future_reusable(n):
            return 100 * purchase + (n - 100) * processing
        self.assertGreaterEqual(future_reusable(671), 671 * single_cost)
        self.assertLess(future_reusable(672), 672 * single_cost)
        self.assertEqual((future_reusable(672), 672 * single_cost), (6716, 6720))
        for phrase in ('5 432', '2 440', '2 992', '≈ 22,26', 'при целом N = 672',
                       '6 716 против 6 720', 'не прогноз окупаемости',
                       'затраты на необработанные и неиспользованные возвраты, ремонт и дополнительные рейсы не оценены, а не подтверждены как нулевые',
                       'финансовая экономия не равна экологическому результату'):
            self.assertIn(phrase, self.reuse)

    def test_humanitarian_reservations_in_transit_and_receipt_reconcile(self):
        arrivals, damaged, unchecked, previously_reserved = 1000, 20, 80, 100
        available = arrivals - damaged - unchecked - previously_reserved
        need = (500, 300, 200)
        allocations = tuple(available * n // sum(need) for n in need)
        delivered = (380, 200, 100)
        in_transit = (20, 40, 0)
        held_for_c = 60
        self.assertEqual((available, allocations, sum(allocations)), (800, (400, 240, 160), 800))
        self.assertEqual((delivered[0] + in_transit[0], delivered[1] + in_transit[1],
                          delivered[2] + held_for_c), allocations)
        self.assertEqual(damaged + unchecked + previously_reserved + held_for_c + sum(in_transit) + sum(delivered), arrivals)
        self.assertEqual(sum(need) - sum(delivered), 320)
        self.assertEqual(sum(need) - sum(delivered) - sum(in_transit) - held_for_c, 200)
        for phrase in ('1 000 − 20 − 80 − 100 = 800', 'A — 400, B — 240, C — 160',
                       '20 заблокированы + 80 на проверке + 100 прежний резерв + 60 резерв C + 60 в пути + 680 получены пунктами = 1 000',
                       '380 + 200 + 100 = 680', 'непокрытая на этом срезе потребность — 320',
                       'Поставка в пункт не доказывает получение каждым человеком',
                       'не общая норма распределения помощи', 'не задаёт приведённую формулу',
                       'оценки могут пропускать людей', 'с участием затронутых людей'):
            self.assertIn(phrase, self.humanitarian)

    def test_sources_are_linked_and_the_scope_is_not_attributed_to_books(self):
        for url in ('https://archive.epa.gov/epa/statelocalclimate/industrial-packaging-prevention-and-reuse-project.html',
                    'https://archive.epa.gov/wastes/conserve/tools/stewardship/web/pdf/tomato-packaging-assessment.pdf',
                    'https://wedocs.unep.org/server/api/core/bitstreams/980e2d43-c3e2-4f2e-8e79-1d8cfc748981/content'):
            self.assertIn(f'href="{url}"', self.reuse)
        for url in ('https://www.ifrc.org/our-promise/do-good/code-conduct-movement-ngos',
                    'https://log.logcluster.org/en/general-storage-guidelines'):
            self.assertIn(f'href="{url}"', self.humanitarian)
        for phrase in ('не является ISO-совместимым LCA', 'численные пороги нельзя переносить на транспортную тару',
                       'не пересказывает книги'):
            self.assertIn(phrase, self.reuse)
        self.assertIn('не пересказ книги', self.humanitarian)

    def test_navigation_books_and_machine_readable_queue(self):
        for anchor in ('returnable-packaging-economics', 'humanitarian-allocation'):
            self.assertEqual(self.html.count(f'id="{anchor}"'), 1)
            self.assertEqual(self.wiki.count(f'href="scm-reading-practice.html#{anchor}"'), 1)
            toc = re.search(r'<section id="chapters">.*?</section>', self.html, re.S).group()
            self.assertIn(f'href="#{anchor}"', toc)
        for number, anchor in ((18, 'humanitarian-allocation'), (83, 'humanitarian-allocation'),
                               (94, 'returnable-packaging-economics'), (97, 'returnable-packaging-economics'),
                               (143, 'returnable-packaging-economics')):
            with self.subTest(number=number):
                self.assertIn(f'href="#{anchor}"', card(self.html, number))
                with (ROOT / 'audit/КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv').open(encoding='utf-8', newline='') as f:
                    row = next(row for row in csv.DictReader(f) if row['номер'] == str(number))
                self.assertIn(f'#{anchor}', row['ссылки_из_карточки'])
                self.assertEqual(row['проверка_полного_содержания'], 'не подтверждена')
        network = (ROOT / 'scm-network-operations.html').read_text(encoding='utf-8')
        advanced = (ROOT / 'scm-advanced-practice.html').read_text(encoding='utf-8')
        self.assertIn('href="scm-reading-practice.html#returnable-packaging-economics"', network)
        self.assertIn('href="scm-reading-practice.html#humanitarian-allocation"', advanced)

    def test_recent_catalog_checks_do_not_assert_full_reading(self):
        expected = {
            23: ('1-е изд., 2018', '9780749481247'),
            46: ('1-е изд., 2020', '9781789660777'),
            47: ('1-е изд., 2020', '9781789663259'),
            66: ('6-е изд., 2024', '9781398612853'),
            83: ('4-е изд., 2022', '9781398607149'),
            93: ('1-е изд., 2018', '9780749478452'),
            94: ('1-е изд., 2018', '9780749481704'),
            96: ('1-е изд., 2020', '9781789662467'),
            97: ('1-е изд., 2021', '9781789668230'),
            116: ('3-е изд., 2022', '9781398602250'),
            121: ('2-е изд., 2024', '9781398617926'),
            125: ('4-е изд., 2023', '9781398613218'),
            128: ('1-е изд., 2026', '9781398624092'),
            129: ('1-е изд., 2021', '9781789662627'),
            140: ('1-е изд., 2021', '9781789660739'),
            143: ('1-е изд., 2025', '9781398620674'),
            144: ('3-е изд., 2015', '9780749471859'),
        }
        for number, (edition, ean) in expected.items():
            with self.subTest(number=number):
                text = card(self.html, number)
                self.assertIn(edition, text)
                self.assertIn(ean, text)
                self.assertRegex(text.lower(), r'полный текст (?:книги|кейсов) не изучен', msg=f'book {number}')
        text = card(self.html, 97)
        self.assertIn('9781789668216', text)
        self.assertIn('Blackwell’s', text)
        self.assertIn('в показанной версии карточки EAN 9781789668230', text)


if __name__ == '__main__':
    unittest.main()
