import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import audit_static_assets as audit


class StaticAssetAuditTests(unittest.TestCase):
    def test_relative_root_decoded_and_directory_paths(self):
        known = {'index.html', 'img/a b.png', 'scm-platform/other.html'}
        self.assertEqual(audit.check_reference('scm-platform/page.html', '../img/a b.png', known), 'img/a b.png')
        self.assertEqual(audit.check_reference('scm-platform/page.html', '/', known), 'index.html')
        self.assertEqual(audit.check_reference('scm-platform/page.html', 'other.html', known), 'scm-platform/other.html')
        self.assertIsNone(audit.check_reference('index.html', '../outside', known))
        parser = audit.References()
        parser.feed('<img src="/img/a%20b.png"><a href="#here">local</a><img src="${image}"><a href="https://example.org/x">external</a>')
        self.assertEqual(parser.references[0][-1], '/img/a b.png')
        self.assertEqual(len(parser.references), 1)
        self.assertEqual(parser.skipped_dynamic, 1)

    def test_new_tab_links_without_noopener_are_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / 'page.html'
            target.write_text(
                '<a href="https://t.me/x" target="_blank">без rel</a>'
                '<a href="https://t.me/y" target="_blank" rel="noopener">с noopener</a>'
                '<a href="https://t.me/z" target="_blank" rel="nofollow">rel без noopener</a>',
                encoding='utf-8')
            parser = audit.References()
            parser.feed(target.read_text(encoding='utf-8'))
            self.assertEqual(parser.unsafe_blank, 2)

    def test_all_literal_local_references_resolve(self):
        result = audit.scan()
        self.assertGreater(result['pages'], 0)
        self.assertGreater(result['local_references'], 0)
        self.assertEqual(result['unresolved'], [])
        # A new-tab link without noopener hands window.opener to the other site.
        self.assertEqual(result['unsafe_target_blank'], 0)


if __name__ == '__main__':
    unittest.main()
