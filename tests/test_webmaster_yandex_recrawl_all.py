import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import webmaster_yandex_recrawl_all as r


def fake_action(token, urls, apply, request=None, *, manage_sitemap=True):
    """Answers in the shape yandex_action returns, without the network."""
    assert len(urls) <= 5, 'guard of five must be respected'
    return {'sitemap': 'not_checked', 'recrawl': [
        {'url': u, 'status': 'would_submit' if not apply else 'accepted',
         'task_id': '00000000-0000-4000-8000-000000000000'} for u in urls]}


class BatchTests(unittest.TestCase):
    def test_five_at_a_time(self):
        self.assertEqual([len(b) for b in r.batches(list(range(12)), 5)], [5, 5, 2])

    def test_limit_one_still_works(self):
        self.assertEqual(len(list(r.batches([1], 5))), 1)


class RunTests(unittest.TestCase):
    def test_dry_run_submits_nothing(self):
        answer = r.run('token', limit=3, apply=False, action=fake_action)
        self.assertFalse(answer['applied'])
        self.assertEqual(answer['tally'], {'would_submit': 3})

    def test_fifty_is_sent_in_ten_batches_of_five(self):
        answer = r.run('token', limit=50, apply=True, action=fake_action)
        self.assertEqual(answer['requested'], 50)
        self.assertEqual(answer['tally'], {'accepted': 50})

    def test_limit_above_fifty_is_refused(self):
        with self.assertRaises(r.ActionError):
            r.run('token', limit=51, apply=False, action=fake_action)

    def test_zero_limit_is_refused(self):
        with self.assertRaises(r.ActionError):
            r.run('token', limit=0, apply=False, action=fake_action)

    def test_quota_exhausted_stops_counting_as_success(self):
        def exhausted(token, urls, apply, request=None, *, manage_sitemap=True):
            return {'sitemap': 'not_checked',
                    'recrawl': [{'url': u, 'status': 'quota_exhausted'} for u in urls]}
        answer = r.run('token', limit=5, apply=True, action=exhausted)
        self.assertEqual(answer['tally'], {'quota_exhausted': 5})

    def test_urls_come_from_the_canonical_pages(self):
        seen = []

        def spy(token, urls, apply, request=None, *, manage_sitemap=True):
            seen.extend(urls)
            return {'sitemap': 'not_checked', 'recrawl': []}
        r.run('token', limit=5, apply=False, action=spy)
        self.assertEqual(len(seen), 5)
        self.assertTrue(all(u.startswith('https://scm-news.ru/') for u in seen))


if __name__ == '__main__':
    unittest.main()
