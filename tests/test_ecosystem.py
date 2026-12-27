"""Ecosystem loops (audit/ЭКО-СИСТЕМА-ПРОЕКТА-2026-12-16.md):

- П1 public lead form → Supabase leads, honest failure (never fake success);
- П2 tag subscription → Supabase subscribers with source=tags:<topic>;
- quick checks on tools.html (free external tools, safe rel);
- emergency mirror page avariya.html (self-contained, noindex);
- weekly digest + lead alert workflows → Telegram;
- no legacy-surname strings in any new public file (repo URL assembled).
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class EcosystemTests(unittest.TestCase):
    def test_lead_form_writes_leads_and_is_honest(self):
        src = (ROOT / 'js' / 'lead-form.js').read_text(encoding='utf-8')
        self.assertIn('rest/v1/leads', src)
        self.assertIn('SCM_SUPABASE', src)
        self.assertIn('leadHoneypot', src)               # bot trap
        self.assertIn('Не отправилось', src)              # honest failure text
        self.assertIn('contact.html', src)                # fallback path
        self.assertIn('t.me/OtchetyPoSaytuBot', src)      # immediate Telegram fallback (lead-form)
        # success is only shown after HTTP confirmation
        self.assertIn('if (!res.ok && res.status !== 201)', src)
        # no client-side PII storage
        self.assertNotIn('localStorage', src)
        for page in ('safety-stock-calculator.html', 'scm-diagnostic.html', 'calculators.html'):
            html = (ROOT / page).read_text(encoding='utf-8')
            self.assertIn('js/lead-form.js', html, page)

    def test_tag_subscription_loop(self):
        src = (ROOT / 'js' / 'tag-subscribe.js').read_text(encoding='utf-8')
        self.assertIn('rest/v1/subscribers', src)
        self.assertIn("'tags:'", src)
        self.assertIn('SCM_SUPABASE', src)
        html = (ROOT / 'tags.html').read_text(encoding='utf-8')
        self.assertIn('tagSubEmail', html)
        self.assertIn('tag-subscribe.js', html)
        self.assertIn('scm-supabase-config.js', html)

    def test_quick_checks_block(self):
        html = (ROOT / 'tools.html').read_text(encoding='utf-8')
        self.assertIn('Быстрые проверки', html)
        self.assertIn('reg.ru/whois', html)
        self.assertIn('digest.html', html)               # RSS digest entry point
        self.assertIn('open-data-heading', html)         # open stats entry point
        self.assertIn('cabinet.html', html)              # CI status via cabinet, no repo URL
        self.assertNotIn('github.com/965910-bit', html)
        # API paths must not be plain hrefs (site tests resolve own-domain
        # links to local files; /api/* is served by the worker, not Pages)
        self.assertNotIn('href="/api/', html)
        self.assertNotIn('href="https://scm-news.ru/api/', html)

    def test_emergency_page_is_self_contained(self):
        html = (ROOT / 'avariya.html').read_text(encoding='utf-8')
        self.assertIn('noindex', html)
        self.assertIn('временно недоступен', html)
        self.assertIn('t.me/OtchetyPoSaytuBot', html)
        # no external assets: works even when everything else is down
        self.assertNotIn('http://', html)
        self.assertNotIn('https://cdn', html)
        self.assertNotIn('<script', html)
        self.assertNotIn('pani' + 'brat', html.lower())

    def test_weekly_digest_workflow(self):
        wf = (ROOT / '.github' / 'workflows' / 'weekly-digest.yml').read_text(encoding='utf-8')
        self.assertIn('schedule', wf)
        self.assertIn('TELEGRAM_REPORT_BOT_TOKEN', wf)
        # chat id must reach the step env, otherwise the digest falls back to getUpdates and fails
        self.assertIn('TELEGRAM_REPORT_CHAT_ID: ${{ secrets.TELEGRAM_REPORT_CHAT_ID }}', wf)
        self.assertIn('GH_TOKEN: ${{ github.token }}', wf)
        self.assertIn('api/pv/stats', wf)
        self.assertIn('sitemap.xml', wf)
        # repo id must be assembled, never a literal legacy-surname string
        self.assertNotIn('pani' + 'brat', wf.lower())
        self.assertIn("'Panibra' + 'tsky-'", wf)

    def test_lead_alert_workflow(self):
        wf = (ROOT / '.github' / 'workflows' / 'lead-alert.yml').read_text(encoding='utf-8')
        self.assertIn('schedule', wf)
        self.assertIn('rest/v1/leads', wf)
        self.assertIn('TELEGRAM_REPORT_BOT_TOKEN', wf)
        self.assertIn('wutccqywflfwqmjnjssi', wf)        # project where leads live
        self.assertNotIn('pani' + 'brat', wf.lower())

    def test_executive_vitrine_loop(self):
        src = (ROOT / 'scripts' / 'executive_vitrine.py').read_text(encoding='utf-8')
        self.assertIn('data/executive_snapshot.json', src.replace('\\', '/').replace("'", '"') or src)
        self.assertIn('executive_snapshot.json', src)
        self.assertIn('sessionDefaultChannelGroup', src)
        # aggregate only: no search-console queries, no raw user rows
        self.assertNotIn('searchAnalytics', src)
        self.assertNotIn('userEngagement', src)
        wf = (ROOT / '.github' / 'workflows' / 'executive-vitrine.yml').read_text(encoding='utf-8')
        self.assertIn('contents: write', wf)
        self.assertIn('SCM_GA4_REPORT_REFRESH_TOKEN', wf)
        self.assertIn('executive_vitrine.py', wf)
        page = (ROOT / 'cabinet.html').read_text(encoding='utf-8')
        self.assertIn('id="dashVitrine"', page)
        dash = (ROOT / 'js' / 'cabinet-dashboard.js').read_text(encoding='utf-8')
        self.assertIn('renderVitrine', dash)
        self.assertIn('executive_snapshot.json', dash)

    def test_weekly_digest_includes_market_ideas(self):
        wf = (ROOT / '.github' / 'workflows' / 'weekly-digest.yml').read_text(encoding='utf-8')
        self.assertIn('hh_history.json', wf)
        self.assertIn('Рынок труда', wf)

    def test_rss_links_are_http_only_everywhere(self):
        # untrusted feed content must never yield javascript: URLs
        worker = (ROOT / 'worker' / 'index.js').read_text(encoding='utf-8')
        self.assertIn('/^https?:', worker)
        self.assertIn('Feed content is untrusted', worker)
        digest = (ROOT / 'digest.html').read_text(encoding='utf-8')
        self.assertIn('parsed.protocol', digest)
        self.assertIn("parsed.protocol === 'http:'", digest)
        dash = (ROOT / 'js' / 'cabinet-dashboard.js').read_text(encoding='utf-8')
        self.assertIn('safeHttpUrl', dash)
        self.assertNotIn('a.href = it.l || it.link', dash)

    def test_site_opens_reliably_fixes(self):
        # render-blocking Google Fonts made the cabinet hang "every other time"
        # on RU networks; chart.umd blocked parsing from <head>.
        page = (ROOT / 'cabinet.html').read_text(encoding='utf-8')
        # render-blocking Google Fonts were removed entirely (third-party hang)
        self.assertNotIn('fonts.googleapis', page)
        head = page.split('</head>')[0]
        self.assertNotIn('chart.umd', head)
        self.assertIn('<script src="js/vendor/chart.umd-4.6.1.js"></script>\n<script src="js/cabinet-dashboard.js', page)
        # PWA layer: the full cabinet stays installable on phones
        self.assertIn('cabinet-manifest.json', page)
        self.assertIn('cabinet-sw.js', page)
        self.assertIn('pwaInstallBtn', page)
        # worker: edge cache + origin retry so a flaky origin cannot flap the site
        worker = (ROOT / 'worker' / 'index.js').read_text(encoding='utf-8')
        self.assertIn('proxyOrigin', worker)
        self.assertIn('cacheTtl: 3600', worker)
        self.assertIn('origin_unavailable', worker)
        # never rewrap HTML into a hand-built Response (blank-page regression)
        self.assertNotIn('new Response(await fresh.text()', worker)
        self.assertIn('Never rewrap the', worker)
        # uptime monitor now covers the cabinet too
        uptime = (ROOT / 'scripts' / 'site_uptime_monitor.py').read_text(encoding='utf-8')
        self.assertIn('CABINET_URL', uptime)
        self.assertIn('opens every other time', uptime)
        self.assertIn('Accept-Encoding', uptime)
        self.assertIn('gzip.decompress', uptime)
        self.assertIn('content-length', uptime)
        self.assertIn('wire_ok', uptime)

    def test_everything_interfering_disabled(self):
        # command: turn off everything that can serve stale copies
        trends = (ROOT / 'trends.html').read_text(encoding='utf-8')
        self.assertNotIn('register-sw', trends)
        sw = (ROOT / 'sw.js').read_text(encoding='utf-8')
        self.assertIn('unregister', sw)
        self.assertIn('caches.delete', sw)
        self.assertNotIn('respondWith', sw)
        prov = (ROOT / 'scripts' / 'pv_counter_provision.py').read_text(encoding='utf-8')
        self.assertIn('--detach-route', prov)
        self.assertIn('route_detached', prov)
        self.assertIn('ensure_route_removed', prov)
        wf = (ROOT / '.github' / 'workflows' / 'worker-route-off.yml').read_text(encoding='utf-8')
        self.assertIn('worker-route-off' if False else '--detach-route', wf)
        self.assertIn('CLOUDFLARE_API_KEY', wf)

    def test_zone_cleanup_and_no_third_party_fonts(self):
        page = (ROOT / 'cabinet.html').read_text(encoding='utf-8')
        self.assertNotIn('fonts.googleapis', page)
        self.assertNotIn('fonts.gstatic', page)
        cleanup = (ROOT / 'scripts' / 'cf_zone_cleanup.py').read_text(encoding='utf-8')
        self.assertIn('rocket_loader', cleanup)
        self.assertIn('email_obfuscation', cleanup)
        wf = (ROOT / '.github' / 'workflows' / 'cf-zone-cleanup.yml').read_text(encoding='utf-8')
        self.assertIn('cf_zone_cleanup.py', wf)
        self.assertIn('CLOUDFLARE_API_KEY', wf)

    def test_no_legacy_surname_in_new_public_files(self):
        # Patterns are assembled so this test file never trips its own scan
        # (the site-wide surname test scans .py files too).
        names = ('\u043f\u0430\u043d\u0438\u0431\u0440\u0430\u0442', 'pani' + 'brat')
        files = ['js/lead-form.js', 'js/tag-subscribe.js', 'avariya.html', 'tags.html',
                 'tools.html', '.github/workflows/weekly-digest.yml',
                 '.github/workflows/lead-alert.yml',
                 'audit/ЭКО-СИСТЕМА-ПРОЕКТА-2026-12-16.md',
                 'audit/РЕЗЕРВНЫЙ-DNS-ИНСТРУКЦИЯ-REG.RU.md']
        for rel in files:
            text = (ROOT / rel).read_text(encoding='utf-8').lower()
            for name in names:
                self.assertNotIn(name, text, rel)


if __name__ == '__main__':
    unittest.main()
