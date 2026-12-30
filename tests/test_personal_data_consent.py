"""Consent gate for public forms that store personal data (152-FZ, audit block 7).

Every public form that writes personal data must have an unchecked consent
checkbox and a client-side check that blocks sending without it. The draft
privacy policy stays out of search and the sitemap until the owner approves it.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read(rel):
    return (ROOT / rel).read_text(encoding='utf-8')


class ConsentGateTests(unittest.TestCase):
    def test_lead_form_requires_consent(self):
        js = read('js/lead-form.js')
        self.assertIn("consent.id = 'leadConsent'", js)
        self.assertIn("getElementById('leadConsent')", js)
        self.assertIn('!consentEl.checked', js)

    def test_comments_form_requires_consent(self):
        js = read('js/comments.js')
        self.assertIn("'scmCommentConsent'", js)
        self.assertIn('!consent.checked', js)

    def test_tag_subscription_requires_consent(self):
        html = read('tags.html')
        self.assertRegex(html, r'<input id="tagSubConsent" type="checkbox"')
        self.assertIn("getElementById('tagSubConsent')", html)
        self.assertIn('!consentEl.checked', html)

    def test_consent_checkboxes_are_unchecked_by_default(self):
        for rel, pattern in [
            ('tags.html', r'id="tagSubConsent" type="checkbox"'),
            ('js/comments.js', r"'scmCommentConsent', type|type: 'checkbox', id: 'scmCommentConsent'"),
            ('js/lead-form.js', r"consent\.type = 'checkbox'"),
        ]:
            text = read(rel)
            self.assertRegex(text, pattern, rel)
            self.assertIsNone(re.search(r'checked\s*=\s*true|\bchecked\b\s*:\s*true|\.checked\s*=\s*true', text), rel)

    def test_privacy_draft_is_hidden_from_search_and_sitemap(self):
        html = read('privacy.html')
        self.assertIn('noindex', html)
        self.assertNotIn('черновик', html.lower())
        self.assertNotIn('ФИО оператора', html)
        sitemap_pages = read('scripts/generate_sitemap.py')
        self.assertNotRegex(sitemap_pages, r"'privacy\.html'")

    def test_forms_link_to_privacy_policy(self):
        self.assertIn('privacy.html', read('tags.html'))
        self.assertIn('privacy.html', read('js/comments.js'))
        self.assertIn('privacy.html', read('js/lead-form.js'))


if __name__ == '__main__':
    unittest.main()
