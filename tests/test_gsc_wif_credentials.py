"""Search Console readers use the WIF read-only token when the workflow supplies one."""
import os
import unittest
from unittest import mock

import webmaster_after_deploy as w


class GoogleCredentialsTests(unittest.TestCase):
    def test_wif_token_replaces_oauth_and_is_consumed(self):
        env = {'SCM_GSC_WIF_ACCESS_TOKEN': 'ya29.' + 'a' * 40,
               'SCM_WM_GOOGLE_REFRESH_TOKEN': 'legacy'}
        with mock.patch.dict(os.environ, env, clear=True):
            creds, refresh = w.google_credentials()
            self.assertEqual(refresh('x', 'y', 'z'), env['SCM_GSC_WIF_ACCESS_TOKEN'])
            self.assertTrue(all(creds))
            self.assertNotIn('SCM_GSC_WIF_ACCESS_TOKEN', os.environ)
            self.assertNotIn('SCM_WM_GOOGLE_REFRESH_TOKEN', os.environ)

    def test_without_wif_token_the_oauth_path_is_unchanged(self):
        env = {'SCM_WM_GOOGLE_CLIENT_ID': 'cid', 'SCM_WM_GOOGLE_CLIENT_SECRET': 'sec',
               'SCM_WM_GOOGLE_REFRESH_TOKEN': 'ref'}
        with mock.patch.dict(os.environ, env, clear=True):
            creds, refresh = w.google_credentials()
            self.assertEqual(creds, ['cid', 'sec', 'ref'])
            self.assertIs(refresh, w.refresh_google)

    def test_malformed_wif_token_is_rejected(self):
        with mock.patch.dict(os.environ, {'SCM_GSC_WIF_ACCESS_TOKEN': 'bad token\nwith newline'}, clear=True):
            with self.assertRaises(w.ActionError):
                w.google_credentials()


if __name__ == '__main__':
    unittest.main()
