import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import webmaster_yandex_code_connect as c

SOURCE = Path(c.__file__).read_text(encoding='utf-8')
CONNECT = Path(c.__file__).with_name('webmaster_yandex_connect.py').read_text(encoding='utf-8')


class FormShapeTests(unittest.TestCase):
    """The real Yandex form locks Redirect URI to verification_code and has no
    client secret. This connector matches that form; the device-flow one does not."""

    def test_redirect_is_the_locked_value(self):
        self.assertEqual(c.REDIRECT, 'https://oauth.yandex.ru/verification_code')

    def test_no_client_secret_is_asked_for(self):
        self.assertNotIn('getpass.getpass', SOURCE.split('Код подтверждения')[0]
                         .replace("code=getpass.getpass", ''))
        self.assertNotIn('client_secret', SOURCE)

    def test_pkce_is_used(self):
        self.assertIn('code_challenge_method', SOURCE)
        self.assertIn('code_verifier', SOURCE)

    def test_both_scopes_are_requested(self):
        self.assertEqual(set(c.SCOPES.split()),
                         {'webmaster:hostinfo', 'webmaster:verify'})


class BuildUrlTests(unittest.TestCase):
    def test_bad_client_id_is_refused_before_any_network_call(self):
        with self.assertRaises(c.SetupError):
            c.build_auth_url('short', 'a' * 43)

    def test_url_carries_both_scopes(self):
        url = c.build_auth_url('a' * 32, 'b' * 43)
        self.assertIn('webmaster%3Ahostinfo', url)
        self.assertIn('webmaster%3Averify', url)
        self.assertIn('code_challenge_method=S256', url)


class PartialGrantTests(unittest.TestCase):
    """Ticking one scope is the easy mistake: hostinfo alone still lists sites,
    so a partial grant looks like success until the first real request."""

    def test_message_says_both_scopes_are_needed(self):
        try:
            c.exchange('a'*32, 'code1234', 'v'*43,
                       request=lambda *a: {'access_token':'t','scope':'webmaster:hostinfo'})
        except c.SetupError as exc:
            text=str(exc)
            self.assertIn('webmaster:hostinfo', text)
            self.assertIn('webmaster:verify', text)
            self.assertIn('не расширяются', text)
        else:
            self.fail('частичное право принято')

    def test_full_grant_passes(self):
        token=c.exchange('a'*32,'code1234','v'*43,
            request=lambda *a:{'access_token':'GOOD','scope':'webmaster:hostinfo webmaster:verify'})
        self.assertEqual(token,'GOOD')


class ReplaceTests(unittest.TestCase):
    def test_secret_can_be_replaced_after_explicit_word(self):
        self.assertIn('ЗАМЕНИТЬ', SOURCE)

    def test_cancel_leaves_the_secret_alone(self):
        self.assertIn('Секрет не изменён', SOURCE)

    def test_gh_check_returns_one_value_again(self):
        """Adding the replace path broke this once: gh_check started returning a
        tuple while code_connect still unpacked one value. Checked by calling it."""
        from unittest import mock
        import webmaster_yandex_connect as w
        one = mock.Mock(stdout='owner/repo\n')
        with mock.patch.object(w.subprocess, 'run', return_value=one):
            self.assertEqual(w.gh_check(), 'owner/repo')
        self.assertIn('def secret_exists', CONNECT)

    def test_secret_exists_is_a_separate_question(self):
        from unittest import mock
        import webmaster_yandex_connect as w
        listing = mock.Mock(stdout=w.SECRET_NAME + '\t2026-12-03\n')
        with mock.patch.object(w.subprocess, 'run', return_value=listing):
            self.assertTrue(w.secret_exists('owner/repo'))
        empty = mock.Mock(stdout='OTHER\t2026-12-03\n')
        with mock.patch.object(w.subprocess, 'run', return_value=empty):
            self.assertFalse(w.secret_exists('owner/repo'))

    def test_code_connect_does_not_unpack_a_tuple(self):
        self.assertNotIn('repo, already = gh_check()', SOURCE)


if __name__ == '__main__':
    unittest.main()
