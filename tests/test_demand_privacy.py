"""Offline checks for private demand files and fail-closed workflow wiring."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import demand_exports as exports
from demand_paths import data_path, open_private, query_path, report_path

META = {'requested': {'from': '2026-11-26', 'to': '2026-12-02'},
        'actual': None, 'row_limit_reached': False}


class PrivateFilesTests(unittest.TestCase):
    def test_paths_use_runner_temp_or_ignored_local_defaults(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'RUNNER_TEMP': tmp}, clear=True):
            self.assertEqual(query_path('yandex').parent, Path(tmp))
            self.assertEqual(query_path('google').parent, Path(tmp))
            self.assertEqual(report_path().parent, Path(tmp))
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(str(query_path('google')), 'audit/продвижение/google-запросы.csv')
        ignore = (ROOT / '.gitignore').read_text(encoding='utf-8')
        self.assertIn('audit/продвижение/google-запросы.csv.json', ignore)
        self.assertIn('audit/продвижение/яндекс-запросы.csv.json', ignore)

    def test_write_is_private_and_failed_update_preserves_previous_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, 'private.txt')
            path.write_text('old', encoding='utf-8')
            path.chmod(0o644)
            with self.assertRaises(RuntimeError):
                with open_private(path) as out:
                    out.write('partial')
                    raise RuntimeError('simulated write failure')
            self.assertEqual(path.read_text(encoding='utf-8'), 'old')
            with open_private(path) as out:
                out.write('new')
            self.assertEqual(path.read_text(encoding='utf-8'), 'new')
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ['private.txt'])

    def test_symlink_and_special_output_are_refused_without_following(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp, 'other.txt')
            target.write_text('protected', encoding='utf-8')
            link = Path(tmp, 'link.txt')
            link.symlink_to(target)
            with self.assertRaises(OSError):
                with open_private(link) as out:
                    out.write('should not be written')
            self.assertTrue(link.is_symlink())
            self.assertEqual(target.read_text(encoding='utf-8'), 'protected')
            if hasattr(os, 'mkfifo'):
                fifo = Path(tmp, 'fifo')
                os.mkfifo(fifo)
                with self.assertRaises(OSError):
                    with open_private(fifo) as out:
                        out.write('should not block')

    def test_atomic_replacement_does_not_truncate_a_hard_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            original = Path(tmp, 'original.txt')
            linked = Path(tmp, 'linked.txt')
            original.write_text('protected', encoding='utf-8')
            os.link(original, linked)
            with open_private(linked) as out:
                out.write('private')
            self.assertEqual(original.read_text(encoding='utf-8'), 'protected')
            self.assertEqual(linked.read_text(encoding='utf-8'), 'private')


class ExportTests(unittest.TestCase):
    def test_round_trip_preserves_newlines_commas_and_formula_like_phrases(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv = Path(tmp, 'queries.csv')
            rows = [('=1+1, склад\nчасть', 5), ('другая', 1)]
            target = exports.write(csv, 'yandex', rows, META)
            payload = exports.read(target, expected_source='yandex')
            self.assertEqual(payload['rows'], [list(row) for row in rows])
            self.assertEqual(payload['requested'], META['requested'])
            self.assertEqual(target, data_path(csv))
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)

    def test_malformed_wrong_source_and_oversized_exports_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = exports.write(Path(tmp, 'x.csv'), 'yandex', [('склад', 1)], META)
            with self.assertRaises(exports.ExportError):
                exports.read(path, expected_source='google')
            payload = json.loads(path.read_text(encoding='utf-8'))
            for key, bad in [('version', True), ('source', []), ('requested', {'from': 'bad', 'to': 'bad'}),
                             ('actual', {'from': '2026-10-01', 'to': '2026-12-01'}),
                             ('row_limit_reached', 'false'), ('rows', [['abc', 0]])]:
                with self.subTest(key=key):
                    path.write_text(json.dumps({**payload, key: bad}), encoding='utf-8')
                    with self.assertRaises(exports.ExportError):
                        exports.read(path)
            path.write_bytes(b'x' * (exports.MAX_EXPORT_BYTES + 1))
            with self.assertRaises(exports.ExportError):
                exports.read(path)

    def test_reader_refuses_symlink_and_fifo(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = exports.write(Path(tmp, 'queries.csv'), 'google', [], META)
            link = Path(tmp, 'link.json')
            link.symlink_to(target)
            if hasattr(os, 'O_NOFOLLOW'):
                with self.assertRaises(exports.ExportError):
                    exports.read(link)
            if hasattr(os, 'mkfifo'):
                fifo = Path(tmp, 'fifo')
                os.mkfifo(fifo)
                with self.assertRaises(exports.ExportError):
                    exports.read(fifo)


class WorkflowPrivacyTests(unittest.TestCase):
    def test_all_demand_workflows_require_owner_opt_in_and_private_delivery(self):
        root = ROOT / '.github/workflows'
        for filename in ('weekly-demand.yml', 'yandex-queries-export.yml', 'google-queries-export.yml'):
            with self.subTest(workflow=filename):
                workflow = (root / filename).read_text(encoding='utf-8')
                self.assertIn("github.ref == 'refs/heads/main' && github.repository_id == '1102759388'", workflow)
                self.assertIn("vars.SCM_DEMAND_REPORTS_OWNER_CONFIRMED == '' || vars.SCM_DEMAND_REPORTS_OWNER_CONFIRMED == 'true'", workflow)
                self.assertIn('SCM_DEMAND_REPORTS_OWNER_CONFIRMED: ${{ vars.SCM_DEMAND_REPORTS_OWNER_CONFIRMED }}', workflow)
                self.assertNotIn('DEMAND_REPORT_APPROVED_CHAT_ID:', workflow)
                self.assertLess(workflow.index('--check-demand-approval'), workflow.index('scripts/yandex_queries.py')
                                if 'scripts/yandex_queries.py' in workflow else workflow.index('scripts/webmaster_google_queries.py'))
                self.assertIn('--require-demand-approval', workflow)
                self.assertIn('DEMAND_YANDEX_OUTCOME:', workflow)
                self.assertIn('DEMAND_GOOGLE_OUTCOME:', workflow)
                self.assertIn("steps.clean.outcome == 'success'", workflow)
                self.assertIn('steps.message.outcome == \'success\'', workflow)
                self.assertNotIn('actions/upload-artifact', workflow)
                self.assertNotIn('GITHUB_STEP_SUMMARY', workflow)
                self.assertNotIn('scripts/demand_coverage.py', workflow)
                self.assertNotIn('audit/продвижение/', workflow)
                self.assertIn('$RUNNER_TEMP/', workflow)
                self.assertIn('name: Remove temporary private report files\n        if: always()', workflow)
                self.assertGreater(workflow.index('name: Remove temporary private report files'),
                                   workflow.index('--require-demand-approval'))
        for filename in ('yandex-queries-export.yml', 'google-queries-export.yml'):
            self.assertIn("QUERIES_WINDOW_DAYS: '30'", (root / filename).read_text(encoding='utf-8'))

    def test_weekly_stops_sending_when_yandex_document_delivery_is_uncertain(self):
        workflow = (ROOT / '.github/workflows/weekly-demand.yml').read_text(encoding='utf-8')
        yandex = workflow.split('      - name: Send the Yandex JSON export privately\n', 1)[1]
        yandex = yandex.split('      - name: Send the Google JSON export privately\n', 1)[0]
        google = workflow.split('      - name: Send the Google JSON export privately\n', 1)[1]
        google = google.split('      - name: Mark unavailable sources\n', 1)[0]
        self.assertIn('id: yandex_document', yandex)
        self.assertNotIn('continue-on-error', yandex)
        self.assertIn("steps.message.outcome == 'success'", google)
        self.assertIn("steps.google.outcome == 'success'", google)
        self.assertIn("(steps.yandex.outcome != 'success' || steps.yandex_document.outcome == 'success')", google)


if __name__ == '__main__':
    unittest.main()
