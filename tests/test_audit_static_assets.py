import sys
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

    def test_all_literal_local_references_resolve(self):
        result = audit.scan()
        self.assertGreater(result['pages'], 0)
        self.assertGreater(result['local_references'], 0)
        self.assertEqual(result['unresolved'], [])


if __name__ == '__main__':
    unittest.main()
