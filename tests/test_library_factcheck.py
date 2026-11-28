from html.parser import HTMLParser
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CardParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cards = []
        self.current = None
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self.current is None and tag == 'div' and 'kpi-card' in attrs.get('class', '').split():
            self.current = {'text': [], 'links': []}
            self.depth = 1
        elif self.current is not None:
            if tag == 'div': self.depth += 1
            if tag == 'a': self.current['links'].append(attrs.get('href'))

    def handle_endtag(self, tag):
        if self.current is not None and tag == 'div':
            self.depth -= 1
            if self.depth == 0:
                self.cards.append(self.current)
                self.current = None

    def handle_data(self, data):
        if self.current is not None: self.current['text'].append(data)


class LibraryFactcheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = (ROOT/'library.html').read_text(encoding='utf-8')
        parser = CardParser(); parser.feed(cls.library); cls.cards = parser.cards

    def card(self, name):
        matches = [card for card in self.cards if name in ' '.join(card['text'])]
        self.assertEqual(len(matches), 1, name)
        return matches[0], ' '.join(matches[0]['text'])

    def test_case_is_attributed_and_not_generalized(self):
        card, text = self.card('Экономический эффект RPA')
        self.assertIn('377 млн руб.', text)
        self.assertIn('1 июня 2023 года', text)
        self.assertIn('не независимый аудит', text)
        self.assertNotIn('превысил 377', text)
        self.assertNotIn('30%', text)
        self.assertIn('https://rpanext.ru/news/tstr-nekst-provel-iv-ezhegodnuyu-konferentsiyu-rpa-connect-formula-effekta/', card['links'])

    def test_fte_is_time_equivalent_not_automatically_money_or_headcount(self):
        _, text = self.card('FTE-эквивалент (Full-Time Equivalent)')
        self.assertIn('за тот же период', text)
        self.assertIn('не обязательно сокращение персонала или денежных расходов', text)

    def test_accuracy_is_clear_about_units_zero_and_negative_values(self):
        card, text = self.card('Точность прогнозов ML-моделей')
        self.assertIn('100% – MAPE', text)
        self.assertIn('если MAPE выражена в процентах', text)
        self.assertIn('нулевом факте', text)
        self.assertIn('отрицательной', text)
        self.assertNotIn('ПЭК', text)
        self.assertIn('https://otexts.com/fpp3/toolbox.html#sec-accuracy', card['links'])

    def test_sla_targets_are_contextual_and_penalty_ratio_is_not_compliance(self):
        for label in ('On-Time Delivery (OTD) по SLA', 'In-Full Delivery по SLA',
                      'Order Accuracy по SLA', 'Damage-Free Rate по SLA'):
            _, text = self.card(label)
            self.assertIn('договор', text)
            self.assertNotIn('Цель: ≥', text)
        _, text = self.card('Использование лимита штрафов по SLA')
        self.assertIn('не измеряет степень соблюдения SLA', text)
        self.assertIn('если он положителен', text)

    def test_new_measure_cards_have_consistent_units_and_limits(self):
        for label, fragments in {
            'Один вариант по заказам:': ('по заказам', 'не обязательно вызвана перевозчиком'),
            'Damage Rate': ('той же когорты', 'ответственность'),
            'Stockout Rate': ('наблюдавшиеся дни', 'не равна доле неудовлетворённого спроса'),
            'Inventory Accuracy': ('проверенных позиций', 'абсолютной величины расхождений'),
            'Transport Utilization': ('осевые нагрузки', 'отношение сумм'),
            'Net Promoter Score (NPS)': ('9–10', '0–6', 'не доказанное поведение', 'универсальный показатель удовлетворённости CSI'),
        }.items():
            _, text = self.card(label)
            for fragment in fragments:
                self.assertIn(fragment, text, (label, fragment))
        self.assertNotIn('Customer Satisfaction Index (CSI) / NPS', self.library)

    def test_operational_kpis_state_bases_and_limitations(self):
        for label, fragments in {
            'Inventory Turnover': ('средняя стоимость сопоставимого запаса', 'не буквальное число'),
            'Pick Accuracy': ('все проверенные строки', 'не смешивайте строки'),
            'Order Picking Productivity': ('человеко-часы', 'точностью и безопасностью'),
            'Space Utilization': ('доступная для хранения площадь', 'обязательные проходы'),
            'Deadhead Percentage': ('тех же рейсов', 'нулевой общий пробег'),
            'Cost Per Kilometer (CPK)': ('той же деятельности и периода', 'нулевом пробеге'),
            'Average Delivery Time': ('завершённых доставок', 'незавершённые доставки'),
            'Backorder Rate': ('все принятые заказы этой когорты', 'потерянной продажи', 'не срез текущего'),
        }.items():
            _, text = self.card(label)
            for fragment in fragments:
                self.assertIn(fragment, text, (label, fragment))

    def test_procurement_and_tender_metrics_use_consistent_cohorts(self):
        for label, fragments in {
            'Spend Under Management': ('стоимость закупок', 'разные базы не сравнимы'),
            'Maverick Spend (Нерегламентированные закупки)': ('по стоимости', 'не обязательно дополнение до 100%'),
            'Supplier Defect Rate': ('проверенные единицы', 'выборочный контроль'),
            'Вариант по заявкам:': ('с известным итоговым решением', 'не обязательно означает подписанный договор'),
            'Bid-to-Win Ratio': ('той же когорты', 'не смешивайте заявки'),
        }.items():
            _, text = self.card(label)
            for fragment in fragments:
                self.assertIn(fragment.lower(), text.lower(), (label, fragment))

    def test_platform_metrics_do_not_restore_misleading_old_formulas(self):
        page = (ROOT/'scm-platform/library.html').read_text(encoding='utf-8')
        for obsolete in ('(Выручка – Логистические расходы) / Выручка',
                         'Кол-во доставленных единиц с первой попытки',
                         'Количество отгруженных единиц (или тонно-километры)',
                         'Customer Satisfaction Index (CSI) / NPS',
                         '(1 – Дефекты на миллион / 1 000 000)'):
            self.assertNotIn(obsolete, page)
        for corrected in ('сопоставимым базам',
                          'Это не первая попытка доставки', 'не прибыль и не рентабельность',
                          'не обязательно весь след', 'не CSI или подтверждённое поведение'):
            self.assertIn(corrected, page)

    def test_removed_unverified_effects_are_not_repeated_on_related_pages(self):
        pages = ['library.html', 'scm-platform/library.html', 'scm-platform/inventory-methodology.html']
        for name in pages:
            text = (ROOT/name).read_text(encoding='utf-8')
            with self.subTest(page=name):
                self.assertNotIn('сокращать дефекты на 50-70%', text)
                self.assertNotIn('уменьшать время выполнения заказов на 30-40%', text)
                self.assertIn('проверен', text)
        for text in ('Лидеры достигают 95–98%', 'в России пока ~23%',
                     'В ПЭК внедрение машинного обучения', 'логистические компании достигали до 50%'):
            self.assertNotIn(text, self.library)
        self.assertNotIn('MAPE &lt;10%', (ROOT/'scm-platform/inventory-methodology.html').read_text(encoding='utf-8'))

if __name__ == '__main__': unittest.main()
