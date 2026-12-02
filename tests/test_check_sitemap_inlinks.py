import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from check_sitemap_inlinks import check


def write(root: Path, name: str, body: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding='utf-8')


class InlinkTests(unittest.TestCase):
    def test_pages_reachable_from_home_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, 'index.html', '<a href="blog.html">Блог</a>')
            write(root, 'blog.html', '<a href="deep.html">Глубже</a><a href="https://scm-news.ru/blog.html">сам</a>')
            write(root, 'deep.html', '<a href="/">Домой</a>')
            self.assertEqual(check(root, ['', 'blog.html', 'deep.html']), [])

    def test_page_linked_only_from_another_unreachable_page_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # These two link to each other and to nothing else: the exact defect
            # found after library/inventory-methodology were made public.
            write(root, 'index.html', '<a href="blog.html">Блог</a>')
            write(root, 'blog.html', '<p>Без ссылок</p>')
            write(root, 'library.html', '<a href="inventory.html">Методика</a>')
            write(root, 'inventory.html', '<a href="library.html">Библиотека</a>')
            problems = check(root, ['', 'blog.html', 'library.html', 'inventory.html'])
            self.assertEqual([page for page, _ in problems],
                             ['inventory.html', 'library.html'])

    def test_links_from_noindex_cabinet_do_not_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, 'index.html', '<p>Без ссылок</p>')
            write(root, 'cabinet.html', '<a href="library.html">Библиотека</a>')
            self.assertEqual(check(root, ['', 'library.html']),
                             [('library.html', 'unreachable from index.html through public links')])

    def test_external_hosts_and_anchors_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, 'index.html',
                  '<a href="https://outside.test/x.html">внешнее</a><a href="#top">якорь</a>'
                  '<a href="mailto:a@b.c">почта</a><a href="tel:+7000">телефон</a>')
            write(root, 'library.html', '<a href="https://scm-news.ru/">домой</a>')
            self.assertEqual([page for page, _ in check(root, ['', 'library.html'])],
                             ['library.html'])


if __name__ == '__main__':
    unittest.main()
