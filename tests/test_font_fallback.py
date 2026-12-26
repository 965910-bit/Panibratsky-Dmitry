"""Fallback-шрифт для Inter: без него при подгрузке шрифта текст сдвигает вёрстку (CLS)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class InterFallbackTests(unittest.TestCase):
    def setUp(self):
        self.css = (ROOT / 'fonts' / 'inter.css').read_text(encoding='utf-8')

    def test_fallback_face_declares_metric_overrides(self):
        faces = re.findall(r"@font-face\s*\{[^}]*font-family:\s*'Inter Fallback'[^}]*\}", self.css)
        self.assertEqual(len(faces), 2)
        for face in faces:
            for prop in ('size-adjust', 'ascent-override', 'descent-override', 'line-gap-override'):
                self.assertRegex(face, prop + r':\s*[\d.]+%')

    def test_fallback_files_exist_and_are_referenced(self):
        for name in ('arimo-latin-400-normal.woff2', 'arimo-cyrillic-400-normal.woff2'):
            self.assertIn('arimo/' + name, self.css)
            self.assertTrue((ROOT / 'fonts' / 'arimo' / name).is_file(), name)

    def test_pages_put_fallback_after_inter(self):
        # Главная страница должна использовать стек с fallback после Inter.
        html = (ROOT / 'index.html').read_text(encoding='utf-8')
        if "'Inter'" in html or 'Inter,' in html:
            self.assertIn("Inter Fallback", html)


if __name__ == '__main__':
    unittest.main()
