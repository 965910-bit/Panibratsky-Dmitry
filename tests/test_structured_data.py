"""Structured data must describe the page, not flatter it.

The checklist page holds twenty diagnostic questions and no answers, so
FAQPage there would claim question-answer pairs that do not exist. This test
pins the honest choice so nobody "improves" it later by inventing answers.
"""
import json, re, unittest
from html.parser import HTMLParser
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
    pattern = re.compile(r'<script\b(?=[^>]*\btype\s*=\s*["\']application/ld\+json["\'])[^>]*>(.*?)</script\s*>', re.I | re.S)
    for match in pattern.finditer(text):
        yield json.loads(match.group(1))


def normalized(text):
    return re.sub(r'\s+', ' ', text).strip()


def schema_objects(value):
    """Include JSON-LD arrays and @graph entries when looking for FAQ claims."""
    if isinstance(value, list):
        for item in value:
            yield from schema_objects(item)
    elif isinstance(value, dict):
        yield value
        if '@graph' in value:
            yield from schema_objects(value['@graph'])


class VisibleBodyText(HTMLParser):
    """Conservative source check; it does not compute styles or execute JS.

    Text inside native details remains eligible because a reader can open it.
    Script/style, explicitly hidden elements and non-body metadata are excluded.
    """
    VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link',
            'meta', 'param', 'source', 'track', 'wbr'}
    EXCLUDED = {'script', 'style', 'template', 'noscript'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_body = False
        self.stack = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == 'body':
            self.in_body = True
        values = dict(attrs)
        style = values.get('style') or ''
        hidden = (bool(self.stack and self.stack[-1][1]) or tag in self.EXCLUDED
                  or 'hidden' in values or (values.get('aria-hidden') or '').lower() == 'true'
                  or bool(re.search(r'(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\s*(?:!important)?\s*(?:;|$)', style, re.I)))
        if tag not in self.VOID:
            self.stack.append((tag, hidden))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break
        if tag == 'body':
            self.in_body = False

    def handle_data(self, data):
        if self.in_body and not (self.stack and self.stack[-1][1]):
            self.parts.append(data)

    def text(self):
        return normalized(' '.join(self.parts))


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

    def test_visible_text_reader_excludes_hidden_and_includes_expandable_answers(self):
        parser = VisibleBodyText()
        parser.feed('<html><head><title>head-only</title></head><body>'
                    '<script>script-only</script><div hidden>hidden-only</div>'
                    '<div aria-hidden="true">aria-only</div>'
                    '<div style="display:none">style-only</div>'
                    '<details><summary>Видимый вопрос?</summary><p>Видимый ответ.</p></details>'
                    '</body></html>')
        self.assertEqual(parser.text(), 'Видимый вопрос? Видимый ответ.')

    def test_json_ld_graph_and_array_are_not_missed(self):
        graph = {'@graph': [{'@type': 'WebPage'}, {'@type': ['FAQPage', 'WebPage']}]}
        objects = list(schema_objects([graph]))
        self.assertEqual(len(objects), 3)
        self.assertIn('FAQPage', objects[-1]['@type'])

    def test_faq_questions_and_answers_exist_in_readable_body_source(self):
        # Includes non-sitemap root pages so an invisible FAQ cannot evade the guard.
        # This is not a full CSS/JavaScript visibility or browser accessibility audit.
        for path in sorted(ROOT.glob('*.html')):
            faqs = [data for block in blocks(path.name) for data in schema_objects(block)
                    if data.get('@type') == 'FAQPage'
                    or (isinstance(data.get('@type'), list) and 'FAQPage' in data['@type'])]
            if not faqs:
                continue
            parser = VisibleBodyText()
            parser.feed(path.read_text(encoding='utf-8'))
            visible = parser.text()
            for faq in faqs:
                for item in faq.get('mainEntity') or []:
                    with self.subTest(page=path.name, question=item.get('name')):
                        self.assertIn(normalized(item.get('name') or ''), visible)
                        self.assertIn(normalized((item.get('acceptedAnswer') or {}).get('text') or ''), visible)
                        self.assertTrue((item.get('name') or '').strip())
                        self.assertTrue(((item.get('acceptedAnswer') or {}).get('text') or '').strip())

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
