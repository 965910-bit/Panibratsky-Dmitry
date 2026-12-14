import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/check_publication_candidate.py'


class PublicationCandidateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.write('data/news.json', 'old')
        self.write('data/open-logistics.json', 'old')
        for name in ('hh_warehouse.json', 'hh_transport.json', 'hh_history.json'):
            self.write('data/' + name, 'old')
        self.write('trends.html', 'old')
        self.write('.github/skip-indexing-for-this-deployment', 'original marker\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        self.base = self.git('rev-parse', 'HEAD')

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, path, data):
        file = self.repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(data)

    def commit(self):
        self.git('add', '-A')
        self.git('commit', '-qm', 'candidate')
        return self.git('rev-parse', 'HEAD')

    def check(self, candidate, kind='news', base=None, run_id=None, attempt=None):
        args = [sys.executable, str(SCRIPT), '--repo', str(self.repo),
                '--base', base or self.base, '--candidate', candidate, '--kind', kind]
        if run_id is not None: args += ['--run-id', run_id]
        if attempt is not None: args += ['--attempt', attempt]
        return subprocess.run(args, capture_output=True, text=True)

    def append_marker(self, kind='news', run_id='123', attempt='2'):
        marker = self.repo / '.github/skip-indexing-for-this-deployment'
        with marker.open('a') as handle:
            handle.write(f'\nAutomated data-only deployment {kind} {run_id}-{attempt}: '
                         'skip automatic indexing notifications.\n')

    def test_data_only_candidate_passes(self):
        self.write('data/news.json', 'new')
        self.assertEqual(0, self.check(self.commit()).returncode)

    def test_news_topic_history_is_an_allowed_news_output(self):
        self.write('data/news-topic-history.json', '{}')
        self.git('add', '.')
        self.git('commit', '-qm', 'history base')
        history_base = self.git('rev-parse', 'HEAD')
        self.write('data/news-topic-history.json', '{"2026-12-14": {"new": 1}}')
        self.assertEqual(0, self.check(self.commit(), base=history_base).returncode)

    def test_code_and_deletions_are_rejected(self):
        self.write('data/news.json', 'new')
        self.write('scripts/unexpected.py', 'code')
        self.assertNotEqual(0, self.check(self.commit()).returncode)
        self.git('reset', '--hard', self.base)
        (self.repo / 'trends.html').unlink()
        self.assertNotEqual(0, self.check(self.commit()).returncode)

    def test_wrong_base_and_multiple_commits_rejected(self):
        self.write('data/news.json', 'first')
        first = self.commit()
        self.write('data/news.json', 'second')
        second = self.commit()
        self.assertNotEqual(0, self.check(second).returncode)
        self.assertEqual(0, self.check(second, base=first).returncode)
        self.assertNotEqual(0, self.check(second, base='main').returncode)

    def test_symlink_and_executable_rejected(self):
        news = self.repo / 'data/news.json'
        news.unlink()
        news.symlink_to('../trends.html')
        self.assertNotEqual(0, self.check(self.commit()).returncode)
        self.git('reset', '--hard', self.base)
        news.write_text('new')
        news.chmod(0o755)
        self.assertNotEqual(0, self.check(self.commit()).returncode)

    def test_hh_candidate_is_scoped_to_three_existing_snapshots(self):
        self.write('data/hh_warehouse.json', 'new')
        self.write('data/hh_transport.json', 'new')
        self.write('data/hh_history.json', 'new')
        first = self.commit()
        self.assertEqual(0, self.check(first, 'hh').returncode)
        self.write('data/unexpected.json', 'new')
        second = self.commit()
        self.assertNotEqual(0, self.check(second, 'hh', base=first).returncode)

    def test_open_data_only_allows_new_archive_files(self):
        prefix = 'data/open-logistics-archives/' + 'a' * 64
        self.write(prefix + '/manifest.json', '{}')
        self.write('data/open-logistics.json', 'new')
        first = self.commit()
        self.assertEqual(0, self.check(first, 'open-data').returncode)
        self.write(prefix + '/manifest.json', '{"altered": true}')
        second = self.commit()
        self.assertNotEqual(0, self.check(second, 'open-data', base=first).returncode)

    def test_automatic_candidate_requires_exact_opt_out_and_real_data(self):
        for kind, filename in (('news', 'data/news.json'), ('hh', 'data/hh_warehouse.json'),
                               ('open-data', 'data/open-logistics.json')):
            with self.subTest(kind=kind):
                self.git('reset', '--hard', self.base)
                self.write(filename, 'new')
                self.append_marker(kind)
                candidate = self.commit()
                self.assertEqual(0, self.check(candidate, kind, run_id='123', attempt='2').returncode)
                self.assertNotEqual(0, self.check(candidate, kind).returncode)
                self.assertNotEqual(0, self.check(candidate, kind, run_id='123', attempt='3').returncode)
                sys.path.insert(0, str(SCRIPT.parent))
                import deployment_notification_policy as policy
                self.assertFalse(policy.should_notify(candidate, repo=self.repo))
                tree = self.git('rev-parse', candidate + '^{tree}')
                merge = self.git('commit-tree', tree, '-p', self.base, '-p', candidate, '-m', 'fixture merge')
                self.git('update-ref', 'HEAD', merge)
                self.assertFalse(policy.should_notify(merge, repo=self.repo))

    def test_marker_missing_alone_or_tampered_is_rejected(self):
        for variant in ('missing', 'marker_only', 'old_modified', 'wrong_kind', 'extra_text', 'too_large'):
            with self.subTest(variant=variant):
                self.git('reset', '--hard', self.base)
                if variant != 'marker_only': self.write('data/news.json', 'new')
                if variant != 'missing': self.append_marker('hh' if variant == 'wrong_kind' else 'news')
                marker = self.repo / '.github/skip-indexing-for-this-deployment'
                if variant == 'old_modified': marker.write_text('altered previous content\n' + marker.read_text())
                if variant == 'extra_text': marker.write_text(marker.read_text() + 'extra\n')
                if variant == 'too_large': marker.write_text('x' * 1_000_001)
                candidate = self.commit()
                self.assertNotEqual(0, self.check(candidate, run_id='123', attempt='2').returncode)

    def test_marker_must_be_regular_and_identity_must_be_ascii_bounded(self):
        self.write('data/news.json', 'new')
        self.append_marker()
        marker = self.repo / '.github/skip-indexing-for-this-deployment'
        marker.chmod(0o755)
        candidate = self.commit()
        self.assertNotEqual(0, self.check(candidate, run_id='123', attempt='2').returncode)
        self.git('reset', '--hard', self.base)
        self.write('data/news.json', 'new')
        marker.unlink()
        marker.symlink_to('../trends.html')
        candidate = self.commit()
        self.assertNotEqual(0, self.check(candidate, run_id='123', attempt='2').returncode)
        self.git('reset', '--hard', self.base)
        self.write('data/news.json', 'new')
        self.append_marker()
        candidate = self.commit()
        for run_id, attempt in (('١٢٣', '2'), ('1' * 21, '2'), ('123', '9' * 5),
                                ('123', ''), ('0', '1'), ('123', '0'), ('0123', '1')):
            with self.subTest(run_id=run_id, attempt=attempt):
                self.assertNotEqual(0, self.check(candidate, run_id=run_id, attempt=attempt).returncode)
        self.assertNotEqual(0, self.check(candidate, run_id='123').returncode)


if __name__ == '__main__':
    unittest.main()
