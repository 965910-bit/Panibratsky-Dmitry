import csv
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import book_coverage_queue as queue


class BookQueueTests(unittest.TestCase):
    def test_catalog_items_are_preserved_and_not_claimed_complete(self):
        p = queue.CatalogParser()
        p.feed((ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8'))
        self.assertEqual([e['id'] for e in p.entries], list(range(1, 145)))
        self.assertIn('E-Logistics', p.entries[141]['title'])
        with (ROOT / 'audit/КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv').open(encoding='utf-8') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 144)
        self.assertTrue(all(row['проверка_полного_содержания'] == 'не подтверждена' for row in rows))
        for entry, row in zip(p.entries, rows):
            self.assertEqual(row['номер'], str(entry['id']))
            self.assertEqual(row['идентификация_по_каталогу'], entry['title'])
            self.assertEqual(row['карточка_на_сайте'], f'scm-reading-practice.html#book-{entry["id"]}')
            self.assertEqual(row['ссылки_из_карточки'], ' | '.join(entry['links']))

    def test_catalog_document_has_single_body_and_html_closing_tags(self):
        html = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8')
        self.assertEqual(len(re.findall(r'</body\s*>', html, re.I)), 1)
        self.assertEqual(len(re.findall(r'</html\s*>', html, re.I)), 1)
        self.assertRegex(html.rstrip(), r'</body>\s*</html>$')

    def test_selected_excerpt_records_match_observed_book_identities(self):
        parser = queue.CatalogParser()
        parser.feed((ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8'))
        reviews = queue.read_review_ledger(queue.LEDGER)
        excerpts = queue.read_excerpt_ledger(queue.EXCERPT_LEDGER)
        # Regression: these eight pages were once assigned by a guessed number.
        # Match the exact observed publisher URL, catalog identity and review scope.
        expected = {
            75: ('The Road to Zero Emissions', 'the-road-to-zero-emissions-9781789665604', 'предисловие'),
            81: ('Urban Logistics', 'urban-logistics-9780749478711', 'городские доставки'),
            90: ('Introduction to Hospitality and Tourism Management', 'introduction-to-hospitality-and-tourism-management-9781398622258', 'гостеприимство'),
            92: ('Integrating Blockchain into Supply Chain Management', 'integrating-blockchain-into-supply-chain-management-9780749498269', 'блокчейна'),
            100: ('Health and Safety at Work', 'health-and-safety-at-work-9780749478179', 'безопасность'),
            110: ('Collaborative Principles for Better Supply Chain Practice', 'collaborative-principles-for-better-supply-chain-practice-9780749480493', 'сотрудничество'),
            120: ('Designing for Diversity', 'designing-for-diversity-9781398618084', 'лидерства'),
            125: ('Supply Chain Risk Management', 'supply-chain-risk-management-9781398613218', 'риски'),
        }
        for number, (title, suffix, keyword) in expected.items():
            with self.subTest(number=number):
                self.assertIn(title, parser.entries[number - 1]['title'])
                url = reviews[number]['просмотренная_карточка_издателя']
                self.assertTrue(url.endswith('/' + suffix))
                self.assertIn(url, excerpts[number]['источники'].split(' | '))
                self.assertIn(keyword, excerpts[number]['объём_просмотра'].lower())
                self.assertTrue(excerpts[number]['границы_проверки'])

    def test_card_review_ledger_is_explicit_and_queue_is_reproducible(self):
        parser = queue.CatalogParser()
        parser.feed((ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8'))
        reviews = queue.read_review_ledger(queue.LEDGER)
        self.assertEqual(sorted(reviews), list(range(1, 145)))
        for entry in parser.entries:
            review = reviews[entry['id']]
            self.assertEqual(review['объём_проверки'], 'метаданные карточки')
            self.assertIn(review['просмотренная_карточка_издателя'], entry['links'])
        excerpts = queue.read_excerpt_ledger(queue.EXCERPT_LEDGER)
        self.assertEqual(queue.render_queue(parser.entries, reviews, excerpts).encode('utf-8'), queue.OUTPUT.read_bytes())
        rows = queue.queue_rows(parser.entries, reviews, excerpts)
        for number in (56, 97, 99, 101, 107, 118, 124, 130, 141, 142):
            self.assertTrue(rows[number - 1]['примечание_к_проверке_карточки'])
            self.assertEqual(rows[number - 1]['проверка_полного_содержания'], 'не подтверждена')

    def test_observed_card_lookup_requires_exact_unique_url_and_never_writes(self):
        reviews = queue.read_review_ledger(queue.LEDGER)
        url = reviews[92]['просмотренная_карточка_издателя']
        self.assertEqual(queue.identify_reviewed_card_url(url, reviews), 92)
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            queue.identify_reviewed_card_url(url + '/other', reviews)
        duplicated = dict(reviews)
        duplicated[999] = dict(reviews[92])
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            queue.identify_reviewed_card_url(url, duplicated)
        before = queue.OUTPUT.read_bytes()
        mtime = queue.OUTPUT.stat().st_mtime_ns
        result = subprocess.run([sys.executable, str(ROOT / 'scripts/book_coverage_queue.py'),
                                 '--identify-url', url], cwd=ROOT, capture_output=True,
                                text=True, check=True)
        identified = json.loads(result.stdout)
        self.assertEqual(identified['number'], 92)
        self.assertIn('Integrating Blockchain', identified['catalog_title'])
        self.assertEqual(identified['recorded_publisher_url'], url)
        self.assertEqual(queue.OUTPUT.read_bytes(), before)
        self.assertEqual(queue.OUTPUT.stat().st_mtime_ns, mtime)

    def test_web_contents_must_name_the_reviewed_card_as_a_source(self):
        parser = queue.CatalogParser()
        parser.feed((ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8'))
        reviews = queue.read_review_ledger(queue.LEDGER)
        excerpts = queue.read_excerpt_ledger(queue.EXCERPT_LEDGER)
        excerpts[1] = dict(excerpts[1], источники=reviews[2]['просмотренная_карточка_издателя'])
        with self.assertRaisesRegex(ValueError, 'Web contents source does not match reviewed card for book-1'):
            queue.queue_rows(parser.entries, reviews, excerpts)
        # Absence of a separate card-review record must not create one or erase
        # the independently recorded excerpt.
        del reviews[1]
        row = queue.queue_rows(parser.entries, reviews, excerpts)[0]
        self.assertEqual(row['объём_проверки_карточки'], 'не зафиксирован')
        self.assertIn('Веб-оглавление', row['объём_просмотренного_оглавления_или_фрагмента'])

    def test_missing_review_is_not_inferred_from_link(self):
        parser = queue.CatalogParser()
        parser.feed((ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8'))
        reviews = queue.read_review_ledger(queue.LEDGER)
        excerpts = queue.read_excerpt_ledger(queue.EXCERPT_LEDGER)
        del reviews[99]
        row = queue.queue_rows(parser.entries, reviews, excerpts)[98]
        self.assertEqual(row['объём_проверки_карточки'], 'не зафиксирован')
        self.assertEqual(row['просмотренная_карточка_издателя'], '')
        self.assertEqual(row['проверка_полного_содержания'], 'не подтверждена')
        reviews[99] = {'объём_проверки': 'метаданные карточки',
                       'просмотренная_карточка_издателя': 'https://www.koganpage.com/not-the-book',
                       'примечание': ''}
        with self.assertRaisesRegex(ValueError, 'missing from book-99'):
            queue.queue_rows(parser.entries, reviews, excerpts)

    def test_review_ledger_rejects_duplicate_and_invalid_entries(self):
        header = ','.join(queue.LEDGER_FIELDS) + '\n'
        valid = '1,https://www.koganpage.com/title-9781398613379,метаданные карточки,\n'
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / 'ledger.csv'
            file.write_text(header + valid, encoding='utf-8')
            self.assertEqual(list(queue.read_review_ledger(file)), [1])
            cases = ((header + valid + valid, 'Duplicate publisher-card review'),
                     (header + '1,https://example.com/book,метаданные карточки,\n', 'Invalid publisher-card URL'),
                     (header + '145,https://www.koganpage.com/book,метаданные карточки,\n', 'Invalid publisher-card review number'),
                     (header + '1,https://www.koganpage.com/book,полный текст,\n', 'Invalid review scope'))
            for content, expected_error in cases:
                with self.subTest(content=content):
                    file.write_text(content, encoding='utf-8')
                    with self.assertRaisesRegex(ValueError, expected_error):
                        queue.read_review_ledger(file)

    def test_excerpt_and_independent_material_are_separate_from_full_text(self):
        parser = queue.CatalogParser()
        parser.feed((ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8'))
        reviews = queue.read_review_ledger(queue.LEDGER)
        excerpts = queue.read_excerpt_ledger(queue.EXCERPT_LEDGER)
        rows = queue.queue_rows(parser.entries, reviews, excerpts)
        self.assertGreaterEqual(len(excerpts), 42)
        self.assertEqual(sum(row['объём_просмотренного_оглавления_или_фрагмента'] != 'не зафиксирован'
                             for row in rows), len(excerpts))
        self.assertTrue(all(row['самостоятельные_материалы_по_подписи_карточки'] != 'не зафиксированы'
                            for row in rows))
        self.assertIn('первого издания 2021 года', rows[7]['объём_просмотренного_оглавления_или_фрагмента'])
        self.assertIn('не каталожное второе', rows[7]['границы_проверки_текста'])
        self.assertIn('первого издания', rows[129]['границы_проверки_текста'])
        self.assertIn('не текст кейсов', rows[55]['границы_проверки_текста'])
        self.assertTrue(all(row['проверка_полного_содержания'] == 'не подтверждена' for row in rows))
        self.assertIn('supply-chain_01_tipi_', rows[7]['ссылки_из_карточки'])
        del excerpts[8]
        unrecorded = queue.queue_rows(parser.entries, reviews, excerpts)[7]
        self.assertEqual(unrecorded['объём_просмотренного_оглавления_или_фрагмента'], 'не зафиксирован')
        self.assertEqual(unrecorded['источники_просмотренного_текста'], '')
        self.assertIn('#capacity-allocation-model', unrecorded['самостоятельные_материалы_по_подписи_карточки'])
        self.assertEqual(unrecorded['проверка_полного_содержания'], 'не подтверждена')

    def test_summary_counts_only_recorded_evidence_and_never_rewrites_queue(self):
        original = queue.OUTPUT.read_bytes()
        original_mtime = queue.OUTPUT.stat().st_mtime_ns
        for options in (['--summary'], ['--check', '--summary']):
            with self.subTest(options=options):
                result = subprocess.run([sys.executable, str(ROOT / 'scripts/book_coverage_queue.py'), *options],
                                        cwd=ROOT, capture_output=True, text=True, check=True)
                summary = json.loads(result.stdout)
                self.assertEqual(summary['catalog_positions'], 144)
                self.assertEqual(summary['publisher_card_reviews_recorded'],
                                 len(queue.read_review_ledger(queue.LEDGER)))
                self.assertEqual(summary['contents_or_excerpt_reviews_recorded'],
                                 len(queue.read_excerpt_ledger(queue.EXCERPT_LEDGER)))
                self.assertEqual(summary['contents_or_excerpt_reviews_unrecorded'],
                                 len(summary['unrecorded_contents_or_excerpt_numbers']))
                self.assertEqual(summary['contents_or_excerpt_reviews_unrecorded'] +
                                 summary['contents_or_excerpt_reviews_recorded'], 144)
                self.assertEqual(summary['cards_with_labeled_independent_links'], 144)
                with queue.OUTPUT.open(encoding='utf-8', newline='') as f:
                    rows = list(csv.DictReader(f))
                targets = {target for row in rows
                           for target in row['самостоятельные_материалы_по_подписи_карточки'].split(' | ')
                           if target != 'не зафиксированы'}
                self.assertEqual(summary['distinct_labeled_independent_targets'], len(targets))
                self.assertEqual(summary['full_text_review_unconfirmed'], 144)
                self.assertEqual(queue.OUTPUT.read_bytes(), original)
                self.assertEqual(queue.OUTPUT.stat().st_mtime_ns, original_mtime)

    def test_independent_link_extraction_requires_an_explicit_label(self):
        parser = queue.CatalogParser()
        parser.feed('<li id="book-1"><h3>A</h3>'
                    '<p>Самостоятельный сборник <a href="#not-example">сборник</a>.</p>'
                    '<p><a href="#ordinary">Обычная ссылка</a>.</p>'
                    '<p>Самостоятельный пример: <a href="#practice">практика</a> '
                    '<a href="https://example.org/#source">источник</a>.</p></li>')
        self.assertEqual(parser.entries[0]['independent_links'], ['#practice'])

    def test_excerpt_ledger_rejects_invalid_sources_duplicate_or_missing_limitations(self):
        header = ','.join(queue.EXCERPT_FIELDS) + '\n'
        valid = '1,https://www.koganpage.com/book,Оглавление,Главы не изучены.\n'
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / 'excerpts.csv'
            file.write_text(header + valid, encoding='utf-8')
            self.assertEqual(list(queue.read_excerpt_ledger(file)), [1])
            cases = ((header + valid + valid, 'Duplicate excerpt review'),
                     (header + '1,https://example.com/book,Оглавление,Главы не изучены.\n', 'Invalid excerpt source'),
                     (header + '1,https://www.koganpage.com/book,Оглавление,\n', 'Missing excerpt scope'),
                     (header + '145,https://www.koganpage.com/book,Оглавление,Главы не изучены.\n', 'Invalid excerpt review number'))
            for content, expected_error in cases:
                with self.subTest(content=content):
                    file.write_text(content, encoding='utf-8')
                    with self.assertRaisesRegex(ValueError, expected_error):
                        queue.read_excerpt_ledger(file)

    def test_first_ten_publisher_cards_identify_editions_without_claiming_full_reading(self):
        html = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8')
        expected = {
            1: ('4-е изд., 2024', '9781398613379', 'https://scm-news.ru/scm-toolkit-guide.html'),
            2: ('1-е изд., 2018', '9780749482206', 'scm-practical-guides.html#picking-error-reduction'),
            3: ('8-е изд., 2026', '9781398625112', '#network-design'),
            4: ('1-е изд., 2020', '9780749497019', '#passenger-service-plan'),
            5: ('1-е изд., 2019', '9780749478841', '#supplier-development'),
            6: ('2-е изд., 2011', '9780749463939', 'scm-network-operations.html#continuity'),
            7: ('3-е изд., 2022', '9781398604438', '#green-purchasing'),
            8: ('2-е изд., 2025', '9781398620759', '#change-pilot-mix'),
            9: ('2-е изд., 2022', '9781398607484', '#epcis-correction'),
            10: ('1-е изд., 2018', '9780749478230', '#packaging-tradeoff'),
        }
        for number, (edition, ean, related) in expected.items():
            with self.subTest(number=number):
                found = re.search(fr'<li id="book-{number}">.*?</li>', html, flags=re.S)
                self.assertIsNotNone(found)
                card = found.group()
                self.assertIn('По карточке издателя:', card)
                self.assertIn(edition, card)
                self.assertIn(f'EAN {ean}', card)
                self.assertIn('Полный текст в этом проходе не изучен', card)
                self.assertIn('>Карточка издателя</a>', card)
                self.assertIn(f'href="{related}"', card)
                if number not in (1, 4):
                    self.assertIn('не пересказ книги', card)
                if '#' in related and not related.startswith('http'):
                    filename, anchor = related.split('#', 1)
                    target = (ROOT / (filename or 'scm-reading-practice.html')).read_text(encoding='utf-8')
                    self.assertRegex(target, fr'\bid="{re.escape(anchor)}"')

    def test_cards_eleven_to_eighteen_state_source_scope_and_edition(self):
        html = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8')
        expected = {
            11: ('1-е изд., 2018', '9780749482404', '#supply-finance'),
            12: ('1-е изд., 2018', '9780749482572', '#profit-cash-inventory'),
            13: ('1-е изд., 2019', '9780749472993', '#profit-cash-inventory'),
            14: ('4-е изд., 2025', '9781398620964', '#buyer-order-feasibility'),
            15: ('3-е изд., 2025', '9781398619050', '#food-loss'),
            16: ('5-е изд., 2018', '9780749481605', '#promo-plan'),
            17: ('1-е изд., 2015', '9780749472429', '#contract-control'),
            18: ('1-е изд., 2016', '9780749474683', None),
        }
        for number, (edition, ean, related) in expected.items():
            with self.subTest(number=number):
                card = re.search(fr'<li id="book-{number}">.*?</li>', html, re.S).group()
                self.assertIn(edition, card)
                self.assertIn(f'EAN {ean}', card)
                self.assertIn('>Карточка издателя</a>', card)
                self.assertIn('Полный текст в этом проходе не изучен', card)
                if related:
                    self.assertIn(f'href="{related}"', card)
                    self.assertIn('не пересказывает книгу', card)
                    self.assertIn(f'id="{related[1:]}"', html)

    def test_selected_indirect_catalog_references_have_specific_publisher_cards(self):
        html = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8')
        expected = {
            31: 'https://www.koganpage.com/marketing-communications/100-practical-ways-to-improve-customer-experience-9780749482671',
            35: 'https://www.koganpage.com/logistics-supplychain-operations/case-study-supply-chain-dreams-and-nightmares-9780749475246',
            48: 'https://www.koganpage.com/hr-learning-development/developing-leadership-and-management-skills-9781843984559',
            49: 'https://www.koganpage.com/accounting-finance-banking/financial-accounting-and-reporting-for-non-accounting-students-9781398614086',
            54: 'https://www.koganpage.com/general-business-interest/food-and-beverage-management-9781398622678',
            61: 'https://www.koganpage.com/logistics-supplychain-operations/mastering-the-supply-chain-9780749484484',
            62: 'https://www.koganpage.com/logistics-supplychain-operations/rethinking-supply-chain-9781398615984',
            63: 'https://www.koganpage.com/risk-compliance/strategic-risk-and-crisis-management-9781398609754',
            73: 'https://www.koganpage.com/marketing-communications/pr-technology-data-and-insights-9781398600409',
            78: 'https://www.koganpage.com/logistics-supplychain-operations/blockchain-and-the-supply-chain-9781398605213',
            82: 'https://www.koganpage.com/logistics-supplychain-operations/humanitarian-logistics-9781398630277',
            85: 'https://www.koganpage.com/skills-careers-employability/the-successful-career-toolkit-9780749484774',
            88: 'https://www.koganpage.com/hr-learning-development/wellbeing-and-organizational-change-9781398628731',
            91: 'https://www.koganpage.com/logistics-supplychain-operations/design-management-9780749478414',
            95: 'https://www.koganpage.com/logistics-supplychain-operations/maritime-logistics-9781789661699',
            104: 'https://www.koganpage.com/hr-learning-development/learning-and-the-metaverse-9781398612105',
            109: 'https://www.koganpage.com/logistics-supplychain-operations/case-study-the-closure-of-a-bank-department-9780749477080',
            111: 'https://www.koganpage.com/logistics-supplychain-operations/the-strategy-driven-supply-chain-9781398600454',
            114: 'https://www.koganpage.com/logistics-supplychain-operations/supply-chain-technologies-9781398626881',
            123: 'https://www.koganpage.com/logistics-supplychain-operations/case-study-delays-entering-a-container-port-9780749477066',
        }
        for number, url in expected.items():
            with self.subTest(number=number):
                card = re.search(fr'<li id="book-{number}">.*?</li>', html, flags=re.S).group()
                self.assertIn(f'href="{url}">Карточка издателя</a>', card)
                self.assertIn(url[-13:], card)
                kind = 'кейса' if number in (35, 109, 123) else 'книги'
                self.assertIn(f'полный текст {kind} не изучен', card)
        for number, date in ((82, '3 января 2027'), (88, '3 апреля 2027'), (114, '3 марта 2027')):
            card = re.search(fr'<li id="book-{number}">.*?</li>', html, flags=re.S).group()
            self.assertIn(f'указанная дата выхода — {date}', card)
        card82 = re.search(r'<li id="book-82">.*?</li>', html, flags=re.S).group()
        self.assertIn('Peter Tatham, Gyöngyi Kovács, Graham Heaslip', card82)
        self.assertNotIn('редакторы Graham Heaslip', card82)
        card = re.search(r'<li id="book-123">.*?</li>', html, flags=re.S).group()
        self.assertIn('не пересказ кейса: <a href="#port-queues">', card)
        self.assertIn('id="port-queues"', html)

    def test_additional_references_distinguish_formats_and_forthcoming_edition(self):
        html = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8')
        expected = {
            21: 'aviation-logistics-9780749472702',
            28: '101-learning-and-development-tools-9780749461089',
            32: 'conduct-risk-management-9780749478612',
            57: 'lowe-s-transport-manager-s-and-operator-s-handbook-2027-9781398629837',
            58: 'lowe-s-transport-manager-s-and-operator-s-handbook-2026-9781398623439',
            60: 'managing-transport-operations-9780749439286',
            65: 'leadership-and-management-development-9781843982449-cipd',
            67: 'management-development-activities-9781843981442',
            69: 'performance-management-and-appraisal-9781843981701-cipd',
            71: 'strategic-people-management-and-development-9781398607606',
            74: 'researching-and-writing-dissertations-9781843983026',
            84: 'the-shrm-essential-guide-to-talent-management-9781586445287',
            86: 'time-management-9781843982159-cipd',
            87: 'train-the-trainer-9781843981800-cipd',
            98: 'crisis-issues-and-reputation-management-9780749469924',
            105: 'organisational-development-and-change-9781843984177',
            106: 'the-a-z-of-careers-and-jobs-9781789664584',
            108: 'strengths-based-recruitment-and-development-9780749476977',
            110: 'collaborative-principles-for-better-supply-chain-practice-9780749480493',
            112: 'strategic-alliances-and-marketing-partnerships-9780749454845',
            115: 'dictionary-of-transport-and-logistics-9780749435714',
            120: 'designing-for-diversity-9781398618084',
            126: 'risk-management-for-third-parties-and-supply-chains-9781398625730',
            131: 'sustainable-tourism-and-hospitality-management-9781398620438',
            132: 'human-resource-management-for-mba-and-business-masters-9781843984429',
            135: 'a-study-guide-for-the-operator-certificate-of-professional-competence-cpc-in-road-freight-2020-9781789665031',
            138: 'financial-management-for-technology-start-ups-9781398603066',
        }
        for number, slug in expected.items():
            with self.subTest(number=number):
                card = re.search(fr'<li id="book-{number}">.*?</li>', html, re.S).group()
                self.assertRegex(card, fr'href="https://www\.koganpage\.com/[^"]+/{re.escape(slug)}">Карточка издателя</a>')
                self.assertIn('полный текст книги не изучен', card)
        future = re.search(r'<li id="book-57">.*?</li>', html, re.S).group()
        self.assertIn('указанная дата выхода — 3 марта 2027', future)
        for number, ebook in ((67, '9781789662702'), (69, '9781789662047'), (86, '9781789662795'), (87, '9781789662689')):
            card = re.search(fr'<li id="book-{number}">.*?</li>', html, re.S).group()
            self.assertIn(f'у показанного электронного формата {ebook}', card)
        card120 = re.search(r'<li id="book-120">.*?</li>', html, re.S).group()
        self.assertIn('Другая книга: Frost и Kalman', card120)
        card108 = re.search(r'<li id="book-108">.*?</li>', html, re.S).group()
        self.assertIn('Другая книга издателя по теме подбора', card108)

    def test_case_124_is_identified_without_claiming_access_to_the_case(self):
        html = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8')
        card = re.search(r'<li id="book-124">.*?</li>', html, re.S).group()
        self.assertIn('case-study-managing-workers-interests-across-global-supply-chains-networks-9780749477233', card)
        self.assertIn('EAN электронного кейса 9780749477233', card)
        self.assertIn('Supply Chains Networks', card)
        self.assertIn('Supply Chain Networks', card)
        self.assertIn('Полный текст кейса в этом проходе не изучен', card)
        self.assertIn('основан на других открытых источниках и не пересказывает кейс', card)
        self.assertIn('href="#buyer-order-feasibility"', card)


if __name__ == '__main__':
    unittest.main()
