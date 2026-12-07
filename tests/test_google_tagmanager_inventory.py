"""Synthetic GTM tests: no credentials, provider data, or network access."""
import contextlib
import io
import json
import sys
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import google_tagmanager_inventory as probe

TOKEN = 'synthetic-token-never-log'


class Response:
    def __init__(self, body):
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()
    def __enter__(self):
        return self
    def __exit__(self, *_args):
        pass
    def read(self, _limit):
        return self.body


def call(opener):
    return probe.inventory(['id', 'secret', 'refresh'], refresh=lambda *_args: TOKEN, opener=opener)


class GTMTests(unittest.TestCase):
    def test_not_configured(self):
        self.assertEqual(probe.inventory(['', '', '']), ('not_configured', None))

    def test_only_required_fields_are_requested_and_only_counts_returned(self):
        calls = []
        def opener(req, timeout):
            calls.append((req, timeout))
            if urllib.parse.urlsplit(req.full_url).path.endswith('/accounts'):
                return Response({'account': [{'path': 'accounts/123'}]})
            return Response({'container': [{'publicId': probe.TARGET, 'tagIds': [probe.TARGET]}]})
        status, counts = call(opener)
        self.assertEqual(status, 'ok')
        self.assertEqual(counts, {'accounts': 1, 'containers': 1, 'gtm_containers': 0,
                                  'google_tag_containers': 1, 'target_matches': 1})
        self.assertEqual(len(calls), 2)
        for req, timeout in calls:
            url = urllib.parse.urlsplit(req.full_url)
            self.assertEqual((req.get_method(), url.scheme, url.netloc, timeout),
                             ('GET', 'https', 'tagmanager.googleapis.com', 20))
            self.assertEqual(req.get_header('Authorization'), 'Bearer ' + TOKEN)
            self.assertNotIn(TOKEN, req.full_url)
        account_url = urllib.parse.urlsplit(calls[0][0].full_url)
        container_url = urllib.parse.urlsplit(calls[1][0].full_url)
        self.assertEqual(account_url.path, '/tagmanager/v2/accounts')
        self.assertEqual(urllib.parse.parse_qs(account_url.query),
                         {'includeGoogleTags': ['true'], 'fields': [probe.ACCOUNT_FIELDS]})
        self.assertEqual(container_url.path, '/tagmanager/v2/accounts/123/containers')
        self.assertEqual(urllib.parse.parse_qs(container_url.query), {'fields': [probe.CONTAINER_FIELDS]})
        self.assertNotIn('123', str(counts))
        self.assertNotIn(probe.TARGET, str(counts))

    def test_pagination_keeps_the_mask_and_supports_tag_id_matches(self):
        urls = []
        def opener(req, timeout):
            urls.append(req.full_url)
            parsed = urllib.parse.urlsplit(req.full_url)
            query = urllib.parse.parse_qs(parsed.query)
            if parsed.path.endswith('/accounts'):
                if 'pageToken' not in query:
                    return Response({'account': [{'path': 'accounts/123'}], 'nextPageToken': 'a-next'})
                return Response({'account': [{'path': 'accounts/456'}]})
            if '/123/' in parsed.path and 'pageToken' not in query:
                return Response({'container': [{'publicId': 'GTM-EXAMPLE', 'tagIds': [probe.TARGET]}],
                                 'nextPageToken': 'c-next'})
            if '/123/' in parsed.path:
                return Response({'container': [{'publicId': 'GT-EXAMPLE'}]})
            return Response({'container': []})
        status, counts = call(opener)
        self.assertEqual((status, counts), ('ok', {'accounts': 2, 'containers': 2,
                         'gtm_containers': 1, 'google_tag_containers': 1, 'target_matches': 1}))
        self.assertEqual(len(urls), 5)
        for url in urls:
            parsed = urllib.parse.urlsplit(url)
            query = urllib.parse.parse_qs(parsed.query)
            expected = probe.ACCOUNT_FIELDS if parsed.path.endswith('/accounts') else probe.CONTAINER_FIELDS
            self.assertEqual(query['fields'], [expected])
        self.assertNotIn('a-next', str(counts))
        self.assertNotIn('c-next', str(counts))

    def test_empty_success(self):
        self.assertEqual(call(lambda *_a, **_k: Response({})),
                         ('ok', {'accounts': 0, 'containers': 0, 'gtm_containers': 0,
                                 'google_tag_containers': 0, 'target_matches': 0}))

    def test_unrequested_fields_are_rejected_without_exposing_values(self):
        bad_accounts = ({'account': [{'path': 'accounts/123', 'name': 'private-name'}]},
                        {'account': [{'path': 'accounts/123', 'shareData': True}]},
                        {'account': [{'path': 'accounts/123'}], 'unexpected': 'private-value'},
                        {'account': [{}]}, {'account': 'invalid'})
        for body in bad_accounts:
            with self.subTest(body=body), self.assertRaises(ValueError) as error:
                call(lambda *_a, **_k: Response(body))
            self.assertNotIn('private-', str(error.exception))
        for field in ('name', 'domainName', 'notes', 'features'):
            def opener(req, timeout):
                if urllib.parse.urlsplit(req.full_url).path.endswith('/accounts'):
                    return Response({'account': [{'path': 'accounts/123'}]})
                return Response({'container': [{'publicId': probe.TARGET, field: 'private-value'}]})
            with self.subTest(field=field), self.assertRaises(ValueError) as error:
                call(opener)
            self.assertNotIn('private-value', str(error.exception))

    def test_duplicate_keys_and_oversized_response_are_rejected(self):
        for raw in (b'{"account":[],"account":[]}',
                    b'{"account":[{"path":"accounts/123","path":"accounts/456"}]}',
                    b'x' * (probe.MAX_RESPONSE + 1)):
            with self.subTest(raw=raw[:60]), self.assertRaises(ValueError):
                call(lambda *_a, **_k: Response(raw))
        def duplicate_container(req, timeout):
            if urllib.parse.urlsplit(req.full_url).path.endswith('/accounts'):
                return Response({'account': [{'path': 'accounts/123'}]})
            return Response(b'{"container":[{"publicId":"one","publicId":"two"}]}')
        with self.assertRaises(ValueError):
            call(duplicate_container)

    def test_malformed_item_and_account_path_fail_closed(self):
        for account in ({'path': 'accounts/1/../../me'}, {'path': 123}):
            with self.subTest(account=account), self.assertRaises(ValueError):
                call(lambda *_a, **_k: Response({'account': [account]}))
        for container in ({'publicId': 123}, {'tagIds': 'not-a-list'}, {'tagIds': [123]}):
            def opener(req, timeout):
                if urllib.parse.urlsplit(req.full_url).path.endswith('/accounts'):
                    return Response({'account': [{'path': 'accounts/123'}]})
                return Response({'container': [container]})
            with self.subTest(container=container), self.assertRaises(ValueError):
                call(opener)

    def test_pagination_loops_and_limits_fail_closed(self):
        raw = {'nextPageToken': 'same-private-marker'}
        with self.assertRaisesRegex(ValueError, 'pagination'):
            call(lambda *_a, **_k: Response(raw))
        pages = iter(range(probe.MAX_PAGES + 1))
        with self.assertRaisesRegex(ValueError, 'pagination limit'):
            call(lambda *_a, **_k: Response({'nextPageToken': str(next(pages))}))
        with self.assertRaisesRegex(ValueError, 'page'):
            call(lambda *_a, **_k: Response({'nextPageToken': 'x' * (probe.MAX_PAGE_TOKEN + 1)}))

    def test_provider_reasons_are_allowlisted_and_error_is_closed(self):
        payload = b'{"error":{"details":[{"reason":"SERVICE_DISABLED","metadata":{"url":"private"}}]}}'
        error = urllib.error.HTTPError('https://test.invalid', 403, 'hidden', {}, io.BytesIO(payload))
        self.assertEqual(probe.error_category(error), 'api_disabled')
        other = urllib.error.HTTPError('https://test.invalid', 403, 'hidden', {},
                                       io.BytesIO(b'{"error":{"details":[{"reason":"personal-secret"}]}}'))
        self.assertEqual(probe.error_category(other), 'denied_unknown')
        body = io.BytesIO(payload)
        def deny(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 403, TOKEN, {}, body)
        self.assertEqual(call(deny), ('api_disabled', None))
        self.assertTrue(body.closed)

    def test_guard_and_generic_error_do_not_print_private_values(self):
        with patch.dict('os.environ', {'GITHUB_EVENT_NAME': 'schedule'}, clear=True), \
                patch.object(probe, 'inventory') as inventory:
            self.assertEqual(probe.main(), 1)
            inventory.assert_not_called()
        env = {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/example',
               'GITHUB_REPOSITORY_ID': '1102759388', 'SCM_GTM_CLIENT_ID': 'id',
               'SCM_GTM_CLIENT_SECRET': 'secret', 'SCM_GTM_REFRESH_TOKEN': 'refresh'}
        out, err = io.StringIO(), io.StringIO()
        with patch.dict('os.environ', env, clear=True), \
                patch.object(probe, 'inventory', side_effect=ValueError('private-name ' + TOKEN)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(probe.main(), 1)
        self.assertNotIn('private-name', out.getvalue() + err.getvalue())
        self.assertNotIn(TOKEN, out.getvalue() + err.getvalue())


if __name__ == '__main__':
    unittest.main()
