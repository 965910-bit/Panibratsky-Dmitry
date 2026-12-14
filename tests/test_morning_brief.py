"""Unit tests for scripts/morning_brief.py — offline fixtures."""
import datetime
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('morning_brief', ROOT / 'scripts' / 'morning_brief.py')
brief = importlib.util.module_from_spec(spec)
spec.loader.exec_module(brief)

TODAY = datetime.date(2026, 12, 15)


def item(link, title, source='АТИ (новости)', category='логистика', pub=None):
    return {'link': link, 'title': title, 'source': source, 'category': category,
            'pubDate': pub or '2026-12-14'}


class MorningBriefTests(unittest.TestCase):
    def test_full_brief_has_all_sections(self):
        feed = [item('a', 'Новая WMS на складе'), item('b', 'Тарифы на перевозки выросли')]
        history = {'2026-12-14': {'new': 7, 'topics': {'Склады': 6}, 'sources': {'АТИ (новости)': 7}},
                   '2026-12-06': {'new': 1, 'topics': {'Склады': 1}, 'sources': {}}}
        hh = [('Руководители склада', {'total_vacancies': 3365, 'salary_sample_size': 2712,
                                       'salary_stats': {'avg': 95358}, 'date_from': '2026-11-14'})]
        text = brief.build_brief(feed, history, hh,
                                 [{'title': 'Минтранс'}], {'values': ['1 234,5']}, today=TODAY)
        self.assertIn('Утренний бриф', text)
        self.assertIn('собрано (2026-12-14): 7', text)
        self.assertIn('Главное по релевантности', text)
        self.assertIn('Новая WMS на складе', text)
        self.assertIn('Темы недели', text)
        self.assertIn('Руководители склада', text)
        self.assertIn('95 358 ₽', text)
        self.assertIn('Гос. RSS: 1 заголовков', text)
        self.assertIn('ATI индексы: 1 значений', text)

    def test_silent_contours_are_shown_as_silent(self):
        text = brief.build_brief([], {}, [], [], None, today=TODAY)
        self.assertIn('не собрано', text)
        self.assertIn('источники молчат', text)
        self.assertIn('данных нет', text)

    def test_brief_is_capped_for_telegram(self):
        feed = [item(f'l{i}', 'Складская логистика и управление запасами ' * 6) for i in range(40)]
        text = brief.build_brief(feed, {}, [], [], None, today=TODAY)
        self.assertLessEqual(len(text), brief.MAX_CHARS)


if __name__ == '__main__':
    unittest.main()
