import csv
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class IncidentUpdateContentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8')
        found = re.search(r'<article id="incident-status-update".*?</article>', cls.html, re.S)
        if not found:
            raise AssertionError('No incident update scenario')
        cls.article = found.group()
        with (ROOT / 'audit/КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv').open(encoding='utf-8', newline='') as f:
            cls.queue = {int(row['номер']): row for row in csv.DictReader(f)}

    def test_cohort_and_range_of_possible_on_time_share(self):
        on_time, late, undelivered, unknown = 120, 30, 20, 30
        total = on_time + late + undelivered + unknown
        self.assertEqual(total, 200)
        self.assertEqual(late + undelivered, 50)
        outcomes = [(on_time + unknown_on_time) / total for unknown_on_time in range(unknown + 1)]
        self.assertEqual((min(outcomes), max(outcomes)), (0.60, 0.75))
        for phrase in ('все обещанные интервалы доставки уже закончились',
                       'без отмен, возвратов и дублей',
                       'подтверждённые статусы корректны',
                       '120 вовремя + 30 с опозданием + 20 не доставлены + 30 неизвестно = 200',
                       '120 / 200 = 60%', '(120 + 30) / 200 = 75%', '60–75%',
                       'не статистический доверительный интервал', 'не является OTIF'):
            self.assertIn(phrase, self.article)

    def test_update_does_not_promise_a_recovery_or_invent_a_cause(self):
        for phrase in ('факты отдельно от предварительных оценок',
                       'Если срок восстановления неизвестен, не обещайте его',
                       'обязательные сообщения не задерживайте',
                       'Причина и сроки завершения пока не подтверждены',
                       'следующее обновление — в 17:00',
                       'нет обещания восстановить доставку к 17:00',
                       'Не подменяйте подтверждение получения автоматической отправкой',
                       'не раскрывайте персональные данные',
                       'угрозе жизни и здоровью', 'не инструкция по реагированию'):
            self.assertIn(phrase.lower(), self.article.lower())

    def test_sources_are_public_health_context_not_a_delivery_rule(self):
        for url in ('https://www.cdc.gov/field-epi-manual/php/chapters/communicating-investigation.html',
                    'https://www.who.int/news-room/questions-and-answers/item/emergencies-risk-communication'):
            self.assertIn(f'href="{url}"', self.article)
        for phrase in ('чрезвычайным ситуациям в здравоохранении',
                       'не устанавливают правила клиентских уведомлений',
                       'не пересказ книг или кейса', 'полные тексты не изучены'):
            self.assertIn(phrase, self.article)

    def test_navigation_and_unconfirmed_full_content(self):
        self.assertEqual(self.html.count('id="incident-status-update"'), 1)
        toc = re.search(r'<section id="chapters">.*?</section>', self.html, re.S).group()
        self.assertIn('href="#incident-status-update"', toc)
        wiki = (ROOT / 'wiki.html').read_text(encoding='utf-8')
        self.assertEqual(wiki.count('href="scm-reading-practice.html#incident-status-update"'), 1)
        network = (ROOT / 'scm-network-operations.html').read_text(encoding='utf-8')
        self.assertIn('href="scm-reading-practice.html#incident-status-update"', network)
        self.assertIn('href="scm-network-operations.html#continuity"', self.article)
        for number in (64, 98, 102, 109, 118):
            with self.subTest(book=number):
                self.assertIn(f'href="#book-{number}"', self.article)
                card = re.search(fr'<li id="book-{number}">.*?</li>', self.html, re.S).group()
                self.assertIn('href="#incident-status-update"', card)
                self.assertIn('не пересказ книги или кейса', card)
                self.assertIn('#incident-status-update', self.queue[number]['ссылки_из_карточки'])
                self.assertEqual(self.queue[number]['проверка_полного_содержания'], 'не подтверждена')


if __name__ == '__main__':
    unittest.main()
