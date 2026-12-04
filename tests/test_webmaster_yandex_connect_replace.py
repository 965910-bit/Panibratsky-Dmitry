import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import webmaster_yandex_connect as c

SOURCE = Path(c.__file__).read_text(encoding='utf-8')


class ExistingSecretTests(unittest.TestCase):
    """A Yandex refresh token dies with its access token, so replacing the
    secret is the normal path. Refusing outright blocked re-issue entirely."""

    def test_existing_secret_is_reported_not_fatal(self):
        # The question moved to its own function so gh_check keeps returning
        # one value; both connectors need the answer.
        self.assertIn('def secret_exists', SOURCE)
        self.assertIn('if secret_exists(repo):', SOURCE)

    def test_replacement_needs_an_explicit_word(self):
        self.assertIn("Введите ЗАМЕНИТЬ", SOURCE)

    def test_cancelling_says_nothing_changed(self):
        self.assertIn('Секрет не изменён', SOURCE)


class GuidanceTests(unittest.TestCase):
    """Both scopes are requested by the script, but they must be enabled on the
    application page; nobody told the user that before."""

    def test_guide_names_both_scopes(self):
        self.assertIn('webmaster:hostinfo', SOURCE)
        self.assertIn('webmaster:verify', SOURCE)

    def test_guide_says_where_the_scopes_live(self):
        self.assertIn('Доступ к API', SOURCE)


class ScopeTests(unittest.TestCase):
    def test_both_scopes_are_requested(self):
        self.assertEqual(set(c.SCOPES.split()),
                         {'webmaster:hostinfo', 'webmaster:verify'})

    def test_incomplete_grant_is_refused(self):
        """If Yandex returns only one scope, storing it would look successful
        and fail later on the first write."""
        source = SOURCE
        self.assertIn('set(SCOPES.split()).issubset', source)


if __name__ == '__main__':
    unittest.main()
