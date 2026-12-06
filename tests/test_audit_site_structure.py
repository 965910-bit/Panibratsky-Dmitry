import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import audit_site_structure as structure


class SiteStructureAuditTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def audit_fixture(self):
        with patch.object(structure, 'PAGES', []):
            return structure.audit(self.root)[1]

    def test_only_exact_root_dzen_verification_file_is_exempt(self):
        name = 'zen_MNiDdBNXIptyIgdiMUGpPllPrq6w2a5X6ozr40KhalgMLb7DuMS4HyEsizxcwlQU.html'
        self.assertTrue((ROOT / name).is_file())
        self.assertIn(name, structure.VERIFY)

        (self.root / name).write_text('verification', encoding='utf-8')
        (self.root / 'zen_other.html').write_text('not a verification file', encoding='utf-8')
        platform = self.root / 'scm-platform'
        platform.mkdir()
        (platform / name).write_text('not the root verification file', encoding='utf-8')

        failures = self.audit_fixture()
        self.assertNotIn(f'{name}: missing language or viewport', failures)
        self.assertIn('zen_other.html: missing language or viewport', failures)
        self.assertIn(f'scm-platform/{name}: missing language or viewport', failures)

    def test_broken_and_correct_homepage_fragments_are_distinguished(self):
        (self.root / 'index.html').write_text(
            '<html lang="ru"><head><meta name="viewport" content="width=device-width"></head>'
            '<body><section id="contact"></section></body></html>', encoding='utf-8')
        calculator = self.root / 'calculator.html'
        template = (
            '<html lang="ru"><head><meta name="viewport" content="width=device-width"></head>'
            '<body><a href="/#{}">Contact</a></body></html>'
        )
        calculator.write_text(template.format('contacts'), encoding='utf-8')
        self.assertIn('calculator.html: missing static fragment /#contacts', self.audit_fixture())
        calculator.write_text(template.format('contact'), encoding='utf-8')
        self.assertEqual(self.audit_fixture(), [])

    def test_calculators_link_to_existing_homepage_contact(self):
        homepage = structure.Page()
        homepage.feed((ROOT / 'index.html').read_text(encoding='utf-8'))
        self.assertIn('contact', homepage.ids)
        for name in ('rop-calculator.html', 'demurrage-calculator.html'):
            page = structure.Page()
            page.feed((ROOT / name).read_text(encoding='utf-8'))
            with self.subTest(page=name):
                self.assertIn('/#contact', page.links)
                self.assertNotIn('/#contacts', page.links)


if __name__ == '__main__':
    unittest.main()
