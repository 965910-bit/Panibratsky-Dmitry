import csv
from decimal import Decimal
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


def element(html, tag, anchor):
    found = re.search(fr'<{tag}\b[^>]*\bid="{re.escape(anchor)}"[^>]*>.*?</{tag}>', html, re.S)
    if not found:
        raise AssertionError(f'missing {tag}#{anchor}')
    return found.group()


class AdditionalBookPracticesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reading = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8')
        cls.wiki = (ROOT / 'wiki.html').read_text(encoding='utf-8')
        cls.network = (ROOT / 'scm-network-operations.html').read_text(encoding='utf-8')
        with (ROOT / 'audit/КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv').open(encoding='utf-8', newline='') as f:
            cls.queue = {int(row['номер']): row for row in csv.DictReader(f)}

    def test_ledger_signature_receipt_and_unknowns_are_distinct(self):
        text = element(self.reading, 'article', 'ledger-evidence-boundaries')
        self.assertEqual(96 + 4, 100)
        self.assertEqual(58 + 2, 60)
        self.assertEqual(60 + 36, 96)
        self.assertEqual(36 + 4, 40)
        self.assertEqual(Decimal(58) / 100, Decimal('.58'))
        for phrase in ('96 / 100 = 96%', '58 / 60 ≈ 96,7%', '58 / 100 = 58%',
                       'Документ приёмки не равен непосредственному наблюдению груза',
                       'не доказывает происхождение или качество',
                       'не равно доказанному мошенничеству',
                       'https://csrc.nist.gov/pubs/ir/8202/final'):
            self.assertIn(phrase, text)

    def test_workload_capacity_is_not_proof_of_safe_scheduling(self):
        text = element(self.reading, 'article', 'workload-change-capacity')
        self.assertEqual(6 * 8, 48)
        self.assertEqual(34 + 8 + 8, 50)
        self.assertEqual(50 - 48, 2)
        for phrase in ('6 × 8 = 48 человеко-часов', '34 + 8 + 8 = 50 человеко-часов',
                       'не фактическая производительность', 'проверка не завершена',
                       'не доказывает благополучие работников',
                       'не сокращайте обязательные меры безопасности'.capitalize(),
                       'https://www.hse.gov.uk/stress/standards/overview.htm'):
            self.assertIn(phrase, text)

    def test_empty_distance_and_tonne_kilometres_use_different_bases(self):
        text = element(self.reading, 'article', 'empty-distance-and-load')
        self.assertEqual(Decimal(100) / 200, Decimal('.5'))
        self.assertEqual(Decimal(20) / 200, Decimal('.1'))
        self.assertEqual((10 * 100, 10 * 180), (1000, 1800))
        for phrase in ('100 / 200 = 50%', '20 / 200 = 10%', '10 × 100 = 1 000 т·км',
                       '10 × 180 = 1 800 т·км', '40 процентных пунктов',
                       'не 40% экономии топлива', 'статус части километров неизвестен',
                       'https://ec.europa.eu/eurostat/cache/metadata/en/road_go_esms.htm'):
            self.assertIn(phrase, text)

    def test_survey_bounds_are_not_a_confidence_interval_or_population_estimate(self):
        text = element(self.reading, 'article', 'customer-survey-coverage')
        self.assertEqual(30 + 10, 40)
        self.assertEqual(40 + 160, 200)
        self.assertEqual(Decimal(30) / 40, Decimal('.75'))
        self.assertEqual(Decimal(30) / 200, Decimal('.15'))
        self.assertEqual(Decimal(30 + 160) / 200, Decimal('.95'))
        for phrase in ('40 / 200 = 20%', '30 / 40 = 75%', '30 / 200 = 15%',
                       '(30 + 160) / 200 = 95%', 'все 200 приглашений относятся к разным подходящим клиентам',
                       'не доверительный интервал и не оценка всех клиентов',
                       'не восстанавливает мнения неответивших', 'https://aapor.org/response-rates/'):
            self.assertIn(phrase, text)

    def test_internal_transfer_does_not_change_consolidated_cost(self):
        text = element(self.reading, 'article', 'collaboration-cost-allocation')
        self.assertEqual(1000 + 700, 1700)
        self.assertEqual(900 + 500 + 150, 1550)
        a_before_transfer, b_before_transfer, transfer = 900 + 150, 500, 100
        self.assertEqual((a_before_transfer - transfer, b_before_transfer + transfer), (950, 600))
        self.assertEqual(950 + 600, 1550)
        self.assertEqual((1000 - 950) + (700 - 600), 1700 - 1550)
        for phrase in ('900 + 500 + 150 = 1 550', 'внутренний платёж нельзя прибавлять второй раз',
                       'не гарантирует экономию', 'не доказаны',
                       'ограничения конкурентного права',
                       'https://documents1.worldbank.org/curated/en/099200003142222613/pdf/P17230501783ad0470bcb501f9d81317eda.pdf'):
            self.assertIn(phrase, text)

    def test_cash_repayment_and_minimum_are_in_the_correct_month(self):
        text = element(self.reading, 'article', 'cash-plan-repayment')
        cash = 600
        ends = []
        for month in range(1, 5):
            cash -= 90
            if month == 3:
                cash -= 120
            ends.append(cash)
        self.assertEqual(ends, [510, 420, 210, 120])
        self.assertEqual(600 - 5 * 90, 150)
        self.assertGreaterEqual(ends[2], 150)
        self.assertLess(ends[3], 150)
        for phrase in ('510, 420, 210 и 120 тыс.', 'в эти 90 тыс. не входит',
                       'Значения внутри месяца неизвестны', 'не является отчётом по IAS 7',
                       'для первого года более подробный поквартальный или помесячный прогноз',
                       'https://www.sba.gov/counseling/plan-your-business/#business-plan',
                       'https://www.ifrs.org/issued-standards/list-of-standards/ias-7-statement-of-cash-flows/'):
            self.assertIn(phrase, text)

    def test_navigation_book_cards_queue_and_humanitarian_edition(self):
        cases = (
            ('ledger-evidence-boundaries', 'direction-digital', 'epcis-traceability', (78, 114, 142)),
            ('workload-change-capacity', 'direction-change', 'shift-skills-matrix', (48, 65, 67, 71, 86, 88, 105)),
            ('empty-distance-and-load', 'direction-international', 'vehicle-route-planning', (57, 60, 115, 135)),
            ('customer-survey-coverage', 'direction-adjacent', 'customer-complaint-sla', (31, 73, 74, 119, 122)),
            ('collaboration-cost-allocation', 'direction-sustainable', 'collaborative-replenishment', (35, 61, 62, 110, 111, 112)),
            ('cash-plan-repayment', 'direction-adjacent', 'investment-business-case', (12, 111, 138)),
        )
        toc = element(self.reading, 'section', 'chapters')
        for anchor, direction, neighbor, books in cases:
            with self.subTest(anchor=anchor):
                article = element(self.reading, 'article', anchor)
                self.assertEqual(self.reading.count(f'id="{anchor}"'), 1)
                self.assertIn(f'href="#{anchor}"', toc)
                self.assertIn(f'href="#{anchor}"', element(self.reading, 'section', direction))
                self.assertEqual(self.wiki.count(f'href="scm-reading-practice.html#{anchor}"'), 1)
                self.assertIn(f'href="scm-network-operations.html#{neighbor}"', article)
                self.assertIn(f'href="scm-reading-practice.html#{anchor}"', element(self.network, 'section', neighbor))
                for number in books:
                    self.assertIn(f'href="#book-{number}"', article)
                    self.assertIn(f'href="#{anchor}"', element(self.reading, 'li', f'book-{number}'))
                    self.assertIn(f'#{anchor}', self.queue[number]['ссылки_из_карточки'])
                    self.assertEqual(self.queue[number]['проверка_полного_содержания'], 'не подтверждена')
        article = element(self.reading, 'article', 'humanitarian-allocation')
        self.assertIn('href="#book-82"', article)
        self.assertIn('не пересказ книг', article)
        self.assertIn('href="#humanitarian-allocation"', element(self.reading, 'li', 'book-82'))
        self.assertIn('#humanitarian-allocation', self.queue[82]['ссылки_из_карточки'])
        self.assertIn('2027', element(self.reading, 'li', 'book-82'))


class RemainingCatalogPracticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reading = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8')
        cls.wiki = (ROOT / 'wiki.html').read_text(encoding='utf-8')
        cls.network = (ROOT / 'scm-network-operations.html').read_text(encoding='utf-8')
        with (ROOT / 'audit/КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv').open(encoding='utf-8', newline='') as f:
            cls.queue = {int(row['номер']): row for row in csv.DictReader(f)}

    def test_two_asset_states_depend_on_joint_movement(self):
        text = element(self.reading, 'article', 'portfolio-common-movement')
        investment, loss, gain = Decimal(50), Decimal('.8'), Decimal('1.2')
        self.assertEqual(investment * loss + investment * gain, 100)
        self.assertEqual(investment * loss * 2, 80)
        self.assertEqual(investment * gain * 2, 120)
        self.assertEqual((80 + 120) / 2, 100)
        for phrase in ('40 + 60 = 100', '40 + 40 = 80', '60 + 60 = 120',
                       'одинаково вероятных состояния', 'не персональная инвестиционная рекомендация',
                       'не гарантируют будущую', 'не является её пересказом'):
            self.assertIn(phrase, text)
        self.assertIn('https://www.investor.gov/introduction-investing/investing-basics/save-and-invest/diversify-your-investments', text)

    def test_feedback_sample_cannot_determine_personal_ability_or_compensation(self):
        text = element(self.reading, 'article', 'feedback-incentive-evidence')
        self.assertEqual(6 + 2 + 2, 10)
        self.assertEqual(Decimal(6) / 8, Decimal('.75'))
        self.assertEqual(Decimal(6) / 10, Decimal('.6'))
        for phrase in ('6 / 8 = 75%', '6 / 10 = 60%', 'не объявляют автоматически',
                       'не являются оценкой способностей', 'не определяет зарплату',
                       'не дают оснований делать выводы о работе мозга',
                       'https://www.acas.org.uk/performance-management'):
            self.assertIn(phrase, text)

    def test_training_formats_need_accessible_alternatives_and_followup(self):
        text = element(self.reading, 'article', 'immersive-training-comparison')
        self.assertEqual(Decimal(16) / 20, Decimal('.8'))
        self.assertEqual((Decimal(100) / 20, Decimal(160) / 20), (5, 8))
        for phrase in ('16 / 20 = 80%', '100 / 20 = 5 тыс.', '160 / 20 = 8 тыс.',
                       'не доказывают одинаковую эффективность', 'равноценную альтернативу',
                       'а не одним тестом', 'не набор обязательных базовых требований',
                       'https://www.w3.org/TR/xaur/'):
            self.assertIn(phrase, text)

    def test_career_evidence_is_not_a_personal_score_or_hiring_probability(self):
        text = element(self.reading, 'article', 'career-skill-evidence')
        self.assertEqual(2 + 1 + 1 + 1, 5)
        self.assertEqual(Decimal(2) / 5, Decimal('.4'))
        for phrase in ('2 + 1 + 1 + 1 = 5', '2 / 5 = 40%', 'не вероятность трудоустройства',
                       'не описывает опыт конкретного человека', 'без разрешения',
                       'не заменяют обязательный допуск',
                       'https://nationalcareers.service.gov.uk/careers-advice/identifying-skills-and-upskilling'):
            self.assertIn(phrase, text)

    def test_last_practices_and_earlier_subject_links_are_bidirectional(self):
        cases = (
            ('portfolio-common-movement', 'direction-adjacent', 'investment-business-case', (72,)),
            ('feedback-incentive-evidence', 'direction-adjacent', 'shift-skills-matrix', (32, 68, 69, 89, 101)),
            ('immersive-training-comparison', 'direction-change', 'change-implementation-project', (104,)),
            ('career-skill-evidence', 'direction-adjacent', 'shift-skills-matrix', (85, 106)),
        )
        for anchor, direction, neighbor, books in cases:
            with self.subTest(anchor=anchor):
                article = element(self.reading, 'article', anchor)
                self.assertEqual(self.reading.count(f'id="{anchor}"'), 1)
                self.assertIn(f'href="#{anchor}"', element(self.reading, 'section', 'chapters'))
                self.assertIn(f'href="#{anchor}"', element(self.reading, 'section', direction))
                self.assertEqual(self.wiki.count(f'href="scm-reading-practice.html#{anchor}"'), 1)
                self.assertIn(f'href="scm-network-operations.html#{neighbor}"', article)
                self.assertIn(f'href="scm-reading-practice.html#{anchor}"', element(self.network, 'section', neighbor))
                for n in books:
                    self.assertIn(f'href="#book-{n}"', article)
                    self.assertIn(f'href="#{anchor}"', element(self.reading, 'li', f'book-{n}'))
                    self.assertIn(f'#{anchor}', self.queue[n]['ссылки_из_карточки'])
                    self.assertEqual(self.queue[n]['проверка_полного_содержания'], 'не подтверждена')
        self.assertIn('href="#capacity-allocation-model"', element(self.reading, 'li', 'book-1'))
        self.assertIn('href="#book-1"', element(self.reading, 'article', 'capacity-allocation-model'))
        self.assertIn('href="scm-network-operations.html#continuity"', element(self.reading, 'li', 'book-41'))
        self.assertIn('href="scm-reading-practice.html#book-41"', element(self.network, 'section', 'continuity'))
        self.assertIn('href="#packaging-tradeoff"', element(self.reading, 'li', 'book-91'))
        self.assertIn('href="#book-91"', element(self.reading, 'article', 'packaging-tradeoff'))

    def test_all_catalog_cards_have_a_resolvable_local_fragment_without_claiming_reading(self):
        from html.parser import HTMLParser
        from urllib.parse import unquote, urlsplit

        class Anchors(HTMLParser):
            def __init__(self):
                super().__init__()
                self.ids = set()

            def handle_starttag(self, tag, attrs):
                self.ids.update(value for key, value in attrs if key == 'id' and value)

        cache = {}
        missing = []
        for number, row in self.queue.items():
            found = False
            for href in row['ссылки_из_карточки'].split(' | '):
                parsed = urlsplit(href)
                if parsed.scheme or parsed.netloc or not parsed.fragment or parsed.query:
                    continue
                if parsed.path and (not parsed.path.startswith('scm-') or '/' in parsed.path):
                    continue
                anchor = unquote(parsed.fragment)
                if anchor.startswith('book-') or anchor in {'catalog', 'chapters'}:
                    continue
                page = ROOT / (parsed.path or 'scm-reading-practice.html')
                if page not in cache:
                    parser = Anchors()
                    parser.feed(page.read_text(encoding='utf-8'))
                    cache[page] = parser.ids
                if anchor in cache[page]:
                    found = True
                    break
            if not found:
                missing.append(number)
            self.assertEqual(row['проверка_полного_содержания'], 'не подтверждена')
        self.assertEqual(len(self.queue), 144)
        self.assertEqual(missing, [], 'A local anchor is navigation, not proof of coverage or reading')


if __name__ == '__main__':
    unittest.main()
