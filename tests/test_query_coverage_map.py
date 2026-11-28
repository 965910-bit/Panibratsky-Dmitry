import csv
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


class IDs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == 'id':
                self.ids.add(value)


class QueryCoverageMapTest(unittest.TestCase):
    def test_curated_hypotheses_reference_real_local_targets(self):
        with (ROOT / 'audit/СЕМАНТИКА-ЯНДЕКС-GOOGLE-РОССИЯ.csv').open(encoding='utf-8-sig', newline='') as f:
            source = {row['Фраза для проверки']: row for row in csv.DictReader(f)}
        with (ROOT / 'audit/СОПОСТАВЛЕНИЕ-ЗАПРОСОВ-И-СТРАНИЦ.csv').open(encoding='utf-8', newline='') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), len(source))
        seen = set()
        for row in rows:
            phrase = row['Гипотеза запроса']
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, source)
                self.assertNotIn(phrase, seen)
                seen.add(phrase)
                self.assertEqual(row['Приоритет исходного списка'], source[phrase]['Приоритет по цели'])
                self.assertEqual(row['Прежняя страница для оценки'], source[phrase]['Страница для оценки'])
                self.assertEqual(row['Индексация и показы'], 'не проверены')
                self.assertTrue(row['Граница соответствия'])
                url = urlsplit(row['Кандидат текущего сайта'])
                self.assertFalse(url.scheme or url.netloc or url.query)
                self.assertNotIn('..', Path(url.path).parts)
                path = ROOT / url.path
                self.assertTrue(path.is_file())
                if url.fragment:
                    parser = IDs()
                    parser.feed(path.read_text(encoding='utf-8'))
                    self.assertIn(url.fragment, parser.ids)

    def test_commercial_intent_is_not_confused_with_offered_services(self):
        with (ROOT / 'audit/СОПОСТАВЛЕНИЕ-ЗАПРОСОВ-И-СТРАНИЦ.csv').open(encoding='utf-8', newline='') as f:
            rows = {row['Гипотеза запроса']: row for row in csv.DictReader(f)}
        self.assertIn('не услуга подбора', rows['найти директора по логистике']['Граница соответствия'])
        self.assertIn('не подтверждено', rows['корпоративное обучение SCM']['Граница соответствия'])
        self.assertIn('не полная фактическая себестоимость', rows['как рассчитать стоимость перевозки']['Граница соответствия'])
