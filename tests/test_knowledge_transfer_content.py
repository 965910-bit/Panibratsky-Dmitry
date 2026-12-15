import csv
from decimal import Decimal
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
ANCHOR = 'knowledge-transfer-coverage'


def element(html, tag, anchor):
    found = re.search(fr'<{tag}\b[^>]*\bid="{re.escape(anchor)}"[^>]*>.*?</{tag}>', html, re.S)
    if found is None:
        raise AssertionError(f'missing {tag}#{anchor}')
    return found.group()


class KnowledgeTransferPracticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reading = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8')
        cls.wiki = (ROOT / 'wiki.html').read_text(encoding='utf-8')
        cls.network = (ROOT / 'scm-network-operations.html').read_text(encoding='utf-8')
        cls.improvement = (ROOT / 'scm-improvement-practice.html').read_text(encoding='utf-8')
        with (ROOT / 'audit/КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv').open(encoding='utf-8', newline='') as file:
            cls.queue = {int(row['номер']): row for row in csv.DictReader(file)}

    def test_separate_readiness_evidence_and_unknowns(self):
        text = element(self.reading, 'article', ANCHOR)
        self.assertEqual(5 + 2 + 3 + 2, 12)
        self.assertEqual(5 + 2 + 3, 10)
        self.assertEqual((Decimal(5) / 12 * 100).quantize(Decimal('.1')), Decimal('41.7'))
        self.assertEqual((Decimal(10) / 12 * 100).quantize(Decimal('.1')), Decimal('83.3'))
        for phrase in (
            '5 + 2 + 3 + 2 = 12', '10 / 12 ≈ 83,3%', '5 / 12 ≈ 41,7%',
            'исход пока неизвестен, а не автоматически успешен или неуспешен',
            'два решения без назначенного резерва не соответствуют',
            'при указанных допущениях, не доверительный интервал',
            'не вероятность непрерывной работы',
        ):
            self.assertIn(phrase, text)

    def test_practical_and_access_safeguards_and_source_scopes(self):
        text = element(self.reading, 'article', ANCHOR)
        for phrase in (
            'Учебное наблюдение не предоставляет доступ или право подписи',
            'используйте безопасную имитацию',
            'один и тот же резерв', 'несовместимы по времени',
            'Не храните пароли в инструкциях',
            'не описывают реальную организацию',
            'не является пересказом книг',
            'не объявляется обязательным правилом для всех операций',
            'https://www.gov.uk/guidance/knowledge-management-ukhsa-knowledge-and-library-services',
            'https://www.apqc.org/blog/how-km-gets-experts-transfer-their-knowledge',
            'https://nvlpubs.nist.gov/nistpubs/legacy/sp/nistspecialpublication800-84.pdf',
        ):
            self.assertIn(phrase, text)

    def test_catalog_queue_and_navigation_are_bidirectional(self):
        article = element(self.reading, 'article', ANCHOR)
        self.assertEqual(self.reading.count(f'id="{ANCHOR}"'), 1)
        self.assertIn(f'href="#{ANCHOR}"', element(self.reading, 'section', 'chapters'))
        self.assertIn(f'href="#{ANCHOR}"', element(self.reading, 'section', 'direction-change'))
        self.assertEqual(self.wiki.count(f'href="scm-reading-practice.html#{ANCHOR}"'), 1)
        for number in (64, 70, 84, 121):
            with self.subTest(book=number):
                self.assertIn(f'href="#book-{number}"', article)
                self.assertIn(f'href="#{ANCHOR}"', element(self.reading, 'li', f'book-{number}'))
                self.assertIn(f'#{ANCHOR}', self.queue[number]['самостоятельные_материалы_по_подписи_карточки'])
                self.assertEqual(self.queue[number]['проверка_полного_содержания'], 'не подтверждена')
        for filename, html, tag, anchor in (
            ('scm-network-operations.html', self.network, 'section', 'shift-skills-matrix'),
            ('scm-improvement-practice.html', self.improvement, 'article', 'change'),
        ):
            with self.subTest(neighbor=anchor):
                self.assertIn(f'href="{filename}#{anchor}"', article)
                self.assertIn(f'href="scm-reading-practice.html#{ANCHOR}"', element(html, tag, anchor))


if __name__ == '__main__':
    unittest.main()
