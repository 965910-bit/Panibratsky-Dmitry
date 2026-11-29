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
        self.assertTrue(heads)
        self.assertFalse(any(r[1] == 'untracked-html-target' and r[2] == '/' for r in flags))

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
