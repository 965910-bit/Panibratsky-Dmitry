"""Demand-versus-coverage has three ways to lie, all found on real data here.

1. Counting words that only appear in a search placeholder or aria-label.
2. Treating a single passing mention as a page about the topic.
3. Letting a synonym match on part of the query, so "инкотермс 2020 таблица"
   was reported as covered by a page containing only "incoterms".
"""
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import demand_coverage as d


class ParsingTests(unittest.TestCase):
    def test_tab_separated_paste_is_read(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, 'w.csv')
            p.write_text('Поисковый запрос\tПоказы\nоборачиваемость запасов\t12400\n', encoding='utf-8')
            self.assertEqual(d.read_wordstat(p), [('оборачиваемость запасов', 12400)])

    def test_header_and_zero_rows_are_dropped(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, 'w.csv')
            p.write_text('запрос\tпоказы\nа\t0\nб\t5\n', encoding='utf-8')
            self.assertEqual([r[1] for r in d.read_wordstat(p)], [5])


class ParserNumberTests(unittest.TestCase):
    """A real query contained '№4 (13), 2026' and the old parser read it as an
    impression count of 2026, which turned a 53-impression table into 20313."""

    def test_number_in_the_phrase_is_not_the_count(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, 'w.csv')
            p.write_text('запрос\tпоказы\nжурнал «логистика 360» №4 (13), 2026\t1\n',
                         encoding='utf-8')
            self.assertEqual(d.read_wordstat(p), [('журнал «логистика 360» №4 (13), 2026', 1)])

    def test_row_without_a_trailing_number_is_skipped(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, 'w.csv')
            p.write_text('запрос\tпоказы\nсклад\tмного\n', encoding='utf-8')
            self.assertEqual(d.read_wordstat(p), [])


class BodyTextTests(unittest.TestCase):
    def test_placeholder_does_not_count_as_content(self):
        html = '<p>склад</p><input placeholder="таможня, лидеры">'
        self.assertNotIn('таможен', d.body_text(html))

    def test_aria_label_and_alt_do_not_count(self):
        html = '<img alt="инкотермс"><button aria-label="фрахт">x</button>'
        text = d.body_text(html)
        self.assertNotIn('инкоте', text)
        self.assertNotIn('фрахт', text)

    def test_script_and_style_do_not_count(self):
        html = '<script>var x="кросс-докинг"</script><style>.a{}</style><p>текст</p>'
        self.assertNotIn('кросс', d.body_text(html))


class DepthTests(unittest.TestCase):
    def test_one_mention_is_thin_not_covered(self):
        pages = {'a.html': set(d.words('инкотермс и всё'))}
        texts = {'a.html': 'инкотермс и всё'}
        report = d.analyse([('инкотермс', 100)], pages, texts)
        self.assertEqual(report[0]['status'], 'thin')

    def test_repeated_mention_is_covered(self):
        text = 'инкотермс инкотермс инкотермс'
        pages = {'a.html': set(d.words(text))}
        report = d.analyse([('инкотермс', 100)], pages, {'a.html': text})
        self.assertEqual(report[0]['status'], 'covered')

    def test_absent_topic_is_a_gap(self):
        report = d.analyse([('фрахт', 50)], {'a.html': set(d.words('склад'))}, {'a.html': 'склад'})
        self.assertEqual(report[0]['status'], 'gap')


class AliasTests(unittest.TestCase):
    def test_alias_replaces_the_misspelled_term(self):
        variants = d.variants('драй-порт что это')
        self.assertIn(['дропши'], variants)

    def test_alias_never_matches_part_of_a_query(self):
        """The bug: 'инкотермс 2020 таблица' matched on 'incoterms' alone."""
        for variant in d.variants('инкотермс 2020 таблица'):
            self.assertIn('2020', variant)
            # Compare against the stemmer's own output rather than a literal:
            # 'таблица' stems to 'таблиц', and hard-coding 'табли' tested the
            # test, not the code.
            self.assertIn(d.words('таблица')[0], variant)

    def test_alias_set_has_no_broad_synonym(self):
        """'прямая поставка' matched any page mentioning 'прямая' and 'поставка'."""
        for alias, synonyms in d.ALIASES.items():
            for synonym in synonyms:
                # Ask the real function instead of re-implementing its filter:
                # the hand-written copy disagreed with it on 's&t' and failed
                # a correct synonym set.
                content = d.words(synonym)
                self.assertTrue(content, alias + ': пустой синоним')
                self.assertLessEqual(len(content), 2, alias + ': слишком общий')

    def test_empty_alias_list_is_not_a_variant(self):
        """A key mapped to [] used to create a bogus all-empty variant."""
        for alias, synonyms in d.ALIASES.items():
            if synonyms:
                continue
            query = alias + ' тест'
            variants = d.variants(query)
            self.assertEqual(len(variants), 1, alias)


class SummaryTests(unittest.TestCase):
    def test_shares_add_up_to_whole(self):
        pages = {'a.html': set(d.words('инкотермс инкотермс'))}
        texts = {'a.html': 'инкотермс инкотермс'}
        report = d.analyse([('инкотермс', 100), ('фрахт', 100)], pages, texts)
        result = d.summary(report)
        self.assertEqual(result['demand_covered'] + result['demand_thin'] + result['demand_gap'],
                         result['demand_total'])

    def test_empty_demand_does_not_divide_by_zero(self):
        self.assertIsNone(d.summary([])['share_covered'])


if __name__ == '__main__':
    unittest.main()
