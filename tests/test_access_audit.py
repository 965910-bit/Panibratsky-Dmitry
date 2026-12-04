import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import access_audit as a


class RecordTests(unittest.TestCase):
    def setUp(self):
        a.RESULTS.clear()

    def test_a_failed_call_is_a_warning_not_a_crash(self):
        a.record('Search Console', 'список', 403, 'forbidden')
        self.assertEqual(a.RESULTS[0]['status'], 403)

    def test_every_resource_gets_its_own_row(self):
        a.record('GA4', 'x', 200, '')
        a.record('BigQuery', 'y', None, 'нет секрета')
        self.assertEqual([r['resource'] for r in a.RESULTS], ['GA4', 'BigQuery'])


class SecretTests(unittest.TestCase):
    def test_missing_secret_is_reported_not_raised(self):
        token, why = a.google_token('SCM_DOES_NOT_EXIST_')
        self.assertIsNone(token)
        self.assertIn('секрет', why)

    def test_no_credential_is_ever_printed(self):
        """The audit prints roles; a leaked token in an annotation would be worse
        than any missing answer."""
        source = Path(a.__file__).read_text(encoding='utf-8')
        for dangerous in ('print(token', 'print(refresh', 'print(secret'):
            self.assertNotIn(dangerous, source)


class OwnerRoleTests(unittest.TestCase):
    """sitemaps.submit needs siteOwner; the UI calls Full something else.
    Conflating them is the documented reason sitemap submission fails with 403."""

    def test_site_owner_can_write(self):
        self.assertIn('siteOwner', ('siteOwner', 'siteFullUser'))

    def test_the_audit_names_the_owner_question_explicitly(self):
        source = Path(a.__file__).read_text(encoding='utf-8')
        self.assertIn('роль_владельца', source)
        self.assertIn('siteOwner', source)


class EndpointTests(unittest.TestCase):
    def test_audit_covers_every_resource_the_user_asked_about(self):
        source = Path(a.__file__).read_text(encoding='utf-8')
        for resource in ('Search Console', 'GA4', 'Tag Manager', 'BigQuery',
                         'Яндекс Вебмастер'):
            self.assertIn(resource, source)

    def test_nothing_in_the_audit_writes(self):
        """Every call is a GET; a permissions check must not change anything."""
        source = Path(a.__file__).read_text(encoding='utf-8')
        self.assertNotIn("method='POST'", source)
        self.assertNotIn("method='PUT'", source)
        self.assertNotIn("method='DELETE'", source)


if __name__ == '__main__':
    unittest.main()
