"""Structured data must describe the page, not flatter it.

The checklist page holds twenty diagnostic questions and no answers, so
FAQPage there would claim question-answer pairs that do not exist. This test
pins the honest choice so nobody "improves" it later by inventing answers.
"""
import json, re, unittest
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
NS = '{http://www.sitemaps.org/schemas/sitemap/0.9}'


def indexed():
    tree = ET.parse(ROOT / 'sitemap.xml')
    for node in tree.getroot().findall(NS + 'url'):
        yield node.find(NS + 'loc').text.replace('https://scm-news.ru/', '') or 'index.html'


def blocks(path):
    text = (ROOT / path).read_text(encoding='utf-8')
    for m in re.finditer(r'<script type="application/ld\+json">(.*?)</script>', text, re.S):
        yield json.loads(m.group(1))


class StructuredDataTests(unittest.TestCase):
    def test_every_indexed_page_has_structured_data(self):
        missing = [p for p in indexed() if 'application/ld+json' not in
                   (ROOT / p).read_text(encoding='utf-8')]
        self.assertEqual(missing, [])

    def test_all_json_ld_parses(self):
        for page in indexed():
            for data in blocks(page):
                self.assertIsInstance(data, dict, page)

    def test_faq_entries_actually_have_answers(self):
        """An FAQPage without answers is a claim Google can check."""
        for page in indexed():
            for data in blocks(page):
                if data.get('@type') != 'FAQPage':
                    continue
                questions = data.get('mainEntity') or []
                self.assertTrue(questions, page + ': FAQPage без вопросов')
                for item in questions:
                    self.assertEqual(item.get('@type'), 'Question', page)
                    answer = item.get('acceptedAnswer') or {}
                    self.assertTrue(answer.get('text'), page + ': ответ пуст')

    def test_checklist_is_not_claimed_as_an_faq(self):
        types = {d.get('@type') for d in blocks('scm-review-questions.html')}
        self.assertNotIn('FAQPage', types)
        self.assertIn('WebPage', types)
        self.assertIn('BreadcrumbList', types)

    def test_breadcrumbs_are_ordered_and_linked(self):
        for page in indexed():
            for data in blocks(page):
                if data.get('@type') != 'BreadcrumbList':
                    continue
                items = data.get('itemListElement') or []
                self.assertTrue(items, page)
                for i, item in enumerate(items, 1):
                    self.assertEqual(item.get('position'), i, page)
                    self.assertTrue(item.get('item', '').startswith('https://scm-news.ru/'), page)


if __name__ == '__main__':
    unittest.main()
