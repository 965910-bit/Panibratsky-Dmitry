import contextlib
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import validate_hh_publication as check

NOW = datetime(2026, 11, 22, 12, tzinfo=timezone.utc)


def snapshot(kind, at):
    return {'schema_version': 1, 'source': 'hh.ru API', 'queries': list(check.QUERIES[kind]),
            'date_from': (at - timedelta(days=30)).date().isoformat(),
            'total_vacancies': 4, 'salary_sample_size': 2,
            'salary_stats': {'avg': 100, 'min': 80, 'max': 120},
            'top_skills': [{'skill': 'управление запасами', 'count': 2}],
            'experience_distribution': {'no_experience': 2, 'between_1_and_3': 1,
                                        'between_3_and_6': 1, 'more_than_6': 0},
            'avg_salary_by_region': {'Москва': 100},
            'timeline': [{'date': (at - timedelta(days=1)).date().isoformat(), 'count': 2},
                         {'date': at.date().isoformat(), 'count': 2}],
            'updated_at': at.isoformat()}


def fixtures():
    baseline = {kind: snapshot(kind, NOW - timedelta(days=7)) for kind in check.QUERIES}
    baseline['history'] = {'schema_version': 1, 'source': 'hh.ru API', 'series': {
        kind: [check.summary(baseline[kind])] for kind in check.QUERIES}}
    new = {kind: snapshot(kind, NOW - timedelta(minutes=2)) for kind in check.QUERIES}
    new['history'] = copy.deepcopy(baseline['history'])
    for kind in check.QUERIES:
        new['history']['series'][kind].append(check.summary(new[kind]))
    return baseline, new


class SnapshotTests(unittest.TestCase):
    def test_valid_bounded_data_and_append_only_history_pass(self):
        baseline, new = fixtures()
        self.assertIsNone(check.validate(baseline, new, now=NOW))

    def test_missing_salary_is_represented_consistently(self):
        baseline, new = fixtures()
        d = new['warehouse']
        d['salary_sample_size'] = 0
        d['salary_stats'] = {'avg': None, 'min': None, 'max': None}
        d['avg_salary_by_region'] = {}
        new['history']['series']['warehouse'][-1] = check.summary(d)
        check.validate(baseline, new, now=NOW)
        d['salary_stats']['avg'] = 0
        with self.assertRaises(check.ValidationError): check.validate(baseline, new, now=NOW)

    def test_bad_shapes_counts_or_untrusted_labels_are_rejected(self):
        def extra(d): d['secret'] = 'unexpected'
        def source(d): d['source'] = 'other'
        def queries(d): d['queries'] = ['other']
        def boolean_total(d): d['total_vacancies'] = True
        def excessive_total(d): d['total_vacancies'] = 4001
        def too_many_samples(d): d['salary_sample_size'] = 5
        def bad_average(d): d['salary_stats']['avg'] = 1
        def bad_region(d): d['avg_salary_by_region'] = {'<script>': 1}
        def email_region(d): d['avg_salary_by_region'] = {'name@example.test': 1}
        def control_region(d): d['avg_salary_by_region'] = {'region\nline': 1}
        def special_region(d): d['avg_salary_by_region'] = {'__proto__': 1}
        def no_regions(d): d['avg_salary_by_region'] = {}
        def too_many_regions(d): d['avg_salary_by_region'] = {'one': 1, 'two': 2, 'three': 3}
        def excessive_experience(d): d['experience_distribution']['no_experience'] = 5
        def duplicate_skill(d): d['top_skills'].append(dict(d['top_skills'][0]))
        def excessive_skill(d): d['top_skills'][0]['count'] = 5
        def bad_timeline_total(d): d['timeline'][0]['count'] = 3
        def duplicated_day(d): d['timeline'][1]['date'] = d['timeline'][0]['date']
        def future_day(d): d['timeline'][1]['date'] = (NOW + timedelta(days=2)).date().isoformat()
        for mutation in (extra, source, queries, boolean_total, excessive_total, too_many_samples,
                         bad_average, bad_region, email_region, control_region, special_region,
                         no_regions, too_many_regions, excessive_experience, duplicate_skill,
                         excessive_skill, bad_timeline_total, duplicated_day, future_day):
            with self.subTest(mutation=mutation.__name__):
                baseline, new = fixtures()
                mutation(new['warehouse'])
                with self.assertRaises((check.ValidationError, KeyError, TypeError)):
                    check.validate(baseline, new, now=NOW)

    def test_stale_future_or_wrong_window_is_rejected(self):
        for at in (NOW - timedelta(minutes=46), NOW + timedelta(minutes=6)):
            with self.subTest(at=at):
                baseline, new = fixtures()
                new['warehouse'] = snapshot('warehouse', at)
                new['history']['series']['warehouse'][-1] = check.summary(new['warehouse'])
                with self.assertRaises(check.ValidationError): check.validate(baseline, new, now=NOW)
        baseline, new = fixtures()
        new['warehouse']['date_from'] = '2026-01-01'
        with self.assertRaises(check.ValidationError): check.validate(baseline, new, now=NOW)
        baseline, new = fixtures()
        new['warehouse']['updated_at'] = '2026-11-22T12:00:00'
        with self.assertRaises(check.ValidationError): check.validate(baseline, new, now=NOW)

    def test_midnight_boundary_allows_a_day_offset_not_an_arbitrary_window(self):
        now = datetime(2026, 11, 23, 0, 5, tzinfo=timezone.utc)
        baseline, new = fixtures()
        for kind in check.QUERIES:
            d = snapshot(kind, now)
            d['date_from'] = (now - timedelta(days=31)).date().isoformat()
            d['timeline'] = [{'date': (now + timedelta(days=1)).date().isoformat(), 'count': 4}]
            new[kind] = d
            new['history']['series'][kind][-1] = check.summary(d)
        check.validate(baseline, new, now=now)

    def test_nonfinite_or_extreme_numbers_are_rejected(self):
        for value in (float('nan'), float('inf'), 0, -1, True, 10_000_000_000, 10**1000):
            with self.subTest(value=str(value)[:24]):
                baseline, new = fixtures()
                new['warehouse']['avg_salary_by_region']['Москва'] = value
                with self.assertRaises(check.ValidationError): check.validate(baseline, new, now=NOW)


class HistoryTests(unittest.TestCase):
    def test_history_must_preserve_existing_entries_and_match_current_snapshots(self):
        def erase_before(base, new): new['history']['series']['warehouse'].pop(0)
        def change_before(base, new): new['history']['series']['warehouse'][0]['total_vacancies'] = 2
        def alter_new(base, new): new['history']['series']['warehouse'][-1]['salary_avg'] = 1
        def change_json_type(base, new): new['history']['series']['warehouse'][0]['total_vacancies'] = 4.0
        def unexpected_field(base, new): new['history']['series']['warehouse'][-1]['raw'] = 'x'
        def extra_series(base, new): new['history']['series']['other'] = []
        def inconsistent_baseline(base, new): base['warehouse']['total_vacancies'] = 3
        for mutation in (erase_before, change_before, alter_new, change_json_type, unexpected_field,
                         extra_series, inconsistent_baseline):
            with self.subTest(mutation=mutation.__name__):
                baseline, new = fixtures()
                mutation(baseline, new)
                with self.assertRaises((check.ValidationError, KeyError, TypeError)):
                    check.validate(baseline, new, now=NOW)

    def test_truncation_only_drops_oldest_at_156_entries(self):
        baseline, new = fixtures()
        for kind in check.QUERIES:
            current = copy.deepcopy(check.summary(baseline[kind]))
            entries = []
            for index in range(156):
                item = copy.deepcopy(current)
                item['updated_at'] = (NOW - timedelta(days=162-index)).isoformat()
                entries.append(item)
            baseline[kind]['updated_at'] = entries[-1]['updated_at']
            baseline['history']['series'][kind] = entries
            new['history']['series'][kind] = entries[1:] + [check.summary(new[kind])]
        check.validate(baseline, new, now=NOW)
        new['history']['series']['warehouse'] = baseline['history']['series']['warehouse'][:-1] + [check.summary(new['warehouse'])]
        with self.assertRaises(check.ValidationError): check.validate(baseline, new, now=NOW)

    def test_new_timestamp_must_advance_past_base(self):
        baseline, new = fixtures()
        new['warehouse']['updated_at'] = baseline['warehouse']['updated_at']
        new['history']['series']['warehouse'][-1] = check.summary(new['warehouse'])
        with self.assertRaises(check.ValidationError): check.validate(baseline, new, now=NOW)


class InputTests(unittest.TestCase):
    def test_json_rejects_duplicate_keys_nan_and_oversize(self):
        self.assertEqual(check.parse_json(b'{"a":1}'), {'a': 1})
        for raw in (b'{"a":1,"a":2}', b'{"a":{"x":1,"x":2}}',
                    b'{"a":NaN}', b'{"a":Infinity}', b'\xff', b'x' * (check.MAX_BYTES + 1)):
            with self.subTest(raw=raw[:40]):
                with self.assertRaises((check.ValidationError, ValueError, UnicodeError)):
                    check.parse_json(raw)

    def test_reads_only_the_exact_checkout_and_regular_candidate_files(self):
        baseline, new = fixtures()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def git(*args):
                return subprocess.run(['git', *args], cwd=root, check=True, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE).stdout.decode().strip()
            git('init', '-q')
            git('config', 'user.name', 'Fixture')
            git('config', 'user.email', 'fixture@example.invalid')
            for kind, name in check.NAMES.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(baseline[kind], ensure_ascii=False), encoding='utf-8')
            git('add', 'data')
            git('commit', '-qm', 'base')
            sha = git('rev-parse', 'HEAD')
            for kind, name in check.NAMES.items():
                (root / name).write_text(json.dumps(new[kind], ensure_ascii=False), encoding='utf-8')
            old_result, new_result = check.load_files(root, sha)
            self.assertEqual(old_result, baseline)
            self.assertEqual(new_result, new)
            check.validate(old_result, new_result, now=NOW)
            with self.assertRaises(check.ValidationError): check.load_files(root, 'main')
            with self.assertRaises(check.ValidationError): check.load_files(root, 'f' * 40)
            target = root / check.NAMES['warehouse']
            target.unlink()
            target.symlink_to(root / check.NAMES['transport'])
            with self.assertRaises(check.ValidationError): check.load_files(root, sha)

    def test_local_git_reads_do_not_inherit_publication_or_hh_credentials(self):
        sensitive = {'GH_TOKEN': 'a', 'GITHUB_TOKEN': 'b', 'GH_ENTERPRISE_TOKEN': 'c',
                     'HH_APP_ACCESS_TOKEN': 'd'}
        result = type('Result', (), {'stdout': b'ok'})()
        with patch.dict(os.environ, sensitive), patch.object(check.subprocess, 'run', return_value=result) as run:
            self.assertEqual(check.git_read(Path.cwd(), 'rev-parse', 'HEAD'), b'ok')
            self.assertTrue(all(name not in run.call_args.kwargs['env'] for name in sensitive))

    def test_error_output_never_contains_exception_or_file_data(self):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(check, 'load_files', side_effect=RuntimeError('private fixture')), \
             patch.dict(os.environ, {'HH_BASE_SHA': 'a' * 40}), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(check.main(), 1)
        self.assertNotIn('private fixture', out.getvalue() + err.getvalue())
        self.assertIn('invalid_or_unconfirmed', err.getvalue())

    def test_workflow_checks_candidate_before_branch_push_or_app_token(self):
        workflow = (ROOT / '.github/workflows/hh_analytics.yml').read_text(encoding='utf-8')
        job = workflow.split('  collect-data:\n', 1)[1].split('\n  publication-diagnostic:', 1)[0]
        guard = job.index('Reject a main-branch capture-only request')
        checkout = job.index('actions/checkout@')
        collection = job.index('run: python scripts/hh_analytics.py')
        validation = job.index('run: python scripts/validate_hh_publication.py')
        capture = job.index('Save verified capture to the dispatched branch')
        token = job.index('Create scoped publication app token')
        proposal = job.index('scripts/publication_pr.py --kind hh')
        self.assertLess(guard, checkout)
        self.assertLess(checkout, collection)
        self.assertLess(collection, validation)
        self.assertLess(validation, capture)
        self.assertLess(validation, token)
        self.assertLess(token, proposal)
        self.assertIn("github.ref == 'refs/heads/main' && inputs.capture_to_branch == true", job)
        self.assertIn("github.ref == 'refs/heads/main' || (github.event_name == 'workflow_dispatch' && inputs.capture_to_branch == true)", job)
        self.assertIn('HH_BASE_SHA: ${{ github.sha }}', job)
        self.assertNotIn('continue-on-error', job)


class PublisherGuardTests(unittest.TestCase):
    def test_publisher_revalidates_before_rules_or_any_publication(self):
        import publication_pr as publisher
        env = {'GITHUB_REPOSITORY': 'owner/repo', 'GITHUB_SHA': 'a' * 40,
               'GITHUB_RUN_ID': '123', 'GITHUB_RUN_ATTEMPT': '1',
               'GITHUB_REF': 'refs/heads/main', 'GH_TOKEN': 'test-token'}
        baseline, new = fixtures()
        with patch.dict(os.environ, env, clear=True), \
             patch.object(sys, 'argv', ['publication_pr.py', '--kind', 'hh']), \
             patch.object(publisher, 'load_hh_files', return_value=(baseline, new)) as load, \
             patch.object(publisher, 'validate_hh', side_effect=check.ValidationError('invalid')) as validate, \
             patch.object(publisher, 'policy') as policy, patch.object(publisher, 'command') as command, \
             patch.object(publisher, 'report'), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(publisher.main(), 1)
            load.assert_called_once_with(Path.cwd(), 'a' * 40)
            validate.assert_called_once_with(baseline, new)
            policy.assert_not_called()
            command.assert_not_called()

    def test_publisher_checks_rules_only_after_valid_hh_candidate(self):
        import publication_pr as publisher
        env = {'GITHUB_REPOSITORY': 'owner/repo', 'GITHUB_SHA': 'a' * 40,
               'GITHUB_RUN_ID': '123', 'GITHUB_RUN_ATTEMPT': '1',
               'GITHUB_REF': 'refs/heads/main', 'GH_TOKEN': 'test-token'}
        baseline, new = fixtures()
        order = []
        def validation(*args): order.append('validate')
        def policy(*args, **kwargs):
            order.append('policy')
            raise ValueError('fixture denies publication')
        with patch.dict(os.environ, env, clear=True), \
             patch.object(sys, 'argv', ['publication_pr.py', '--kind', 'hh']), \
             patch.object(publisher, 'load_hh_files', return_value=(baseline, new)), \
             patch.object(publisher, 'validate_hh', side_effect=validation), \
             patch.object(publisher, 'policy', side_effect=policy), \
             patch.object(publisher, 'command') as command, patch.object(publisher, 'report'), \
             contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(publisher.main(), 1)
            self.assertEqual(order, ['validate', 'policy'])
            command.assert_not_called()

    def test_valid_hh_candidate_creates_only_mocked_pr_with_deployment_opt_out(self):
        import publication_pr as publisher
        import deployment_notification_policy as deployment
        baseline, new = fixtures()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def git(*args):
                return subprocess.run(['git', *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()
            git('init', '-q')
            git('config', 'user.name', 'Fixture')
            git('config', 'user.email', 'fixture@example.invalid')
            for kind, name in check.NAMES.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(baseline[kind], ensure_ascii=False), encoding='utf-8')
            marker = root / publisher.MARKER
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text('original marker\n', encoding='utf-8')
            git('add', '.')
            git('commit', '-qm', 'base')
            base = git('rev-parse', 'HEAD')
            for kind, name in check.NAMES.items():
                (root / name).write_text(json.dumps(new[kind], ensure_ascii=False), encoding='utf-8')
            env = {'GITHUB_REPOSITORY': 'owner/repo', 'GITHUB_SHA': base, 'GITHUB_RUN_ID': '123',
                   'GITHUB_RUN_ATTEMPT': '2', 'GITHUB_REF': 'refs/heads/main', 'GH_TOKEN': 'fixture'}
            writes = []
            def fake_api(endpoint, *args):
                if endpoint == 'repos/owner/repo/branches/main':
                    return {'commit': {'sha': base}, 'protected': True}
                if '?state=open' in endpoint: return []
                if endpoint == 'repos/owner/repo/pulls':
                    writes.append('fake_pr')
                    return {'number': 7, 'user': {'login': publisher.APP_LOGIN}, 'head': {'sha': git('rev-parse', 'HEAD')},
                            'base': {'ref': 'main'}, 'node_id': 'fixture-node', 'html_url': 'https://example.invalid/pr'}
                if '/check-runs' in endpoint:
                    return {'check_runs': [{'id': 1, 'name': 'validate', 'app': {'id': 15368},
                                            'head_sha': git('rev-parse', 'HEAD'),
                                            'status': 'completed', 'conclusion': 'success'}]}
                if endpoint == 'repos/owner/repo/pulls/7':
                    return {'user': {'login': publisher.APP_LOGIN}, 'head': {'sha': git('rev-parse', 'HEAD')},
                            'base': {'ref': 'main'}, 'state': 'open', 'merged_at': None}
                if endpoint == 'repos/owner/repo/pulls/7/merge':
                    writes.append('fake_merge')
                    return {'merged': True, 'sha': 'f' * 40}
                raise AssertionError(endpoint)
            real_command = publisher.command
            def fake_command(*args, **kwargs):
                if args[:2] == ('git', 'push') or args[:2] == ('gh', 'auth'):
                    writes.append('fake_' + args[0] + '_' + args[1])
                    return ''
                return real_command(*args, **kwargs)
            previous = Path.cwd()
            try:
                os.chdir(root)
                with patch.dict(os.environ, env, clear=True), \
                     patch.object(sys, 'argv', ['publication_pr.py', '--kind', 'hh']), \
                     patch.object(publisher, 'validate_hh', side_effect=lambda old, fresh: check.validate(old, fresh, now=NOW)), \
                     patch.object(publisher, 'policy'), patch.object(publisher, 'api', side_effect=fake_api), \
                     patch.object(publisher, 'command', side_effect=fake_command), patch.object(publisher, 'report'), \
                     contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(publisher.main(), 0)
                self.assertEqual(writes, ['fake_gh_auth', 'fake_git_push', 'fake_pr', 'fake_merge'])
                files = set(git('diff-tree', '--no-commit-id', '--name-only', '-r', 'HEAD').splitlines())
                self.assertEqual(files, set(check.NAMES.values()) | {publisher.MARKER})
                self.assertFalse(deployment.should_notify(git('rev-parse', 'HEAD'), repo=root))
            finally:
                os.chdir(previous)


if __name__ == '__main__':
    unittest.main()
