"""Unit tests for the resumed optional collectors — offline, stubbed sources."""
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_script(name, module_key, collector):
    fake = types.ModuleType(module_key)
    fake.__dict__[collector.__name__] = collector
    sys.modules[module_key] = fake
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CollectGovNewsTests(unittest.TestCase):
    def tearDown(self):
        sys.modules.pop('collectors.gov_ru', None)

    def test_saves_nonempty_harvest(self):
        class GovRuCollector:
            def fetch(self):
                return [{'title': 'Минтранс: тест', 'link': 'https://mintrans.gov.ru/x'}]
        module = load_script('collect_gov_news', 'collectors.gov_ru', GovRuCollector)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'gov_news.json'
            self.assertEqual(module.main(str(target)), 0)
            self.assertEqual(json.loads(target.read_text(encoding='utf-8'))[0]['title'],
                             'Минтранс: тест')

    def test_empty_harvest_retains_existing_file(self):
        class GovRuCollector:
            def fetch(self):
                return []
        module = load_script('collect_gov_news', 'collectors.gov_ru', GovRuCollector)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'gov_news.json'
            target.write_text('previous', encoding='utf-8')
            self.assertEqual(module.main(str(target)), 1)
            self.assertEqual(target.read_text(encoding='utf-8'), 'previous')


class CollectAtiStatsTests(unittest.TestCase):
    def tearDown(self):
        sys.modules.pop('collectors.ati_stats', None)

    def test_saves_values(self):
        class ATIStatsCollector:
            def fetch_indexes(self):
                return {'timestamp': '2026-12-15T00:00:00', 'values': ['1 234,5']}
        module = load_script('collect_ati_stats', 'collectors.ati_stats', ATIStatsCollector)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'ati_stats.json'
            self.assertEqual(module.main(str(target)), 0)
            self.assertEqual(json.loads(target.read_text(encoding='utf-8'))['values'], ['1 234,5'])

    def test_none_or_empty_never_clobbers_existing_file(self):
        for payload in (None, {'timestamp': 'x', 'values': []}):
            class ATIStatsCollector:
                def fetch_indexes(self):
                    return payload
            module = load_script('collect_ati_stats', 'collectors.ati_stats', ATIStatsCollector)
            with tempfile.TemporaryDirectory() as folder:
                target = Path(folder) / 'ati_stats.json'
                target.write_text('previous', encoding='utf-8')
                self.assertEqual(module.main(str(target)), 1)
                self.assertEqual(target.read_text(encoding='utf-8'), 'previous')


if __name__ == '__main__':
    unittest.main()
