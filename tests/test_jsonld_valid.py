"""Every JSON-LD block on public pages must parse and declare schema.org context."""
import json
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BLOCK = re.compile(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I)


def tracked_html():
    out = subprocess.run(['git', 'ls-files', '*.html'], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [ROOT / p for p in out.splitlines() if p and not p.startswith(('audit/', 'private-drafts/', 'scm-platform/'))]


class JsonLdTests(unittest.TestCase):
    def test_all_jsonld_blocks_parse_and_have_schema_context(self):
        problems = []
        blocks_seen = 0
        for path in tracked_html():
            text = path.read_text(encoding='utf-8', errors='replace')
            for match in BLOCK.finditer(text):
                blocks_seen += 1
                try:
                    data = json.loads(match.group(1))
                except json.JSONDecodeError as exc:
                    problems.append(f'{path.relative_to(ROOT)}: invalid JSON ({exc.msg})')
                    continue
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if not isinstance(item, dict):
                        problems.append(f'{path.relative_to(ROOT)}: block is not an object')
                        continue
                    ctx = item.get('@context')
                    if ctx not in ('https://schema.org', 'http://schema.org', 'https://schema.org/'):
                        if '@graph' not in item:
                            problems.append(f'{path.relative_to(ROOT)}: missing schema.org @context')
        self.assertGreater(blocks_seen, 0, 'expected JSON-LD blocks in public pages')
        self.assertEqual(problems, [], '\n'.join(problems[:20]))


if __name__ == '__main__':
    unittest.main()
