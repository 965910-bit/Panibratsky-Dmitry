"""Напоминание о незакрытых пунктах: разбор CSV, сборка и правила отправки."""
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import open_items_reminder as reminder


def write_csv(text):
    handle = tempfile.NamedTemporaryFile('w', suffix='.csv', delete=False,
                                         encoding='utf-8')
    handle.write(text)
    handle.close()
    return pathlib.Path(handle.name)


class LoadOpenItemsTests(unittest.TestCase):
    def test_only_open_rows_are_returned(self):
        path = write_csv(
            'status;item;owner_action;added\n'
            'открыто;Пункт А;Сделать А;2026-12-15\n'
            'закрыто;Пункт Б;Сделать Б;2026-12-15\n')
        try:
            items = reminder.load_open_items(path)
        finally:
            path.unlink()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['item'], 'Пункт А')
        self.assertEqual(items[0]['owner_action'], 'Сделать А')

    def test_unknown_status_fails_closed(self):
        path = write_csv('status;item;owner_action;added\nв работе;X;Y;2026-12-15\n')
        try:
            with self.assertRaises(SystemExit):
                reminder.load_open_items(path)
        finally:
            path.unlink()

    def test_missing_column_fails_closed(self):
        path = write_csv('status;item\nоткрыто;X\n')
        try:
            with self.assertRaises(SystemExit):
                reminder.load_open_items(path)
        finally:
            path.unlink()


class BuildMessageTests(unittest.TestCase):
    def test_message_lists_items_actions_and_footer(self):
        items = [{'item': 'Клик в боте', 'owner_action': 'Нажать ✅', 'added': '2026-12-15'}]
        message = reminder.build_message(items, (0, 7))
        self.assertIn('незакрытые пункты', message)
        self.assertIn('1. Клик в боте — Нажать ✅', message)
        self.assertIn('Открытых PR: 0; открытых issues: 7', message)
        self.assertIn('ОТКРЫТЫЕ-ПУНКТЫ.csv', message)

    def test_counts_are_optional(self):
        message = reminder.build_message(
            [{'item': 'X', 'owner_action': '', 'added': ''}], None)
        self.assertNotIn('Открытых PR', message)


class MainTests(unittest.TestCase):
    def test_sends_when_open_items_exist(self):
        path = write_csv(
            'status;item;owner_action;added\nоткрыто;Пункт;Действие;2026-12-15\n')
        with mock.patch.dict('os.environ', {'OPEN_ITEMS_CSV': str(path)}, clear=False), \
                mock.patch.object(reminder, 'github_open_counts', return_value=None), \
                mock.patch.object(reminder.telegram_report, 'send') as send:
            try:
                code = reminder.main()
            finally:
                path.unlink()
        self.assertEqual(code, 0)
        send.assert_called_once()
        self.assertIn('Пункт', send.call_args[0][0])

    def test_no_send_when_everything_closed(self):
        path = write_csv('status;item;owner_action;added\nзакрыто;X;Y;2026-12-15\n')
        with mock.patch.dict('os.environ', {'OPEN_ITEMS_CSV': str(path)}, clear=False), \
                mock.patch.object(reminder, 'github_open_counts', return_value=(0, 7)), \
                mock.patch.object(reminder.telegram_report, 'send') as send:
            try:
                code = reminder.main()
            finally:
                path.unlink()
        self.assertEqual(code, 0)
        send.assert_not_called()

    def test_repo_csv_is_valid(self):
        items = reminder.load_open_items(ROOT / 'audit' / 'ОТКРЫТЫЕ-ПУНКТЫ.csv')
        self.assertGreater(len(items), 0)
        for entry in items:
            self.assertTrue(entry['item'].strip())
            self.assertTrue(entry['owner_action'].strip())


if __name__ == '__main__':
    unittest.main()
