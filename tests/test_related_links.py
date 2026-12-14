"""Check local discoverability; sitemap membership is not index coverage.

Links are useful to readers and crawlers but do not guarantee indexing.
The legacy floor counts links, while new calculator coverage counts sources.
"""
import collections, re, unittest
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
NS = '{http://www.sitemaps.org/schemas/sitemap/0.9}'


def sitemap_pages():
    tree = ET.parse(ROOT / 'sitemap.xml')
    for node in tree.getroot().findall(NS + 'url'):
        yield node.find(NS + 'loc').text.replace('https://scm-news.ru/', '') or 'index.html'


def inbound(*, distinct_sources=False):
    counts = collections.Counter()
    for path in ROOT.rglob('*.html'):
        if '.git' in str(path) or 'node_modules' in str(path):
            continue
        rel = str(path.relative_to(ROOT))
        text = path.read_text(encoding='utf-8', errors='replace')
        targets = set()
        for m in re.finditer(r'href="([^"]+)"', text):
            target = m.group(1).split('#')[0].split('?')[0]
            if target.startswith('https://scm-news.ru/'):
                target = target.replace('https://scm-news.ru/', '')
            elif target.startswith(('http', 'mailto:', '/', 'javascript:')):
                continue
            target = target.lstrip('/')
            if target != rel:
                if distinct_sources:
                    targets.add(target)
                else:
                    counts[target] += 1
        if distinct_sources:
            counts.update(targets)
    return counts


class LinkTests(unittest.TestCase):
    def test_no_sitemap_page_is_orphaned(self):
        counts = inbound()
        orphans = [page for page in sitemap_pages() if counts[page] == 0]
        self.assertEqual(orphans, [])

    def test_existing_sitemap_pages_keep_the_previous_link_floor(self):
        """Retain the existing five-href regression guard, not a Google rule."""
        counts = inbound()
        new_pages = {'rop-calculator.html', 'demurrage-calculator.html'}
        thin = [(counts[p], p) for p in sitemap_pages() if p not in new_pages and counts[p] < 5]
        self.assertEqual(thin, [])

    def test_new_calculators_have_contextual_source_pages(self):
        """Count distinct sources; a number of links cannot guarantee indexing."""
        counts = inbound(distinct_sources=True)
        for page in ('rop-calculator.html', 'demurrage-calculator.html'):
            self.assertGreaterEqual(counts[page], 3, page)

    def test_every_related_block_points_at_real_pages(self):
        broken = []
        for path in ROOT.glob('*.html'):
            text = path.read_text(encoding='utf-8', errors='replace')
            for block in re.finditer(r'<ul class="related-list">(.*?)</ul>', text, re.S):
                for href in re.finditer(r'href="([^"#?]+)', block.group(1)):
                    if not (ROOT / href.group(1)).exists():
                        broken.append(path.name + ' -> ' + href.group(1))
        self.assertEqual(broken, [])

    def test_a_page_never_lists_itself_as_related(self):
        """A self-link wastes the block and reads as filler to a person."""
        selfish = []
        for path in ROOT.glob('*.html'):
            text = path.read_text(encoding='utf-8', errors='replace')
            for block in re.finditer(r'<ul class="related-list">(.*?)</ul>', text, re.S):
                if f'href="{path.name}"' in block.group(1):
                    selfish.append(path.name)
        self.assertEqual(selfish, [])


if __name__ == '__main__':
    unittest.main()
