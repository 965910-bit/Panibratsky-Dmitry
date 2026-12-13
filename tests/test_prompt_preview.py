import json
import unittest
from pathlib import Path

from scripts import generate_prompt_preview

ROOT = Path(__file__).resolve().parents[1]


class PromptPreviewTests(unittest.TestCase):
    def test_static_preview_is_generated_from_first_30_reviewed_records(self):
        records = json.loads((ROOT / 'data/prompts.json').read_text(encoding='utf-8'))
        page = (ROOT / 'prompts.html').read_text(encoding='utf-8')
        self.assertEqual(page, generate_prompt_preview.update(page, records))
        reviewed = [p for p in records if p['editorial_status'] == 'reviewed']
        self.assertEqual(len(reviewed), 102)
        self.assertEqual(len(records) - len(reviewed), 2933)
        for prompt in reviewed[:30]:
            self.assertIn('id="prompt-' + str(prompt['id']) + '"', page)
        self.assertNotIn('id="prompt-6"', page)

    def test_untrusted_names_are_escaped_and_invalid_ids_are_rejected(self):
        records = json.loads((ROOT / 'data/prompts.json').read_text(encoding='utf-8'))
        reviewed = [p.copy() for p in records if p['editorial_status'] == 'reviewed'][:30]
        reviewed[0]['name'] = '<script>alert("x")</script>'
        preview = generate_prompt_preview.render_preview(reviewed)
        self.assertIn('&lt;script&gt;', preview)
        self.assertNotIn('<script>', preview)
        reviewed[0]['id'] = '1);alert(1)'
        with self.assertRaises(ValueError):
            generate_prompt_preview.render_preview(reviewed)

    def test_catalogue_version_changes_with_data_and_both_links_match(self):
        records = json.loads((ROOT / 'data/prompts.json').read_text(encoding='utf-8'))
        page = (ROOT / 'prompts.html').read_text(encoding='utf-8')
        before = generate_prompt_preview.CATALOGUE_URL.findall(page)
        self.assertEqual(len(before), 2)
        self.assertEqual(before[0], before[1])
        records[-1]['what'] += ' Изменение для теста.'
        after = generate_prompt_preview.CATALOGUE_URL.findall(generate_prompt_preview.update(page, records))
        self.assertEqual(after[0], after[1])
        self.assertNotEqual(after[0], before[0])

    def test_marker_errors_are_rejected_without_touching_the_page(self):
        records = json.loads((ROOT / 'data/prompts.json').read_text(encoding='utf-8'))
        for bad in ('missing', generate_prompt_preview.BEGIN + generate_prompt_preview.BEGIN + generate_prompt_preview.END):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                generate_prompt_preview.update(bad, records)


if __name__ == '__main__':
    unittest.main()
