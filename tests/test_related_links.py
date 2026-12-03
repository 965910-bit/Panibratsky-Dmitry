"""Internal links are the only ranking signal fully under our control.

A page becomes thin when nothing links to it, and a "related" block does
nothing when it sits on the thin page and points at the strong one -- equity
flows the other direction.
"""
import collections, re, unittest
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
NS = '{http://www.sitemaps.org/schemas/sitemap/0.9}'


def indexed():
    tree = ET.parse(ROOT / 'sitemap.xml')
    for node in tree.getroot().findall(NS + 'url'):
        yield node.find(NS + 'loc').text.replace('https://scm-news.ru/', '') or 'index.html'


def inbound():
    counts = collections.Counter()
    for path in ROOT.rglob('*.html'):
        if '.git' in str(path) or 'node_modules' in str(path):
            continue
        rel = str(path.relative_to(ROOT))
        text = path.read_text(encoding='utf-8', errors='replace')
        for m in re.finditer(r'href="([^"]+)"', text):
            target = m.group(1).split('#')[0].split('?')[0]
            if target.startswith('https://scm-news.ru/'):
                target = target.replace('https://scm-news.ru/', '')
            elif target.startswith(('http', 'mailto:', '/', 'javascript:')):
                continue
            target = target.lstrip('/')
            if target != rel:
                counts[target] += 1
    return counts


class LinkTests(unittest.TestCase):
    def test_no_indexed_page_is_orphaned(self):
        counts = inbound()
        orphans = [page for page in indexed() if counts[page] == 0]
        self.assertEqual(orphans, [])

    def test_no_indexed_page_falls_below_five_inbound(self):
        """Five is the floor reached after pointing hubs at thin pages. A new
        page added without links would drop under it, which is the point."""
        counts = inbound()
        thin = [(counts[p], p) for p in indexed() if counts[p] < 5]
        self.assertEqual(thin, [])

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
