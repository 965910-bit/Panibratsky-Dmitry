"""Offline tests for the dedicated GA4 Workload Identity Federation probe."""
import contextlib
import io
import json
import sys
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import analytics_ga4_wif_read as probe

TOKEN = 'synthetic-access-token-never-log'
REPOSITORY = '965910-bit/Sample-Repo'
BRANCH_REF = probe.BRANCH_PREFIX + 'sample-repo'


def config():
    return {
        'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REF': 'refs/heads/main',
        'GITHUB_REF_PROTECTED': 'true',
        'GITHUB_REPOSITORY': REPOSITORY,
        'GITHUB_REPOSITORY_ID': probe.REPOSITORY_ID,
        'GITHUB_REPOSITORY_OWNER_ID': probe.OWNER_ID,
        'GITHUB_WORKFLOW_REF': REPOSITORY + '/' + probe.MAIN_WORKFLOW + '@refs/heads/main',
    }


class Response:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _limit):
        return self.data


def raw(value):
    return json.dumps(value).encode('utf-8')


def matching_stream(number='11', uri='https://scm-news.ru/'):
    return {
        'name': probe.PROPERTY + '/dataStreams/' + number,
        'webStreamData': {'measurementId': probe.MEASUREMENT, 'defaultUri': uri},
    }


def editor_summary(can_edit=True):
    return {'accountSummaries': [{'propertySummaries': [
        {'property': probe.PROPERTY, 'canEdit': can_edit},
    ]}]}


def queued_opener(payloads, calls=None):
    responses = iter(payloads)

    def open_request(req, timeout):
        if calls is not None:
            calls.append((req, timeout))
        payload = next(responses)
        return Response(payload if isinstance(payload, bytes) else raw(payload))

    return open_request


class TestWifConfig(unittest.TestCase):
    def test_valid_context_and_synthetic_config(self):
        self.assertIsNone(probe.check_config(config()))

    def test_run_context_is_fixed_and_fails_closed(self):
        changes = {
            'GITHUB_EVENT_NAME': 'pull_request',
            'GITHUB_REF': 'refs/heads/other',
            'GITHUB_REF_PROTECTED': 'false',
            'GITHUB_REPOSITORY': 'other/repository',
            'GITHUB_REPOSITORY_ID': '999999999',
            'GITHUB_REPOSITORY_OWNER_ID': '999999999',
            'GITHUB_WORKFLOW_REF': 'other/repository/.github/workflows/other.yml@refs/heads/main',
        }
        for key, value in changes.items():
            with self.subTest(key=key):
                env = config()
                env[key] = value
                with self.assertRaises(probe.ProbeError) as error:
                    probe.check_config(env)
                self.assertEqual(error.exception.code, 'context_rejected')

    def test_branch_probe_is_separate_from_the_main_workflow(self):
        env = config()
        env['GITHUB_REF'] = BRANCH_REF
        env['GITHUB_WORKFLOW_REF'] = REPOSITORY + '/' + probe.BRANCH_WORKFLOW + '@' + BRANCH_REF
        env['GITHUB_SHA'] = env['GITHUB_WORKFLOW_SHA'] = 'a' * 40
        self.assertIsNone(probe.check_config(env, branch_probe=True))
        with self.assertRaises(probe.ProbeError):
            probe.check_config(env)
        with self.assertRaises(probe.ProbeError):
            probe.check_config(config(), branch_probe=True)
        for field in ('GITHUB_EVENT_NAME', 'GITHUB_REPOSITORY_ID', 'GITHUB_WORKFLOW_REF',
                      'GITHUB_SHA', 'GITHUB_WORKFLOW_SHA'):
            bad = env.copy()
            bad[field] = 'wrong'
            with self.subTest(field=field), self.assertRaises(probe.ProbeError):
                probe.check_config(bad, branch_probe=True)
        bad = env.copy()
        bad['GITHUB_WORKFLOW_SHA'] = 'b' * 40
        with self.assertRaises(probe.ProbeError):
            probe.check_config(bad, branch_probe=True)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), mock.patch.object(probe, 'verify') as verify:
            self.assertEqual(probe.main(['--check-branch-config'], env), 0)
        verify.assert_not_called()
        self.assertIn('google_requests=0', output.getvalue())

    def test_preflight_does_not_fetch_a_token_or_call_google(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), mock.patch.object(probe, 'verify') as verify:
            self.assertEqual(probe.main(['--check-config'], config()), 0)
        verify.assert_not_called()
        self.assertIn('google_requests=0', output.getvalue())
        self.assertNotIn(probe.PROVIDER, output.getvalue())
        self.assertNotIn(probe.SERVICE_ACCOUNT, output.getvalue())

    def test_token_is_removed_from_environment_and_never_printed_on_failure(self):
        env = config()
        env['GA4_WIF_ACCESS_TOKEN'] = TOKEN
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors), \
                mock.patch.object(probe, 'verify', side_effect=probe.ProbeError('unauthorized', 'property')):
            self.assertEqual(probe.main([], env), 1)
        self.assertNotIn('GA4_WIF_ACCESS_TOKEN', env)
        self.assertNotIn(TOKEN, output.getvalue() + errors.getvalue())
        self.assertIn('status=unauthorized', errors.getvalue())
        self.assertIn('ga4_writes=0', errors.getvalue())

    def test_invalid_context_stops_before_read_or_network(self):
        env = config()
        env['GITHUB_REF'] = 'refs/heads/other'
        env['GA4_WIF_ACCESS_TOKEN'] = TOKEN
        with contextlib.redirect_stderr(io.StringIO()), mock.patch.object(probe, 'verify') as verify:
            self.assertEqual(probe.main([], env), 1)
        verify.assert_not_called()

    def test_success_logs_only_confirmation_flags(self):
        env = config()
        env['GA4_WIF_ACCESS_TOKEN'] = TOKEN
        output = io.StringIO()
        with contextlib.redirect_stdout(output), mock.patch.object(probe, 'verify', return_value=True) as verify:
            self.assertEqual(probe.main([], env), 0)
        verify.assert_called_once_with(TOKEN)
        self.assertEqual(output.getvalue().strip(),
                         '::notice title=GA4 WIF readiness::property_confirmed=true; '
                         'stream_confirmed=true; editing_allowed_reported=true; ga4_writes=0')
        self.assertNotIn(TOKEN, output.getvalue())
        self.assertNotIn(probe.PROVIDER, output.getvalue())
        self.assertNotIn(probe.SERVICE_ACCOUNT, output.getvalue())

    def test_main_and_http_flow_together_with_synthetic_responses(self):
        env = config()
        env['GA4_WIF_ACCESS_TOKEN'] = TOKEN
        calls = []
        fake_open = queued_opener([{'name': probe.PROPERTY},
                                   {'dataStreams': [matching_stream()]}, editor_summary()], calls)
        client = mock.Mock(open=fake_open)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), \
                mock.patch.object(probe.urllib.request, 'build_opener', return_value=client) as build:
            self.assertEqual(probe.main([], env), 0)
        self.assertEqual(len(calls), 3)
        self.assertEqual(build.call_count, 3)
        self.assertTrue(all(c.args[0] is probe.NoRedirect for c in build.call_args_list))
        self.assertNotIn('GA4_WIF_ACCESS_TOKEN', env)
        self.assertIn('property_confirmed=true; stream_confirmed=true; '
                      'editing_allowed_reported=true; ga4_writes=0', output.getvalue())
        self.assertNotIn(TOKEN, output.getvalue())


class TestWifProbe(unittest.TestCase):
    def test_property_and_paginated_stream_are_only_gets_with_minimal_fields(self):
        calls = []
        opener = queued_opener([
            {'name': probe.PROPERTY},
            {'dataStreams': [{'name': probe.PROPERTY + '/dataStreams/1'}],
             'nextPageToken': 'opaque-page'},
            {'dataStreams': [matching_stream()]},
            editor_summary(),
        ], calls)
        self.assertIs(probe.verify(TOKEN, opener=opener), True)
        self.assertEqual(len(calls), 4)
        for req, timeout in calls:
            url = urllib.parse.urlsplit(req.full_url)
            self.assertEqual((url.scheme, url.netloc), ('https', 'analyticsadmin.googleapis.com'))
            self.assertEqual(req.get_method(), 'GET')
            self.assertEqual(req.get_header('Authorization'), 'Bearer ' + TOKEN)
            self.assertEqual(timeout, 20)
            self.assertNotIn(TOKEN, req.full_url)
            self.assertIsNone(req.data)
        first = urllib.parse.urlsplit(calls[0][0].full_url)
        self.assertEqual(first.path, '/v1beta/' + probe.PROPERTY)
        self.assertEqual(urllib.parse.parse_qs(first.query), {'fields': ['name']})
        second = urllib.parse.urlsplit(calls[1][0].full_url)
        self.assertEqual(second.path, '/v1beta/' + probe.PROPERTY + '/dataStreams')
        self.assertEqual(urllib.parse.parse_qs(second.query),
                         {'pageSize': ['100'], 'fields': [probe.STREAM_FIELDS]})
        third = urllib.parse.parse_qs(urllib.parse.urlsplit(calls[2][0].full_url).query)
        self.assertEqual(third['pageToken'], ['opaque-page'])
        self.assertEqual(third['fields'], [probe.STREAM_FIELDS])
        fourth = urllib.parse.urlsplit(calls[3][0].full_url)
        self.assertEqual(fourth.path, '/v1beta/accountSummaries')
        self.assertEqual(urllib.parse.parse_qs(fourth.query),
                         {'pageSize': ['100'], 'fields': [probe.ACCOUNT_FIELDS]})

    def test_only_the_verified_stream_is_returned_for_targeted_operations(self):
        response = [{'name': probe.PROPERTY}, {'dataStreams': [matching_stream(number='37')]},
                    editor_summary()]
        self.assertEqual(probe.verify(TOKEN, opener=queued_opener(response), include_stream=True),
                         probe.PROPERTY + '/dataStreams/37')

    def test_wrong_property_stops_before_listing_streams(self):
        calls = []
        with self.assertRaises(probe.ProbeError) as error:
            probe.verify(TOKEN, opener=queued_opener([{'name': 'properties/999'}], calls))
        self.assertEqual(error.exception.code, 'property_mismatch')
        self.assertEqual(len(calls), 1)

    def test_bad_domain_or_ambiguous_stream_rejected(self):
        bad_uris = ('https://scm-news.ru.evil.invalid/', 'https://user@scm-news.ru/',
                    'https://scm-news.ru/path', 'https://scm-news.ru/?x=y',
                    'https://scm-news.ru:444/', 'https://scm-news.ru/\n',
                    'javascript:scm-news.ru')
        for uri in bad_uris:
            with self.subTest(uri=uri), self.assertRaises(probe.ProbeError) as error:
                probe.verify(TOKEN, opener=queued_opener([
                    {'name': probe.PROPERTY}, {'dataStreams': [matching_stream(uri=uri)]},
                ]))
            self.assertEqual(error.exception.code, 'stream_mismatch')
        for streams in ([], [matching_stream(), matching_stream(number='12')]):
            with self.subTest(streams=len(streams)), self.assertRaises(probe.ProbeError) as error:
                probe.verify(TOKEN, opener=queued_opener([
                    {'name': probe.PROPERTY}, {'dataStreams': streams},
                ]))
            self.assertEqual(error.exception.code, 'stream_mismatch')

    def test_bad_stream_shapes_and_names_are_rejected(self):
        payloads = (
            {'dataStreams': 'not-a-list'},
            {'dataStreams': [{}]},
            {'dataStreams': [{'name': 'properties/999/dataStreams/1'}]},
            {'dataStreams': [matching_stream(), matching_stream()]},
            {'dataStreams': [{'name': probe.PROPERTY + '/dataStreams/1', 'webStreamData': None}]},
            {'dataStreams': [matching_stream()] * 101},
            {'nextPageToken': None},
            {'nextPageToken': 'x\nprivate'},
        )
        for payload in payloads:
            with self.subTest(payload=str(payload)[:80]), self.assertRaises(probe.ProbeError) as error:
                probe.verify(TOKEN, opener=queued_opener([{'name': probe.PROPERTY}, payload]))
            self.assertEqual(error.exception.code, 'invalid_response')

    def test_pagination_cycles_and_limit_are_rejected(self):
        with self.assertRaises(probe.ProbeError) as error:
            probe.verify(TOKEN, opener=queued_opener([
                {'name': probe.PROPERTY}, {'nextPageToken': 'same'}, {'nextPageToken': 'same'},
            ]))
        self.assertEqual(error.exception.code, 'pagination_error')
        pages = [{'nextPageToken': str(i)} for i in range(probe.MAX_PAGES)]
        with self.assertRaises(probe.ProbeError) as error:
            probe.verify(TOKEN, opener=queued_opener([{'name': probe.PROPERTY}, *pages]))
        self.assertEqual(error.exception.code, 'pagination_error')

    def test_reader_or_missing_editor_flag_is_not_reported_as_editor(self):
        for summary in (editor_summary(False), {'accountSummaries': [{'propertySummaries': [
                {'property': probe.PROPERTY},
        ]}]}):
            with self.subTest(summary=summary), self.assertRaises(probe.ProbeError) as error:
                probe.verify(TOKEN, opener=queued_opener([
                    {'name': probe.PROPERTY}, {'dataStreams': [matching_stream()]}, summary,
                ]))
            self.assertEqual(error.exception.code, 'editor_required')
            self.assertEqual(error.exception.stage, 'permissions')

    def test_editor_confirmation_uses_all_pages_and_exact_property(self):
        calls = []
        first_page = {'accountSummaries': [{'propertySummaries': [
            {'property': 'properties/999', 'canEdit': True},
        ]}], 'nextPageToken': 'private-next-page'}
        self.assertIs(probe.verify(TOKEN, opener=queued_opener([
            {'name': probe.PROPERTY}, {'dataStreams': [matching_stream()]},
            first_page, editor_summary(),
        ], calls)), True)
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(calls[-1][0].full_url).query)
        self.assertEqual(query['pageToken'], ['private-next-page'])
        self.assertEqual(query['fields'], [probe.ACCOUNT_FIELDS])

        for bad in ({'accountSummaries': []}, {'accountSummaries': [
                {'propertySummaries': [{'property': 'properties/999', 'canEdit': True}]},
        ]}, {'accountSummaries': [
                {'propertySummaries': [
                    {'property': probe.PROPERTY, 'canEdit': True},
                    {'property': probe.PROPERTY, 'canEdit': True},
                ]},
        ]}):
            with self.subTest(bad=bad), self.assertRaises(probe.ProbeError) as error:
                probe.verify(TOKEN, opener=queued_opener([
                    {'name': probe.PROPERTY}, {'dataStreams': [matching_stream()]}, bad,
                ]))
            self.assertEqual(error.exception.code, 'permission_not_confirmed')

    def test_editor_confirmation_rejects_malformed_responses_and_loops(self):
        invalid = (
            {'accountSummaries': 'not-a-list'},
            {'accountSummaries': [{'propertySummaries': 'not-a-list'}]},
            {'accountSummaries': [{'propertySummaries': [
                {'property': probe.PROPERTY, 'canEdit': 'true'},
            ]}]},
            {'nextPageToken': 'line\nbreak'},
        )
        for payload in invalid:
            with self.subTest(payload=payload), self.assertRaises(probe.ProbeError) as error:
                probe.verify(TOKEN, opener=queued_opener([
                    {'name': probe.PROPERTY}, {'dataStreams': [matching_stream()]}, payload,
                ]))
            self.assertEqual(error.exception.code, 'invalid_response')
        with self.assertRaises(probe.ProbeError) as error:
            probe.verify(TOKEN, opener=queued_opener([
                {'name': probe.PROPERTY}, {'dataStreams': [matching_stream()]},
                {'nextPageToken': 'same'}, {'nextPageToken': 'same'},
            ]))
        self.assertEqual(error.exception.code, 'pagination_error')
        self.assertEqual(error.exception.stage, 'permissions')

    def test_invalid_json_duplicate_keys_and_oversized_bodies_are_rejected(self):
        for body in (b'not-json', b'{"name":"first","name":"second"}',
                     b'x' * (probe.MAX_RESPONSE + 1), b'[]'):
            with self.subTest(body=body[:40]), self.assertRaises(probe.ProbeError) as error:
                probe.verify(TOKEN, opener=queued_opener([body]))
            self.assertEqual(error.exception.code, 'invalid_response')

    def test_invalid_tokens_never_trigger_a_request(self):
        for token in ('', 'a\nb', TOKEN + ' ', None):
            with self.subTest(token=token):
                opener = mock.Mock()
                with self.assertRaises(probe.ProbeError) as error:
                    probe.verify(token, opener=opener)
                self.assertEqual(error.exception.code, 'invalid_token')
                opener.assert_not_called()

    def test_http_error_is_classified_without_echoing_private_content(self):
        classifications = {401: 'unauthorized', 403: 'forbidden_or_api_disabled',
                           404: 'not_found_or_hidden', 429: 'rate_limited', 500: 'http_error'}
        for status, expected in classifications.items():
            def deny(req, timeout):
                raise urllib.error.HTTPError(req.full_url, status, TOKEN, {}, io.BytesIO(TOKEN.encode()))
            with self.subTest(status=status), self.assertRaises(probe.ProbeError) as error:
                probe.verify(TOKEN, opener=deny)
            self.assertEqual(error.exception.code, expected)
            self.assertNotIn(TOKEN, str(error.exception))

    def test_network_error_does_not_include_private_details(self):
        def fail(_req, timeout):
            raise urllib.error.URLError(TOKEN)
        with self.assertRaises(probe.ProbeError) as error:
            probe.verify(TOKEN, opener=fail)
        self.assertEqual(error.exception.code, 'network_error')
        self.assertNotIn(TOKEN, str(error.exception))

    def test_redirects_are_refused(self):
        handler = probe.NoRedirect()
        request = urllib.request.Request('https://analyticsadmin.googleapis.com/')
        self.assertIsNone(handler.redirect_request(request, None, 302, 'redirect', {},
                                                   'https://example.invalid/'))
        opener = urllib.request.build_opener(probe.NoRedirect)
        redirects = [type(item) for item in opener.handlers
                     if isinstance(item, urllib.request.HTTPRedirectHandler)]
        self.assertEqual(redirects, [probe.NoRedirect])


class TestWorkflowSafety(unittest.TestCase):
    def test_workflow_is_manual_and_uses_the_editor_scope_without_user_management(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-wif.yml').read_text(encoding='utf-8')
        self.assertIn('  workflow_dispatch:', workflow)
        self.assertNotIn('  schedule:', workflow)
        self.assertNotIn('  pull_request:', workflow)
        self.assertNotIn('  push:', workflow)
        self.assertIn('id-token: write', workflow)
        self.assertIn('https://www.googleapis.com/auth/analytics.readonly', workflow)
        self.assertIn('https://www.googleapis.com/auth/analytics.edit', workflow)
        self.assertNotIn('analytics.manage.users', workflow)
        self.assertIn('access_token_lifetime: 300s', workflow)
        self.assertIn('create_credentials_file: false', workflow)
        self.assertIn('export_environment_variables: false', workflow)
        self.assertIn('workload_identity_provider: ' + probe.PROVIDER, workflow)
        self.assertIn('service_account: ' + probe.SERVICE_ACCOUNT, workflow)
        self.assertNotIn('${{ secrets.', workflow)
        self.assertIn('default: check', workflow)
        self.assertIn('default: false', workflow)
        self.assertIn('cancel-in-progress: false', workflow)
        self.assertIn('google-github-actions/auth@7c6bc770dae815cd3e89ee6cdf493a5fab2cc093', workflow)
        self.assertIn('github.repository_id == \'1102759388\'', workflow)
        self.assertIn('github.repository_owner_id == \'243865161\'', workflow)
        self.assertNotIn('TELEGRAM', workflow)
        self.assertIn('ref: ${{ github.workflow_sha }}', workflow)

    def test_legacy_privacy_writers_share_the_configuration_lock(self):
        for name in ('analytics-ga4-disable-form-measurement.yml',
                     'analytics-ga4-disable-search-outbound.yml',
                     'analytics-ga4-replace-goals.yml', 'analytics-ga4-configure.yml',
                     'analytics-ga4-safe-goals.yml'):
            with self.subTest(workflow=name):
                workflow = (ROOT / '.github/workflows' / name).read_text(encoding='utf-8')
                self.assertIn('group: analytics-ga4-configuration', workflow)
                self.assertIn('cancel-in-progress: false', workflow)

    def test_temporary_branch_probe_checks_out_workflow_revision(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-users-probe.yml').read_text(encoding='utf-8')
        self.assertIn('wif_branch_probe:', workflow)
        self.assertIn('ref: ${{ github.workflow_sha }}', workflow)
        self.assertIn('--check-branch-config', workflow)
        self.assertIn('analytics_ga4_wif_manage.py --branch-check', workflow)
        oidc_step = workflow.split('Verify GitHub OIDC claim compatibility', 1)[1].split(
            '- name: Obtain a short-lived Google token', 1)[0]
        self.assertIn('actions/github-script@ed597411d8f924073f98dfc5c65a23a2325f34cd', oidc_step)
        self.assertIn('core.getIDToken(audience)', oidc_step)
        self.assertIn('sha_equal: claims.sha === claims.workflow_sha', oidc_step)
        self.assertNotIn('core.setOutput', oidc_step)
        self.assertNotIn('console.log', oidc_step)
        self.assertIn('test_google:', workflow)
        self.assertIn('default: false', workflow)
        self.assertEqual(workflow.count('if: inputs.test_google == true'), 2)
        # Account-binding inspection is separately opted in and may only use
        # the read-only scope; never grant write-capable user management here.
        management_scope_lines = [line.strip() for line in workflow.splitlines()
                                  if 'https://www.googleapis.com/auth/analytics.manage.users' in line]
        self.assertEqual(management_scope_lines,
                         ['https://www.googleapis.com/auth/analytics.manage.users.readonly'])
        property_steps = workflow.split('- name: Obtain a short-lived Google token', 1)[1].split(
            '- name: Obtain a short-lived token for Search Console verification', 1)[0]
        self.assertNotIn('analytics.manage.users', property_steps)


if __name__ == '__main__':
    unittest.main()
