"""Unit tests for scripts/hh_skills_diff.py — offline, synthetic snapshots."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('hh_skills_diff', ROOT / 'scripts' / 'hh_skills_diff.py')
diff = importlib.util.module_from_spec(spec)
spec.loader.exec_module(diff)


def rec(group, skills, salary_group=None):
    return {'group': group, 'key_skills': skills, 'duties': ['Управление складом'],
            'duty_themes': [], 'regional': False, 'employer': 'X'}


def snapshot(date, records, salary_from=100000, salary_to=150000):
    return {
        'generated_at': date,
        'records': records,
        'groups': {'logistics_head': {
            'label': 'Логистика', 'cards': len(records), 'with_key_skills': len(records),
            'salary_net_month': {'from_median': salary_from, 'to_median': salary_to}}},
    }


PROFILE = {'current_skills': ['WMS', 'Логистика'], 'can_claim': ['Планирование'], 'never_claim': ['ВЭД']}

OLD = snapshot('2026-11-01', [rec('logistics_head', ['WMS'])] * 9 + [rec('logistics_head', ['Логистика'])])
NEW = snapshot('2026-12-01', [rec('logistics_head', ['WMS'])] * 4 + [rec('logistics_head', ['Планирование'])] * 6,
               salary_from=130000, salary_to=170000)


class DiffTests(unittest.TestCase):
    def test_reports_counts_and_salary_delta(self):
        text = diff.build_diff(OLD, NEW, PROFILE)
        self.assertIn('Открыто карточек: 10 (было 10, +0)', text)
        self.assertIn('100 000 → 130 000', text)
        self.assertIn('Можно добавить в резюме', text)
        self.assertIn('Планирование', text)

    def test_identical_snapshots_say_stable(self):
        text = diff.build_diff(OLD, OLD, PROFILE)
        self.assertIn('Существенных изменений', text)

    def test_resume_skill_falling_out_is_flagged(self):
        # WMS drops from 90% to 40% share while ranking stays small; craft a fall out of top-60
        many = [rec('logistics_head', [f'Skill {i}']) for i in range(70)]
        new = snapshot('2026-12-01', many)
        old = snapshot('2026-11-01', [rec('logistics_head', ['WMS'])] + many)
        text = diff.build_diff(old, new, PROFILE)
        self.assertIn('Резюме:', text)

    def test_cli_usage_error(self):
        self.assertEqual(diff.main([]), 2)


if __name__ == '__main__':
    unittest.main()
