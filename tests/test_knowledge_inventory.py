import csv
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('knowledge_inventory', ROOT / 'scripts/knowledge_inventory.py')
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)

class KnowledgeInventoryTests(unittest.TestCase):
    def test_parser_ignores_script_content_and_tracks_headings_and_ids(self):
        p = mod.Page()
        p.feed('<title>T</title><h1 id="one">Hello <em>world</em></h1><script>"<h2 id=\'no\'>Fake</h2>"</script><a href="/">home</a>')
        self.assertEqual(p.title, 'T')
        self.assertEqual(p.headings, [('h1', 'one', 1, 'Hello world')])
        self.assertEqual(p.ids, ['one'])
        self.assertEqual(p.links, [('/', 1)])

    def test_all_tracked_html_is_enumerated_and_root_resolves(self):
        inv, heads, flags = mod.build()
        self.assertEqual([r[0] for r in inv], mod.files())
        self.assertIn('scm-platform/meeting-protocol.htm', mod.files())
        self.assertTrue(heads)
        self.assertFalse(any(r[1] == 'untracked-html-target' and r[2] == '/' for r in flags))

    def test_platform_methodology_links_resolve_to_intended_topics(self):
        inv, heads, flags = mod.build()
        self.assertFalse([f for f in flags if f[0] == 'scm-platform/inventory-methodology.html' and f[1] in ('missing-fragment', 'untracked-html-target')])
        for path, ident, text in (
            ('scm-platform/processes.html', 'sop', 'S&OP'),
            ('scm-platform/processes.html', 'digital', 'Цифровой двойник'),
            ('scm-practical-guides.html', 'category-strategy', 'стратегию закупочной категории'),
            ('scm-network-operations.html', 'make-or-buy-3pl', 'аутсорсинг'),
            ('scm-network-operations.html', 'sla-kpi-data-quality', 'SLA'),
        ):
            content = (ROOT / path).read_text(encoding='utf-8')
            part = content.split(f'id="{ident}"', 1)[1][:500]
            self.assertIn(text.lower(), part.lower(), (path, ident))
        page = (ROOT / 'scm-platform/inventory-methodology.html').read_text(encoding='utf-8')
        self.assertIn('href="auditor.html">Аудитор: выберите раздел ESG', page)
        self.assertNotIn('auditor.html#esg', page)

    def test_app_headings_and_report_do_not_assert_current_or_fictional_data(self):
        _, _, flags = mod.build()
        for page in ('scm-platform/planner.html', 'scm-platform/report-generator.html'):
            self.assertFalse([f for f in flags if f[0] == page and f[1] == 'h1-count'])
        planner = (ROOT / 'scm-platform/planner.html').read_text(encoding='utf-8')
        for label in ('Предыдущий день', 'Следующий день', 'Дата планера'):
            self.assertIn(f'aria-label="{label}"', planner)
        report = (ROOT / 'scm-platform/report-generator.html').read_text(encoding='utf-8')
        self.assertNotIn('ООО «Логистик-Сервис»', report)
        self.assertNotIn('Данные актуальны на момент создания отчёта', report)
        self.assertIn('Проверьте их актуальность и полноту', report)

    def test_cli_writes_outputs_outside_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, str(ROOT / 'scripts/knowledge_inventory.py'), '--output', tmp], check=True, capture_output=True, text=True)
            for filename in ('tracked-files.csv', 'pages.csv', 'headings.csv', 'structural_flags.csv'):
                with (Path(tmp) / filename).open(encoding='utf-8', newline='') as f:
                    self.assertTrue(list(csv.DictReader(f)), filename)
            with (Path(tmp) / 'pages.csv').open(encoding='utf-8', newline='') as f:
                self.assertEqual({x['path'] for x in csv.DictReader(f)}, set(mod.files()))

if __name__ == '__main__':
    unittest.main()
