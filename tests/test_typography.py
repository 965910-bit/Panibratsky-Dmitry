"""Typography guard for published pages (audit block 13, recommendation 1).

Checks only visible text nodes: script, style, code and pre are skipped.
Rules: Russian «ёлочки» instead of ASCII quotes next to Cyrillic; en dash in
numeric ranges (0–1, not 0..1); no space before , . ; : ! ? inside a text node;
no spaced hyphen between Cyrillic words (use a dash with spaces).
"""
import glob
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_TAGS = {'script', 'style', 'code', 'pre'}
CYR = 'А-Яа-яЁё'
RULES = {
    'ascii_quote_near_cyrillic': re.compile(rf'.{{0,20}}"[{CYR}]|[{CYR}]"'),
    'dotdot_range': re.compile(r'\d\.\.\d'),
    'space_before_punct': re.compile(r'\s[,.;:!?](?=\s|$|[' + CYR + ']|[A-Za-z])'),
    'spaced_hyphen_between_words': re.compile(rf'[{CYR}] - [{CYR}]'),
}


class _TextCollector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.nodes = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.nodes.append(data)


def violations(path):
    collector = _TextCollector()
    collector.feed(Path(path).read_text(encoding='utf-8'))
    found = []
    for node in collector.nodes:
        for name, pattern in RULES.items():
            for match in pattern.finditer(node):
                found.append((name, match.group(0).strip()))
    return found


class TypographyTests(unittest.TestCase):
    def test_public_pages_follow_typography_rules(self):
        problems = {}
        for page in sorted(glob.glob(str(ROOT / '*.html'))):
            found = violations(page)
            if found:
                problems[Path(page).name] = found[:5]
        self.assertEqual(problems, {}, 'typography violations in visible text')

    def test_rules_detect_known_bad_fragments(self):
        import tempfile
        sample = (
            '<html><body><p>Сервис "Тест" итог.</p>'
            '<p>Значение 0..1 и текст - тире</p>'
            '<p>есть , в декларации</p>'
            '<script>var s = "Русский";</script><code>a "б" .</code></body></html>'
        )
        with tempfile.NamedTemporaryFile('w', suffix='.html', encoding='utf-8', delete=False) as fh:
            fh.write(sample)
        try:
            names = {name for name, _ in violations(fh.name)}
        finally:
            Path(fh.name).unlink()
        self.assertEqual(names, {'ascii_quote_near_cyrillic', 'dotdot_range',
                                 'space_before_punct', 'spaced_hyphen_between_words'})


if __name__ == '__main__':
    unittest.main()
