import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import recrawl_json_queue as q  # noqa: E402

REV_A = 'a' * 40
REV_B = 'b' * 40


class RecrawlJsonQueueTests(unittest.TestCase):
    def test_load_missing_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = q.load_queue(Path(tmp) / 'missing.json')
            self.assertEqual(state, {'version': 1, 'cursor': None, 'items': {}})

    def test_save_and_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'sub' / 'queue.json'
            state = q.load_queue(path)
            q.enqueue(state, ['https://scm-news.ru/a.html'], REV_A)
            q.save_queue(path, state)
            loaded = q.load_queue(path)
            self.assertEqual(loaded['items']['https://scm-news.ru/a.html']['state'], 'pending')

    def test_in_flight_and_uncertain_are_not_overwritten(self):
        state = q.load_queue(Path('/nonexistent/queue.json'))
        q.enqueue(state, ['https://scm-news.ru/a.html', 'https://scm-news.ru/b.html'], REV_A)
        claimed = q.claim_next(state, limit=1)
        self.assertEqual(len(claimed), 1)
        q.mark_uncertain(state, 'https://scm-news.ru/b.html')

        q.enqueue(state, ['https://scm-news.ru/a.html', 'https://scm-news.ru/b.html'], REV_B)
        self.assertEqual(state['items']['https://scm-news.ru/a.html']['state'], 'in_flight')
        self.assertEqual(state['items']['https://scm-news.ru/b.html']['state'], 'uncertain')

    def test_mark_done_records_sent_revision_and_task_id(self):
        state = q.load_queue(Path('/nonexistent/queue.json'))
        q.enqueue(state, ['https://scm-news.ru/a.html'], REV_A)
        q.claim_next(state, limit=1)
        q.mark_done(state, 'https://scm-news.ru/a.html', task_id='task-123')
        item = state['items']['https://scm-news.ru/a.html']
        self.assertEqual(item['state'], 'done')
        self.assertEqual(item['sent_revision'], REV_A)
        self.assertEqual(item['task_id'], 'task-123')

    def test_enqueue_deployment_advances_cursor(self):
        state = q.load_queue(Path('/nonexistent/queue.json'))
        urls = q.enqueue_deployment(
            state,
            REV_B,
            REV_A,
            ancestor=lambda a, b: a == REV_A and b == REV_B,
            changed=lambda a, b: ['https://scm-news.ru/new.html'],
        )
        self.assertEqual(urls, ['https://scm-news.ru/new.html'])
        self.assertEqual(state['cursor'], REV_B)


if __name__ == '__main__':
    unittest.main()
