import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from scripts import generate_sitemap

ROOT = Path(__file__).resolve().parents[1]
NS = {'s': 'http://www.sitemaps.org/schemas/sitemap/0.9'}


class PromptSitemapStabilityTests(unittest.TestCase):
    def test_prompt_entry_omits_unverified_git_date(self):
        # A merge or squash can have a different commit date from the content
        # revision. Do not let that synthetic date change the sitemap output.
        with patch('subprocess.run', side_effect=AssertionError('unexpected Git date lookup')):
            generated = ET.fromstring(generate_sitemap.build_sitemap(ROOT, ['prompts.html']))
        entry = generated.find('s:url', NS)
        self.assertEqual(entry.findtext('s:loc', namespaces=NS), 'https://scm-news.ru/prompts.html')
        self.assertIsNone(entry.find('s:lastmod', NS))
        published = ET.parse(ROOT / 'sitemap.xml').getroot()
        matching = [item for item in published.findall('s:url', NS)
                    if item.findtext('s:loc', namespaces=NS) == 'https://scm-news.ru/prompts.html']
        self.assertEqual(len(matching), 1)
        self.assertIsNone(matching[0].find('s:lastmod', NS))

    def test_business_concept_entry_omits_unverified_git_date(self):
        # The public concept replaced an archived plan. Neither the old content
        # date nor an automated merge timestamp proves its revision date.
        with patch('subprocess.run', side_effect=AssertionError('unexpected Git date lookup')):
            generated = ET.fromstring(generate_sitemap.build_sitemap(ROOT, ['business-plan.html']))
        entry = generated.find('s:url', NS)
        self.assertEqual(entry.findtext('s:loc', namespaces=NS), 'https://scm-news.ru/business-plan.html')
        self.assertIsNone(entry.find('s:lastmod', NS))
        published = ET.parse(ROOT / 'sitemap.xml').getroot()
        matching = [item for item in published.findall('s:url', NS)
                    if item.findtext('s:loc', namespaces=NS) == 'https://scm-news.ru/business-plan.html']
        self.assertEqual(len(matching), 1)
        self.assertIsNone(matching[0].find('s:lastmod', NS))

    def test_link_only_changes_do_not_introduce_synthetic_merge_dates(self):
        # These pages only changed a link label/entry point in the release.
        # Their merge timestamp is not a verified meaningful revision date.
        names = ('about.html', 'analytics.html', 'library.html', 'projects.html')
        published = ET.parse(ROOT / 'sitemap.xml').getroot()
        for name in names:
            with self.subTest(page=name):
                with patch('subprocess.run', side_effect=AssertionError('unexpected Git date lookup')):
                    generated = ET.fromstring(generate_sitemap.build_sitemap(ROOT, [name]))
                entry = generated.find('s:url', NS)
                self.assertEqual(entry.findtext('s:loc', namespaces=NS), 'https://scm-news.ru/' + name)
                self.assertIsNone(entry.find('s:lastmod', NS))
                matches = [item for item in published.findall('s:url', NS)
                           if item.findtext('s:loc', namespaces=NS) == 'https://scm-news.ru/' + name]
                self.assertEqual(len(matches), 1)
                self.assertIsNone(matches[0].find('s:lastmod', NS))


if __name__ == '__main__':
    unittest.main()
