import base64
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import google_wif_inventory_inspection as inventory
import google_wif_priority_inspection as encrypted

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import x25519
except ImportError:
    x25519 = None

TOKEN = 'a-valid-fixture-token'
SHA = 'a' * 40


def public_key(key):
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def private_key(key):
    return key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                             serialization.NoEncryption())


def captured_annotations(output):
    result = []
    prefix = '::notice title=' + inventory.ANNOTATION_TITLE
    for line in output.splitlines():
        if line.startswith(prefix):
            title, separator, message = line.removeprefix('::notice title=').partition('::')
            if separator:
                result.append({'title': title, 'message': message})
    return result


def environment(key):
    return {
        'GITHUB_ACTIONS': 'true', 'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REF': 'refs/heads/main', 'GITHUB_REF_PROTECTED': 'true',
        'GITHUB_REPOSITORY': 'fixture/repository', 'GITHUB_REPOSITORY_ID': '1102759388',
        'GITHUB_REPOSITORY_OWNER_ID': '243865161', 'GITHUB_ACTOR_ID': '243865161',
        'SCM_WIF_SENDER_ID': '243865161',
        'GITHUB_WORKFLOW_REF': 'fixture/repository/.github/workflows/analytics-ga4-wif.yml@refs/heads/main',
        'GITHUB_RUN_ATTEMPT': '1', 'GITHUB_SHA': SHA, 'SCM_WIF_WORKFLOW_SHA': SHA,
        'GITHUB_RUN_ID': '123456', 'SCM_WIF_OPERATION': inventory.OPERATION,
        'SCM_WIF_APPLY': 'false', 'SCM_WIF_EVENT_NAME': '',
        'SCM_WIF_RECIPIENT': base64.b64encode(public_key(key)).decode('ascii'),
    }


def response(url):
    return {'inspectionResult': {'indexStatusResult': {
        'coverageState': 'Submitted and indexed', 'verdict': 'PASS',
        'robotsTxtState': 'ALLOWED', 'indexingState': 'INDEXING_ALLOWED',
        'pageFetchState': 'SUCCESSFUL', 'googleCanonical': url, 'userCanonical': url,
        'lastCrawlTime': '2026-12-01T02:03:04Z',
    }}}


@unittest.skipUnless(x25519, 'cryptography not installed')
class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.key = x25519.X25519PrivateKey.generate()
        self.env = environment(self.key)

    def test_exact_fixed_inventory_contains_sitemap_and_three_extra_pages(self):
        self.assertEqual(inventory.validate_urls(), inventory.URLS)
        self.assertEqual(len(inventory.URLS), len(inventory.inspection.URLS) + 3)
        self.assertEqual(len(inventory.URLS), len(set(inventory.URLS)))
        self.assertEqual(inventory.URLS[-3:], tuple(inventory.inspection.BASE + x for x in inventory.EXTRA_PAGES))
        self.assertIn('https://scm-news.ru/scm-search-console-privacy.html', inventory.URLS)
        for name in ('rop-calculator.html', 'demurrage-calculator.html'):
            self.assertIn(inventory.inspection.BASE + name, inventory.inspection.URLS)
        self.assertNotIn('https://scm-news.ru/scm-platform/meeting-protocol.htm', inventory.URLS)

    def test_context_requires_owner_protected_main_no_writes_and_valid_key(self):
        self.assertEqual(inventory.check_context(self.env), (public_key(self.key), '123456'))
        changes = {'SCM_WIF_OPERATION': 'gsc_priority_encrypted', 'GITHUB_ACTOR_ID': '1',
                   'SCM_WIF_SENDER_ID': '1', 'GITHUB_REF': 'refs/heads/other',
                   'GITHUB_REF_PROTECTED': 'false', 'GITHUB_RUN_ATTEMPT': '2',
                   'SCM_WIF_APPLY': 'true', 'SCM_WIF_EVENT_NAME': 'bad',
                   'SCM_WIF_WORKFLOW_SHA': 'b' * 40, 'SCM_WIF_RECIPIENT': 'bad'}
        for key, value in changes.items():
            with self.subTest(key=key), self.assertRaises(inventory.InventoryError):
                inventory.check_context(dict(self.env, **{key: value}))

    def test_inventory_reads_each_fixed_url_once_and_distinguishes_states(self):
        visited = []
        def call(token, url, prop):
            visited.append((token, url, prop))
            item = response(url)
            if url == inventory.URLS[1]:
                item['inspectionResult']['indexStatusResult'].update(
                    coverageState='Crawled - currently not indexed', verdict='NEUTRAL',
                    googleCanonical=inventory.URLS[0])
            return item
        report = inventory.inspect_inventory(TOKEN, verify=lambda _: 'siteOwner', call=call,
                                             now=datetime(2026, 12, 4, tzinfo=timezone.utc))
        self.assertTrue(report['complete'])
        self.assertEqual(report['completed'], len(inventory.URLS))
        self.assertEqual([row[1] for row in visited], list(inventory.URLS))
        self.assertTrue(all(row[0] == TOKEN and row[2] == inventory.DOMAIN_PROPERTY for row in visited))
        rows = list(inventory.expanded_rows(report))
        self.assertEqual(rows[0]['coverage'], 'submitted_indexed')
        self.assertEqual(rows[0]['verdict'], 'PASS')
        self.assertEqual(rows[0]['fetch'], 'SUCCESSFUL')
        self.assertEqual(rows[0]['robots'], 'ALLOWED')
        self.assertEqual(rows[0]['indexing'], 'INDEXING_ALLOWED')
        self.assertEqual(rows[0]['google_canonical'], 'same')
        self.assertEqual(rows[1]['coverage'], 'crawled_not_indexed')
        self.assertEqual(rows[1]['google_canonical'], '/')
        self.assertNotIn(TOKEN, json.dumps(report))

    def test_identity_failure_is_closed_before_requests(self):
        call = Mock()
        for token, permission in (('', 'siteOwner'), (TOKEN, 'siteFullUser')):
            with self.subTest(token=token, permission=permission), self.assertRaises(inventory.InventoryError):
                inventory.inspect_inventory(token, verify=lambda _: permission, call=call)
        call.assert_not_called()

    def test_error_stops_without_retry_and_redacts_provider_text(self):
        calls = []
        def call(token, url, prop):
            calls.append(url)
            if len(calls) == 2:
                raise urllib.error.HTTPError('https://private.invalid/secret', 429, 'private message', {}, None)
            return response(url)
        report = inventory.inspect_inventory(TOKEN, verify=lambda _: 'siteOwner', call=call)
        self.assertFalse(report['complete'])
        self.assertEqual(report['completed'], 1)
        self.assertEqual(report['error'], 'http_429')
        self.assertEqual(calls, list(inventory.URLS[:2]))
        self.assertNotIn('private', json.dumps(report))
        self.assertNotIn('secret', json.dumps(report))

    def test_deadline_stops_before_next_request(self):
        times = iter([0, 0, inventory.MAX_SECONDS])
        call = Mock(side_effect=lambda token, url, prop: response(url))
        report = inventory.inspect_inventory(TOKEN, verify=lambda _: 'siteOwner', call=call, clock=lambda: next(times))
        self.assertEqual(report['completed'], 1)
        self.assertEqual(report['error'], 'deadline')
        self.assertEqual(call.call_count, 1)

    def test_unknown_coverage_is_bounded_encrypted_data_not_a_command(self):
        def call(token, url, prop):
            item = response(url)
            item['inspectionResult']['indexStatusResult'].update(
                coverageState='Unclassified fixture status', verdict='sensitive provider text',
                googleCanonical='https://elsewhere.invalid/secret', userCanonical='javascript:bad',
                lastCrawlTime='not-a-date')
            return item
        report = inventory.inspect_inventory(TOKEN, verify=lambda _: 'siteOwner', call=call)
        row = next(inventory.expanded_rows(report))
        self.assertEqual(row['coverage'], 'other_or_unknown')
        self.assertEqual(row['verdict'], 'UNKNOWN')
        self.assertEqual(row['google_canonical'], 'other')
        self.assertEqual(row['user_canonical'], 'other')
        self.assertIsNone(row['last_crawl_time'])
        self.assertEqual(row['unclassified_label'], 'Unclassified fixture status')
        self.assertNotIn('sensitive', json.dumps(report))
        self.assertNotIn('elsewhere', json.dumps(report))
        envelope = encrypted.encrypt_report(report, public_key(self.key), '123456')
        self.assertNotIn('Unclassified fixture status', json.dumps(envelope))
        for invalid in ('<script>bad</script>', '::error::bad\n', 'x' * 121, None):
            self.assertIsNone(inventory.unclassified_label(invalid))

    def test_unknown_label_dictionary_is_capped(self):
        labels = iter('Fixture status ' + str(n) for n in range(len(inventory.URLS)))
        def call(token, url, prop):
            item = response(url)
            item['inspectionResult']['indexStatusResult']['coverageState'] = next(labels)
            return item
        report = inventory.inspect_inventory(TOKEN, verify=lambda _: 'siteOwner', call=call)
        self.assertEqual(len(report['unclassified_labels']), inventory.MAX_UNCLASSIFIED_LABELS)
        self.assertIsNone(report['rows'][-1][-1])

    def test_full_inventory_roundtrips_within_annotation_limit(self):
        labels = iter('Unknown fixture ' + str(n) + 'x' * 95 for n in range(len(inventory.URLS)))
        longest_url = max(inventory.URLS, key=len)
        def call(token, url, prop):
            item = response(url)
            item['inspectionResult']['indexStatusResult'].update(
                coverageState=next(labels), verdict='VERDICT_UNSPECIFIED',
                pageFetchState='PAGE_FETCH_STATE_UNSPECIFIED',
                indexingState='INDEXING_STATE_UNSPECIFIED',
                robotsTxtState='ROBOTS_TXT_STATE_UNSPECIFIED',
                googleCanonical=longest_url, userCanonical=longest_url,
                lastCrawlTime='2026-12-01T02:03:04.123456+00:00')
            return item
        report = inventory.inspect_inventory(TOKEN, verify=lambda _: 'siteOwner', call=call)
        self.assertEqual(len(report['unclassified_labels']), inventory.MAX_UNCLASSIFIED_LABELS)
        envelope = encrypted.encrypt_report(report, public_key(self.key), '123456')
        parts = inventory.annotation_parts(envelope)
        self.assertGreater(len(parts), 1)
        self.assertLessEqual(len(parts), 9)
        self.assertTrue(all(0 < len(part) <= inventory.ANNOTATION_PART_SIZE < 4096 for _, part in parts))
        self.assertNotIn('scm-news.ru', ''.join(part for _, part in parts))
        annotations = [{'title': title, 'message': part} for title, part in reversed(parts)]
        recovered = inventory.reassemble_annotations(annotations)
        self.assertEqual(encrypted.decrypt_report(recovered, private_key(self.key), '123456'), report)
        self.assertEqual(next(inventory.expanded_rows(report))['fetch'], 'PAGE_FETCH_STATE_UNSPECIFIED')

    def test_missing_duplicate_or_malformed_annotation_parts_fail_closed(self):
        envelope = encrypted.encrypt_report({'data': 'x' * 6000}, public_key(self.key), '123456')
        parts = [{'title': title, 'message': part} for title, part in inventory.annotation_parts(envelope)]
        self.assertGreater(len(parts), 1)
        invalid = [parts[:-1], parts + parts[:1], parts + [{'title': inventory.ANNOTATION_TITLE + '1/99', 'message': 'A'}],
                   [dict(parts[0], message='::error::injection')] + parts[1:],
                   [dict(parts[0], message='A' * 4096)] + parts[1:]]
        for annotations in invalid:
            with self.subTest(parts=len(annotations)), self.assertRaises(inventory.InventoryError):
                inventory.reassemble_annotations(annotations)

    def test_main_outputs_only_ciphertext_and_removes_token(self):
        report = {'complete': True, 'rows': [['private-fixture-canary']]}
        self.env['GSC_WIF_ACCESS_TOKEN'] = TOKEN
        out, err = io.StringIO(), io.StringIO()
        with patch.object(inventory, 'inspect_inventory', return_value=report) as read, redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(inventory.main([], self.env), 0)
        read.assert_called_once_with(TOKEN)
        self.assertNotIn(TOKEN, out.getvalue() + err.getvalue())
        self.assertNotIn('private-fixture-canary', out.getvalue() + err.getvalue())
        self.assertNotIn('GSC_WIF_ACCESS_TOKEN', self.env)
        annotations = captured_annotations(out.getvalue())
        self.assertTrue(annotations)
        envelope = inventory.reassemble_annotations(annotations)
        self.assertEqual(encrypted.decrypt_report(envelope, private_key(self.key), '123456'), report)
        self.assertIn('telegram_writes=0', out.getvalue())

    def test_partial_result_is_encrypted_and_fails(self):
        report = {'complete': False, 'rows': [['partial-secret']]}
        self.env['GSC_WIF_ACCESS_TOKEN'] = TOKEN
        output = io.StringIO()
        with patch.object(inventory, 'inspect_inventory', return_value=report), redirect_stdout(output):
            self.assertEqual(inventory.main([], self.env), 1)
        self.assertNotIn('partial-secret', output.getvalue())
        annotations = captured_annotations(output.getvalue())
        self.assertTrue(annotations)
        envelope = inventory.reassemble_annotations(annotations)
        self.assertEqual(encrypted.decrypt_report(envelope, private_key(self.key), '123456'), report)

    def test_config_check_never_authenticates_or_reads_google(self):
        with patch.object(inventory, 'inspect_inventory') as read, redirect_stdout(io.StringIO()):
            self.assertEqual(inventory.main(['--check-config'], self.env), 0)
        read.assert_not_called()

    def test_request_is_fixed_post_without_redirects_and_rejects_arbitrary_urls(self):
        body = json.dumps(response(inventory.URLS[0])).encode()
        fake = Mock()
        fake.__enter__ = Mock(return_value=fake)
        fake.__exit__ = Mock(return_value=False)
        fake.read.return_value = body
        with patch.object(inventory.urllib.request, 'build_opener') as opener:
            opener.return_value.open.return_value = fake
            self.assertEqual(inventory.request(TOKEN, inventory.URLS[0], inventory.DOMAIN_PROPERTY), json.loads(body))
            self.assertIs(opener.call_args.args[0], inventory.inspection.NoRedirect)
            req = opener.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url, inventory.inspection.ENDPOINT)
            self.assertEqual(req.get_method(), 'POST')
            self.assertEqual(json.loads(req.data)['inspectionUrl'], inventory.URLS[0])
            for bad in ('https://evil.invalid/', 'https://scm-news.ru/?secret=1',
                        'https://scm-news.ru/scm-platform/meeting-protocol.htm'):
                with self.subTest(url=bad), self.assertRaises(inventory.InventoryError):
                    inventory.request(TOKEN, bad, inventory.DOMAIN_PROPERTY)


class WorkflowSafetyTests(unittest.TestCase):
    def test_inventory_job_is_owner_only_encrypted_read_only_and_no_telegram(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-wif.yml').read_text(encoding='utf-8')
        job = workflow.split('\n  gsc_inventory_encrypted:\n', 1)[1].split('\n  gsc_demand_preview:', 1)[0]
        for text in ("github.event_name == 'workflow_dispatch'", 'github.run_attempt == 1',
                     "github.ref == 'refs/heads/main'", "github.actor_id == '243865161'",
                     'github.event.sender.id == 243865161', "inputs.operation == 'gsc_inventory_encrypted'",
                     'inputs.apply == false', "inputs.event_name == ''", 'group: google-full-url-inspection',
                     'access_token_scopes: https://www.googleapis.com/auth/webmasters.readonly',
                     'access_token_lifetime: 420s', 'timeout-minutes: 8',
                     'recipient_public_key', 'scripts/google_wif_inventory_inspection.py',
                     'persist-credentials: false'):
            self.assertIn(text, job)
        self.assertNotIn('TELEGRAM', job)
        self.assertNotIn('upload-artifact', job)
        self.assertNotIn('issues: write', job)
        self.assertNotIn('analytics.edit', job)
        self.assertNotIn('access_token_scopes: https://www.googleapis.com/auth/webmasters\n', job)
        self.assertLess(job.index('--check-config'), job.index('google-github-actions/auth@'))
        self.assertLess(inventory.MAX_SECONDS + 15, 420)


if __name__ == '__main__':
    unittest.main()
