"""Offline smoke of actual locked news parsers, without external sources or mail."""
from datetime import datetime
from email.header import Header
from email.message import EmailMessage
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT))
try:
    import bs4  # noqa: F401
    import requests  # noqa: F401
except ImportError:
    bs4 = None


@unittest.skipIf(bs4 is None, 'install requirements/news.lock for real parser smoke')
class RealNewsParserTests(unittest.TestCase):
    def test_paused_sitemap_parser_extracts_fixture_without_network(self):
        import fetch_news
        now = datetime.now()
        ns = 'http://www.sitemaps.org/schemas/sitemap/0.9'
        sitemap = f'https://example.com/sitemap-{now.month:02d}-{now.year}.xml'
        index = f'<sitemapindex xmlns="{ns}"><sitemap><loc>{sitemap}</loc></sitemap></sitemapindex>'
        entries = f'<urlset xmlns="{ns}"><url><loc>https://example.com/news/1</loc></url></urlset>'
        page = '<html><head><meta name="description" content="Обзор поставок"></head><body><h1>Склад &amp; транспорт</h1><time datetime="2026-01-02">Дата</time></body></html>'
        class Response:
            def __init__(self, content): self.content, self.text = content.encode(), content
            def raise_for_status(self): pass
        def get(url, **kwargs):
            return Response(index if url.endswith('/sitemap.xml') else entries if url == sitemap else page)
        source = {'name': 'Fixture', 'url': 'https://example.com/sitemap.xml', 'lang': 'ru', 'cat': 'test'}
        with patch.object(fetch_news.requests, 'get', side_effect=get):
            result = fetch_news.fetch_from_sitemap(source)
        self.assertEqual(result[0]['title'], 'Склад & транспорт')
        self.assertEqual(result[0]['pubDate'], '2026-01-02')
        self.assertEqual(result[0]['description'], 'Обзор поставок')
        self.assertEqual([s['name'] for s in fetch_news.SOURCES],
                         ['Логистика 360', 'АТИ (новости)'])

    def test_google_alert_html_fixture_uses_real_parser_without_mail(self):
        from collectors.google_alerts import GoogleAlertsCollector
        collector = GoogleAlertsCollector('unused', 'unused')
        body = '<a href="https://example.org/news/item?x=1&amp;y=2">Новость</a>'
        self.assertEqual(collector._extract_links(body), ['https://example.org/news/item?x=1&y=2'])
        # Do not rewrite an ambiguous literal text URL when there is no parsed
        # anchor with the decoded spelling to establish the duplicate.
        literal = 'https://example.org/news/item?x=1&amp;y=2'
        self.assertEqual(collector._extract_links('Plain text: ' + literal), [literal])
        decoded = 'https://example.org/news/item?x=1&y=2'
        self.assertEqual(collector._extract_links('Plain text: ' + decoded + ' ' + literal), [decoded, literal])

    def test_google_alert_wrapped_and_direct_urls_are_deduplicated_after_unwrap(self):
        from collectors.google_alerts import GoogleAlertsCollector
        collector = GoogleAlertsCollector('unused', 'unused')
        body = ('<a href="https://www.google.com/url?q=https%3A%2F%2Fexample.org%2Fitem%3Fx%3D1%26y%3D2&amp;source=alert">Один</a>'
                '<a href="https://example.org/item?x=1&amp;y=2">Два</a>')
        self.assertEqual(collector._extract_links(body), ['https://example.org/item?x=1&y=2'])

    def test_google_alert_fetch_with_real_html_parser_and_synthetic_imap(self):
        from collectors import google_alerts
        subject = 'Оповещение Google – Склад'
        message = EmailMessage()
        message['Subject'] = subject
        message.set_content('Альтернативный текст без ссылки')
        message.add_alternative(
            '<a href="https://example.invalid/news/item?x=1&amp;y=2">Новость</a>', subtype='html'
        )
        header = b'Subject: ' + Header(subject, 'utf-8').encode().encode('ascii') + b'\r\n\r\n'

        class Mail:
            def __init__(self): self.calls = []; self.closed = False
            def login(self, *_): return 'OK', []
            def select(self, _folder, readonly=False):
                if not readonly: raise AssertionError('mailbox must be read-only')
                return 'OK', []
            def uid(self, command, *args):
                self.calls.append((command, *args))
                if command == 'SEARCH': return 'OK', [b'111 222']
                uid, mode = args
                if mode == '(BODY.PEEK[HEADER.FIELDS (SUBJECT)])':
                    literal = b'Subject: private fixture\r\n\r\n' if uid == b'111' else header
                elif mode == '(BODY.PEEK[])' and uid == b'222':
                    literal = message.as_bytes()
                else:
                    raise AssertionError('Unexpected full-message request')
                section = b'HEADER.FIELDS (SUBJECT)' if mode != '(BODY.PEEK[])' else b''
                metadata = b'1 (UID ' + uid + b' BODY[' + section + b'] {' + str(len(literal)).encode() + b'}'
                return 'OK', [(metadata, literal), b')']
            def logout(self): self.closed = True; return 'BYE', []

        mail = Mail()
        with patch.object(google_alerts.imaplib, 'IMAP4_SSL', return_value=mail):
            result = google_alerts.GoogleAlertsCollector('unused', 'unused').fetch()
        self.assertEqual([item['link'] for item in result['alerts']], ['https://example.invalid/news/item?x=1&y=2'])
        self.assertEqual(result['alerts'][0]['keyword'], 'Склад')
        self.assertEqual([call[1] for call in mail.calls if call[0] == 'FETCH' and call[2] == '(BODY.PEEK[])'], [b'222'])
        self.assertTrue(mail.closed)


if __name__ == '__main__':
    unittest.main()
