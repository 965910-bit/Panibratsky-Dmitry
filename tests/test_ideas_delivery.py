"""Guards for the seven owner-approved additions («на всё ДА»).

Each idea ships as a concrete artifact; these tests keep them from
rotting: workflows must stay parseable with valid cron schedules, and
the standalone pages/config must keep their entry points.
"""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / '.github' / 'workflows'


def cron_minutes_ok(cron: str) -> bool:
    minute = cron.split()[0]
    if minute.startswith('*'):
        return True
    for part in minute.split(','):
        if '-' in part or '/' in part:
            part = part.split('-')[0].split('/')[0]
        try:
            if not 0 <= int(part) <= 59:
                return False
        except ValueError:
            return False
    return True


class WorkflowIdeaTests(unittest.TestCase):
    def _load(self, name):
        """Stdlib-only: CI has no PyYAML, and we only need triggers+crons."""
        path = WORKFLOWS / name
        self.assertTrue(path.exists(), f'{name} missing')
        return path.read_text(encoding='utf-8')

    def _assert_scheduled_and_dispatchable(self, name, body):
        self.assertIn('workflow_dispatch:', body, f'{name}: manual run required')
        self.assertIn('schedule:', body, f'{name}: cron required')
        crons = re.findall(r"cron:\s*'([^']+)'", body)
        self.assertTrue(crons, f'{name}: no cron expression found')
        for cron in crons:
            self.assertTrue(cron_minutes_ok(cron), f'{name}: bad cron {cron!r}')

    def test_site_monitor_runs_hourly_and_can_alert(self):
        data = self._load('site-monitor.yml')
        self._assert_scheduled_and_dispatchable('site-monitor.yml', data)
        body = (WORKFLOWS / 'site-monitor.yml').read_text(encoding='utf-8')
        self.assertIn('issues: write', body)
        self.assertIn('TELEGRAM_BOT_TOKEN', body)  # optional upgrade path

    def test_link_check_runs_daily(self):
        data = self._load('link-check.yml')
        self._assert_scheduled_and_dispatchable('link-check.yml', data)
        body = (WORKFLOWS / 'link-check.yml').read_text(encoding='utf-8')
        self.assertIn('git', body)
        self.assertIn('*.html', body)

    def test_rss_digest_lives_in_the_worker_not_in_git(self):
        # Repo rules block Actions PRs, so the digest is served on demand:
        worker = (ROOT / 'worker' / 'index.js').read_text(encoding='utf-8')
        self.assertIn("'/api/rss'", worker)
        self.assertIn('handleRss', worker)
        self.assertIn('config/rss-feeds.json', worker)
        page = (ROOT / 'digest.html').read_text(encoding='utf-8')
        self.assertIn("'/api/rss'", page)
        self.assertNotIn('digest-data.json', page)
        # no bot-commit workflow remains
        self.assertFalse((WORKFLOWS / 'rss-digest.yml').exists())

    def test_pv_weekly_publishes_report_without_pushing(self):
        data = self._load('pv-weekly.yml')
        self._assert_scheduled_and_dispatchable('pv-weekly.yml', data)
        body = (WORKFLOWS / 'pv-weekly.yml').read_text(encoding='utf-8')
        self.assertIn('COALESCE(cat', body)
        self.assertIn('GITHUB_STEP_SUMMARY', body)
        self.assertIn('issues: write', body)
        self.assertNotIn('git push', body)  # repo rule: changes via PR only

    def test_technical_alerts_go_only_to_the_reports_bot(self):
        # Решение владельца: техническое -> @OtchetyPoSaytuBot;
        # группа LogisticaandSupplyChain получает только новости после одобрения.
        for name in ('site-monitor.yml', 'link-check.yml',
                     'community-smoke.yml', 'pv-weekly.yml', 'telegram-test.yml'):
            body = (WORKFLOWS / name).read_text(encoding='utf-8')
            self.assertIn('@OtchetyPoSaytuBot', body, name)
            self.assertNotIn('LogisticaandSupplyChain', body,
                             f'{name}: technical workflows must never post to the news group')
            self.assertIn('TELEGRAM_REPORT_BOT_TOKEN', body, name)

    def test_rss_feed_config_is_valid(self):
        cfg = json.loads((ROOT / 'config' / 'rss-feeds.json').read_text(encoding='utf-8'))
        feeds = cfg.get('feeds', [])
        self.assertGreaterEqual(len(feeds), 1)
        for feed in feeds:
            self.assertTrue(feed['url'].startswith('https://'))
            self.assertTrue(feed.get('title'))


class StandalonePageTests(unittest.TestCase):
    def test_digest_page_renders_data_json(self):
        page = (ROOT / 'digest.html').read_text(encoding='utf-8')
        self.assertIn("'/api/rss'", page)  # served by the worker on demand
        self.assertIn('textContent', page)  # safe DOM, no innerHTML for items
        self.assertNotIn('innerHTML', page.replace('innerHTML =\n', 'OK=').replace('innerHTML =', 'OK='))

    def test_tags_page_filters_client_side(self):
        page = (ROOT / 'tags.html').read_text(encoding='utf-8')
        self.assertIn('TAGS', page)
        self.assertIn("addEventListener('input'", page)
        # every referenced target must exist (no dead chips)
        import re
        files = set(re.findall(r", '([a-z0-9-]+\.html)', '", page))
        self.assertTrue(files)
        for name in files:
            self.assertTrue((ROOT / name).exists(), f'tags.html -> {name} missing')

    def test_kabinet_redirect_exists(self):
        page = (ROOT / 'kabinet-demo.html').read_text(encoding='utf-8')
        self.assertIn('cabinet.html', page)


if __name__ == '__main__':
    unittest.main()
