"""Unit tests for the pure parts of scripts/hh_skills_snapshot.py.

The monthly HH skills snapshot feeds resume decisions, so its parsing and
ranking rules are pinned here. No network: only pure functions are imported.
"""
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('hh_skills_snapshot', ROOT / 'scripts' / 'hh_skills_snapshot.py')
snap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(snap)


class ClassifyTests(unittest.TestCase):
    def test_management_logistics_titles(self):
        self.assertEqual(snap.classify('Руководитель отдела логистики'), 'logistics_head')
        self.assertEqual(snap.classify('Директор по логистике'), 'logistics_head')
        self.assertEqual(snap.classify('Head of Logistics'), 'logistics_head')
        self.assertEqual(snap.classify('Начальник склада'), 'warehouse_head')
        self.assertEqual(snap.classify('Руководитель распределительного центра'), 'warehouse_head')
        self.assertEqual(snap.classify('Начальник автоколонны'), 'transport_head')
        self.assertEqual(snap.classify('Руководитель цепей поставок'), 'scm_head')

    def test_group_priority_logistics_before_transport(self):
        # 'логист' root wins over 'транспорт' because group order matters
        self.assertEqual(snap.classify('Руководитель транспортной логистики'), 'logistics_head')

    def test_non_management_and_excluded_titles(self):
        self.assertIsNone(snap.classify('Логист'))                 # no management word
        self.assertIsNone(snap.classify('Менеджер по логистике'))  # менеджер is not in BOSS list
        self.assertIsNone(snap.classify('Руководитель отдела продаж'))  # excluded: sales
        self.assertIsNone(snap.classify('Начальник отдела водоснабжения'))  # utility network, not SCM
        self.assertIsNone(snap.classify(''))
        self.assertIsNone(snap.classify(None))

    def test_yo_normalization(self):
        self.assertEqual(snap.classify('Руководитель отдела логистики'.replace('л', 'л')), 'logistics_head')
        self.assertEqual(snap.norm('Ёлка  Тест'), 'елка тест')


class SalaryTests(unittest.TestCase):
    def test_monthly_rur_gross_converted_to_net(self):
        v = {'salary': {'from': 100000, 'to': 200000, 'currency': 'RUR', 'gross': True}}
        self.assertEqual(snap.monthly_salary(v), (87000, 174000))

    def test_salary_range_month_preferred(self):
        v = {'salary_range': {'mode': {'id': 'MONTH'}, 'from': 50000, 'to': None,
                              'currency': 'RUR', 'gross': False},
             'salary': {'from': 1, 'to': 2, 'currency': 'RUR'}}
        self.assertEqual(snap.monthly_salary(v), (50000, None))

    def test_rejects_foreign_currency_and_implausible_values(self):
        self.assertIsNone(snap.monthly_salary({'salary': {'from': 3000, 'to': 4000, 'currency': 'USD'}}))
        self.assertIsNone(snap.monthly_salary({'salary': {'from': 100, 'to': None, 'currency': 'RUR'}}))
        self.assertIsNone(snap.monthly_salary({'salary': None}))
        self.assertIsNone(snap.monthly_salary({}))


class DescriptionSectionsTests(unittest.TestCase):
    HTML = ('<p><strong>Обязанности:</strong></p><ul>'
            '<li>Управление складом и персоналом</li><li>Контроль отгрузок</li></ul>'
            '<p><strong>Требования:</strong></p><ul><li>Опыт руководства от 3 лет</li></ul>'
            '<p><strong>Условия:</strong></p><ul><li>Оформление по ТК РФ</li></ul>')

    def test_sections_are_split(self):
        s = snap.description_sections(self.HTML)
        self.assertTrue(any('Управление складом' in x for x in s['duties']))
        self.assertTrue(any('Опыт руководства' in x for x in s['requirements']))
        self.assertTrue(any('ТК РФ' in x for x in s['conditions']))

    def test_empty_and_broken_html(self):
        empty = {'duties': [], 'requirements': [], 'conditions': []}
        self.assertEqual(snap.description_sections(''), empty)
        self.assertEqual(snap.description_sections(None), empty)

    def test_clip_limits(self):
        items = ['x' * 300] * 30
        out = snap.clip(items)
        self.assertEqual(len(out), snap.MAX_BULLETS)
        self.assertTrue(all(len(x) <= snap.MAX_BULLET_CHARS for x in out))
        self.assertTrue(out[0].endswith('…'))


class RankingTests(unittest.TestCase):
    RECORDS = [
        {'group': 'logistics_head', 'key_skills': ['WMS', 'Логистика'], 'duties': ['Управление складом'], 'duty_themes': [0], 'regional': False, 'employer': 'A'},
        {'group': 'logistics_head', 'key_skills': ['WMS'], 'duties': [], 'duty_themes': [], 'regional': True, 'employer': 'B'},
        {'group': 'warehouse_head', 'key_skills': ['WMS', 'Инвентаризация'], 'duties': ['Контроль отгрузок'], 'duty_themes': [0], 'regional': False, 'employer': 'C'},
    ]

    def test_weighted_ranking_counts_and_order(self):
        ranked, total = snap.weighted_ranking(self.RECORDS, snap.DEFAULT_WEIGHTS)
        self.assertEqual(total, 3)
        names = [name for name, _, _ in ranked]
        self.assertEqual(names[0], 'WMS')  # present in every record
        counts = {name: c for name, _, c in ranked}
        self.assertEqual(counts['WMS'], 3)

    def test_ranking_skips_records_without_skills(self):
        ranked, total = snap.weighted_ranking(
            [{'group': 'logistics_head', 'key_skills': []}], snap.DEFAULT_WEIGHTS)
        self.assertEqual((ranked, total), ([], 0))


class ProfileAndReportTests(unittest.TestCase):
    def test_real_profile_shape(self):
        profile = snap.load_profile()
        self.assertLessEqual(len(profile['current_skills']), 30)  # hh limit named in the profile note
        self.assertIn('can_claim', profile)
        self.assertIn('never_claim', profile)
        self.assertFalse(set(profile['can_claim']) & set(profile['never_claim']))

    def test_load_profile_missing_file(self):
        self.assertEqual(snap.load_profile(Path('/nonexistent/profile.json')), {})

    def test_report_from_committed_snapshot(self):
        snapshot = json.loads((ROOT / 'research' / 'hh_skills_snapshot.json').read_text(encoding='utf-8'))
        profile = snap.load_profile()
        text = snap.build_report(snapshot, profile)
        self.assertIn('hh', text.lower())
        # never-claim guardrail: legend and at least one ✗ mark stay in the report
        self.assertIn('не заявлять', text)
        self.assertIn('✗', text)

    def test_pct_and_cell(self):
        self.assertEqual(snap.pct(1, 4), '25%')
        self.assertEqual(snap.pct(1, 0), '—')
        self.assertEqual(snap.cell('a|b\nc'), 'a/b c')


if __name__ == '__main__':
    unittest.main()
