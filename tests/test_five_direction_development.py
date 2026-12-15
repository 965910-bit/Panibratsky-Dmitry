import csv
from decimal import Decimal
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


def element(html, tag, anchor):
    match = re.search(fr'<{tag}\b[^>]*\bid="{re.escape(anchor)}"[^>]*>.*?</{tag}>', html, re.S)
    if not match:
        raise AssertionError(f'missing {tag}#{anchor}')
    return match.group()


class FiveDirectionDevelopmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reading = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8')
        cls.wiki = (ROOT / 'wiki.html').read_text(encoding='utf-8')
        with (ROOT / 'audit/КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv').open(encoding='utf-8', newline='') as f:
            cls.queue = {int(row['номер']): row for row in csv.DictReader(f)}

    def test_reconciliation_distinguishes_messages_unique_ids_and_physical_receipt(self):
        text = element(self.reading, 'article', 'integration-reconciliation')
        self.assertEqual(112 - 14, 98)
        self.assertEqual(96 + 2, 98)
        self.assertEqual(96 + 4, 100)
        self.assertEqual(96 - 5, 91)
        for phrase in ('96 / 100 = <strong>96%', 'не доля физически принятых поставок',
                       'У одной поставки может быть несколько разных событий',
                       'не доказательство физической приёмки', 'полные тексты книг и кейса не изучены',
                       'https://ref.gs1.org/standards/epcis/2.0.0/',
                       'https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/'):
            self.assertIn(phrase, text)

    def test_route_comparison_uses_compatible_fictional_factors_and_keeps_missing_leg_unknown(self):
        text = element(self.reading, 'article', 'multimodal-emissions-comparison')
        mass = Decimal(10)
        legs = [mass * 120 * Decimal('0.10'), mass * 500 * Decimal('0.03'), mass * 80 * Decimal('0.10')]
        road = mass * 700 * Decimal('0.10')
        self.assertEqual(legs, [120, 150, 80])
        self.assertEqual(sum(legs), 350)
        self.assertEqual(road, 700)
        self.assertEqual((road - sum(legs)) / road, Decimal('0.5'))
        for phrase in ('350 кг CO₂e', '700 кг CO₂e', 'известны только 270 кг',
                       'полный итог и сопоставление неизвестны',
                       'не пригодны для отчётности', 'не доказательство экологического преимущества',
                       'https://ghgprotocol.org/sites/default/files/standards_supporting/Chapter4.pdf'):
            self.assertIn(phrase, text)

    def test_follow_up_denominator_and_missing_observations(self):
        text = element(self.reading, 'article', 'training-follow-up-coverage')
        self.assertEqual(Decimal(16) / 32, Decimal('.5'))
        self.assertEqual(Decimal(24) / 32, Decimal('.75'))
        self.assertEqual(Decimal(24) / 40, Decimal('.6'))
        self.assertEqual(Decimal(24 + 8) / 40, Decimal('.8'))
        for phrase in ('тех же 32', '25 процентных пунктов', 'не доказывает',
                       'неизвестный исход, не успех и не провал',
                       '24 / 40 = <strong>60%', '(24 + 8) / 40 = <strong>80%',
                       'не доверительный интервал',
                       'https://www.cdc.gov/training-development/php/about/evaluate-training-measuring-effectiveness.html'):
            self.assertIn(phrase, text)

    def test_lcl_tariff_minimum_is_explicit_and_fees_not_assumed(self):
        text = element(self.reading, 'article', 'lcl-weight-measurement')
        volume = 3 * Decimal('1.2') * 1 * 1
        self.assertEqual(volume, Decimal('3.6'))
        self.assertEqual(max(Decimal('1.8'), volume, Decimal(2)) * 60, 216)
        self.assertEqual(max(Decimal('.9'), Decimal('.4'), Decimal(2)) * 60, 120)
        for phrase in ('условное правило тарификации', 'не равенство массы и объёма',
                       'фрахт равен <strong>216', 'фрахт равен <strong>120',
                       'прочие сборы и налоги не определены',
                       'не тариф и не счёт', 'https://www.maersk.com/support/glossaries/shipping-terms'):
            self.assertIn(phrase, text)

    def test_waste_denominators_and_safety_boundary(self):
        text = element(self.reading, 'article', 'hospitality-waste-measurement')
        a, b = Decimal(24 + 36), Decimal(20 + 28)
        self.assertEqual((a, b), (60, 48))
        self.assertEqual(a * 1000 / 1000, 60)
        self.assertEqual(b * 1000 / 800, 60)
        self.assertEqual((a - b) / a, Decimal('.2'))
        self.assertEqual((Decimal(36) * 1000 / 1000, Decimal(28) * 1000 / 800), (36, 35))
        for phrase in ('Общий вес снизился на 20%', 'показатель на порцию в этом примере не изменился',
                       'не оправдывает использование сомнительных или небезопасных продуктов',
                       'показатель на порцию не определён',
                       'https://openknowledge.fao.org/server/api/core/bitstreams/7068d8a5-1430-41ea-b9fc-63004075150d/content',
                       'https://www.who.int/news-room/fact-sheets/detail/food-safety'):
            self.assertIn(phrase, text)

    def test_common_supplier_dependency_probabilities_are_conditional(self):
        text = element(self.reading, 'article', 'shared-supplier-risk')
        common, residual = Decimal('.02'), Decimal('.03')
        both = common + (1 - common) * residual * residual
        marginal = common + (1 - common) * residual
        self.assertEqual(both, Decimal('.020882'))
        self.assertEqual(marginal, Decimal('.0494'))
        self.assertEqual(marginal * marginal * 100, Decimal('.24403600'))
        for phrase in ('условно независимы', '0,020882', '2,0882%', '0,244%',
                       'не оценка реальной цепи', 'фактических данных',
                       'https://www.nist.gov/news-events/news/2022/05/nist-updates-cybersecurity-guidance-supply-chain-risk-management'):
            self.assertIn(phrase, text)

    def test_recruitment_pending_applications_and_distinct_denominators(self):
        text = element(self.reading, 'article', 'recruitment-funnel-evidence')
        self.assertEqual(60 + 20 + 20, 100)
        self.assertEqual(Decimal(5) / 20, Decimal('.25'))
        self.assertEqual(Decimal(4) / 5, Decimal('.8'))
        for phrase in ('5 / 20 = 25%', '4 / 5 = 80%', 'ещё ожидают рассмотрения',
                       'не является окончательной воронкой', 'не показывают качество найма',
                       'не является универсальным юридическим заключением',
                       'https://www.ilo.org/resource/ilos-2016-general-principles-and-operational-guidelines-fair-recruitment'):
            self.assertIn(phrase, text)

    def test_safety_rate_and_leading_measure_are_distinct(self):
        text = element(self.reading, 'article', 'safety-exposure-measures')
        self.assertEqual(Decimal(8) / 200000 * 200000, 8)
        self.assertEqual(Decimal(6) / 100000 * 200000, 12)
        self.assertEqual((Decimal(8) - 6) / 8, Decimal('.25'))
        self.assertEqual((Decimal(12) - 8) / 8, Decimal('.5'))
        self.assertEqual(Decimal(12) / 20, Decimal('.6'))
        for phrase in ('Число случаев уменьшилось на 25%', 'частота выросла на 50%',
                       'не подтверждает своевременность или эффективность',
                       'не являются данными OSHA', 'https://www.osha.gov/safety-management/program-evaluation'):
            self.assertIn(phrase, text)

    def test_topics_book_cards_queue_and_related_pages_are_bidirectionally_linked(self):
        cases = (
            ('integration-reconciliation', 'direction-digital', (33, 93, 142), 'scm-network-operations.html', 'section', 'integration-events'),
            ('multimodal-emissions-comparison', 'direction-sustainable', (7, 40, 75, 144), 'scm-sustainable-practice.html', 'article', 'emissions'),
            ('training-follow-up-coverage', 'direction-change', (28, 87, 103, 121), 'scm-improvement-practice.html', 'article', 'change'),
            ('lcl-weight-measurement', 'direction-international', (23, 55, 95, 96), 'scm-network-operations.html', 'section', 'freight-modes'),
            ('hospitality-waste-measurement', 'direction-adjacent', (15, 54, 90, 131), 'scm-sector-cases.html', 'article', 'food'),
            ('shared-supplier-risk', 'direction-sustainable', (6, 63, 125, 126), 'scm-network-operations.html', 'section', 'supplier-concentration'),
            ('recruitment-funnel-evidence', 'direction-adjacent', (84, 108, 120, 132), 'scm-network-operations.html', 'section', 'shift-skills-matrix'),
            ('safety-exposure-measures', 'direction-adjacent', (47, 58, 100, 134), 'scm-network-operations.html', 'section', 'loading-dock-safety'),
        )
        toc = element(self.reading, 'section', 'chapters')
        for anchor, direction, books, other_page, tag, other_anchor in cases:
            with self.subTest(anchor=anchor):
                practice = element(self.reading, 'article', anchor)
                self.assertEqual(self.reading.count(f'id="{anchor}"'), 1)
                self.assertIn(f'href="#{anchor}"', toc)
                self.assertIn(f'href="#{anchor}"', element(self.reading, 'section', direction))
                self.assertEqual(self.wiki.count(f'href="scm-reading-practice.html#{anchor}"'), 1)
                self.assertIn(f'href="{other_page}#{other_anchor}"', practice)
                related = element((ROOT / other_page).read_text(encoding='utf-8'), tag, other_anchor)
                self.assertIn(f'href="scm-reading-practice.html#{anchor}"', related)
                for book in books:
                    card = element(self.reading, 'li', f'book-{book}')
                    self.assertIn(f'href="#book-{book}"', practice)
                    self.assertIn(f'href="#{anchor}"', card)
                    self.assertIn(f'#{anchor}', self.queue[book]['ссылки_из_карточки'])
                    self.assertEqual(self.queue[book]['проверка_полного_содержания'], 'не подтверждена')
        for book in (40, 54, 93, 95, 121):
            self.assertIn('веб-оглавление', self.queue[book]['примечание_к_проверке_карточки'])
            self.assertIn('главы', self.queue[book]['примечание_к_проверке_карточки'])


if __name__ == '__main__':
    unittest.main()
