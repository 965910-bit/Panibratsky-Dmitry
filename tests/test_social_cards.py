"""A shared link is judged before it is opened.

Without og:title/og:description a messenger scrapes whatever it finds, so a
link posted to a chat shows the raw title or a stray sentence. Google reads
the same tags for its own cards.
"""
import json, re, unittest
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
NS = '{http://www.sitemaps.org/schemas/sitemap/0.9}'


def pages():
    tree = ET.parse(ROOT / 'sitemap.xml')
    for node in tree.getroot().findall(NS + 'url'):
        url = node.find(NS + 'loc').text
        rel = url.replace('https://scm-news.ru/', '') or 'index.html'
        yield url, ROOT / rel, rel


class CardTests(unittest.TestCase):
    def test_every_indexed_page_has_a_complete_card(self):
        missing = []
        for url, path, rel in pages():
            head = path.read_text(encoding='utf-8').split('</head>')[0]
            for prop in ('og:title', 'og:description', 'og:url', 'og:type', 'og:image'):
                if f'property="{prop}"' not in head:
                    missing.append(f'{rel}: {prop}')
        self.assertEqual(missing, [])

    def test_card_title_matches_the_page_title(self):
        """A card that promises something different from the page is worse than
        no card: the click is earned by one text and handed another."""
        import html as htmllib
        mismatched = []
        for url, path, rel in pages():
            text = path.read_text(encoding='utf-8')
            head = text.split('</head>')[0]
            title = re.search(r'<title>(.*?)</title>', text, re.S)
            card = re.search(r'property="og:title" content="([^"]*)"', head)
            if not title or not card:
                continue
            if htmllib.unescape(card.group(1)).strip() != htmllib.unescape(title.group(1)).strip():
                mismatched.append(rel)
        self.assertEqual(mismatched, [])

    def test_card_url_is_the_absolute_canonical(self):
        wrong = []
        for url, path, rel in pages():
            head = path.read_text(encoding='utf-8').split('</head>')[0]
            card = re.search(r'property="og:url" content="([^"]*)"', head)
            canonical = re.search(r'rel="canonical" href="([^"]*)"', head)
            if not card or not canonical:
                wrong.append(rel + ': нет og:url или canonical')
                continue
            if card.group(1) != canonical.group(1):
                wrong.append(f'{rel}: {card.group(1)} != {canonical.group(1)}')
        self.assertEqual(wrong, [])

    def test_no_page_declares_a_card_tag_twice(self):
        dupes = []
        for url, path, rel in pages():
            head = path.read_text(encoding='utf-8').split('</head>')[0]
            for prop in ('og:title', 'og:description', 'og:url', 'og:image'):
                marker = 'property="' + prop + '"'
                seen = head.count(marker)
                if seen != 1:
                    dupes.append(rel + ': ' + prop + ' x' + str(seen))
        self.assertEqual(dupes, [])


class RenderIdempotenceTests(unittest.TestCase):
    def test_generator_is_idempotent(self):
        """The card tags are regenerated from the page, so a second run must
        change nothing. A first attempt appended og:url twice instead."""
        import sys
        sys.path.insert(0, str(ROOT / 'scripts'))
        import search_appearance
        changed = []
        for url, path, rel in pages():
            # The generator keys the home page as '' — that key also selects its
            # own card image, so passing 'index.html' would report a false diff.
            key = '' if rel == 'index.html' else rel
            once = path.read_text(encoding='utf-8')
            if search_appearance.render(key, once) != once:
                changed.append(rel)
        self.assertEqual(changed, [])


if __name__ == '__main__':
    unittest.main()
