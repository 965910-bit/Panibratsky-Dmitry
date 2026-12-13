"""Offline tests: WIF checks, plans, targeted writes, and failure safety."""
import contextlib
import io
import json
import sys
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import analytics_ga4_wif_manage as manager
import analytics_ga4_wif_read as identity

TOKEN = 'synthetic-access-token-never-log'
REPOSITORY = '965910-bit/Sample-Repo'
EVENT = 'presentation_download'
STREAM = identity.PROPERTY + '/dataStreams/37'


def env(operation='check', apply='false', event=''):
    return {
        'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REF': 'refs/heads/main',
        'GITHUB_REF_PROTECTED': 'true',
        'GITHUB_REPOSITORY': REPOSITORY,
        'GITHUB_REPOSITORY_ID': identity.REPOSITORY_ID,
        'GITHUB_REPOSITORY_OWNER_ID': identity.OWNER_ID,
        'GITHUB_WORKFLOW_REF': REPOSITORY + '/' + identity.MAIN_WORKFLOW + '@refs/heads/main',
        'GITHUB_RUN_ATTEMPT': '1',
        'GA4_WIF_ACCESS_TOKEN': TOKEN,
        'SCM_GA4_OPERATION': operation,
        'SCM_GA4_APPLY': apply,
        'SCM_GA4_EVENT_NAME': event,
    }


def state(_token):
    return {'property': identity.PROPERTY, 'stream': STREAM, 'token': TOKEN,
            'can_edit': True, 'domain_matches': True}


class Response:
    def __init__(self, body):
        self.body = json.dumps(body).encode('utf-8')

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _limit):
        return self.body


def report_response(*, with_row=True):
    result = {'metricHeaders': [{'name': 'activeUsers', 'type': 'TYPE_INTEGER'}],
              'kind': 'analyticsData#runReport'}
    if with_row:
        result['rows'] = [{'metricValues': [{'value': '987654321'}]}]
        result['rowCount'] = 1
    return result


def branch_env(operation='check', apply='false', event=''):
    values = env(operation, apply, event)
    values['GITHUB_REF'] = identity.BRANCH_PREFIX + 'sample-repo'
    values['GITHUB_REF_PROTECTED'] = 'false'
    values['GITHUB_WORKFLOW_REF'] = REPOSITORY + '/' + identity.BRANCH_WORKFLOW + '@' + values['GITHUB_REF']
    values['GITHUB_SHA'] = values['GITHUB_WORKFLOW_SHA'] = 'a' * 40
    return values


def identity_responses():
    return [
        {'name': identity.PROPERTY},
        {'dataStreams': [{'name': STREAM, 'webStreamData': {
            'measurementId': identity.MEASUREMENT, 'defaultUri': 'https://scm-news.ru/',
        }}]},
        {'accountSummaries': [{'propertySummaries': [
            {'property': identity.PROPERTY, 'canEdit': True},
        ]}]},
    ]


class TestKeyEvent(unittest.TestCase):
    def test_plan_does_not_write_and_recognizes_existing_and_limit(self):
        create = mock.Mock()
        for existing, expected in ((set(), 'would_create'), ({EVENT}, 'already_present'),
                                   ({f'event_{n}' for n in range(manager.configure.LIMIT)}, 'limit_reached')):
            with self.subTest(expected=expected):
                result = manager.key_event(TOKEN, EVENT, identify=state,
                                           read=lambda _token: existing, create=create)
                self.assertEqual(result, expected)
        create.assert_not_called()

    def test_apply_rechecks_and_reads_back_one_target(self):
        identify = mock.Mock(side_effect=state)
        read = mock.Mock(side_effect=[set(), set(), {EVENT}])
        create = mock.Mock()
        self.assertEqual(manager.key_event(TOKEN, EVENT, apply=True, identify=identify,
                                           read=read, create=create), 'created_and_read_back')
        self.assertEqual(identify.call_count, 3)
        create.assert_called_once_with(identity.PROPERTY, TOKEN, EVENT)
        self.assertEqual(read.call_count, 3)

    def test_concurrent_event_or_limit_change_prevents_write(self):
        for second in ({EVENT}, {f'event_{n}' for n in range(manager.configure.LIMIT)}):
            create = mock.Mock()
            result = manager.key_event(TOKEN, EVENT, apply=True, identify=state,
                                       read=mock.Mock(side_effect=[set(), second]), create=create)
            self.assertIn(result, ('already_present', 'limit_reached'))
            create.assert_not_called()

    def test_previously_uncertain_event_is_never_created_automatically(self):
        for apply in (False, True):
            for existing, expected in ((set(), 'manual_reconciliation_required'),
                                       ({'interest_book'}, 'already_present')):
                with self.subTest(apply=apply, existing=existing):
                    create = mock.Mock()
                    result = manager.key_event(TOKEN, 'interest_book', apply=apply,
                                               identify=state, read=lambda _: existing,
                                               create=create)
                    self.assertEqual(result, expected)
                    create.assert_not_called()

    def test_create_timeout_is_never_retried(self):
        create = mock.Mock(side_effect=TimeoutError())
        with self.assertRaises(TimeoutError):
            manager.key_event(TOKEN, EVENT, apply=True, identify=state,
                              read=mock.Mock(return_value=set()), create=create)
        create.assert_called_once()

    def test_missing_readback_and_identity_change_stop(self):
        with self.assertRaises(manager.OperationError):
            manager.key_event(TOKEN, EVENT, apply=True, identify=state,
                              read=mock.Mock(return_value=set()), create=mock.Mock())
        create = mock.Mock()
        with self.assertRaises(manager.OperationError):
            manager.key_event(TOKEN, EVENT, apply=True,
                              identify=mock.Mock(side_effect=[state(TOKEN), manager.OperationError('no')]),
                              read=mock.Mock(return_value=set()), create=create)
        create.assert_not_called()

    def test_unknown_name_and_non_boolean_apply_fail_before_reads(self):
        for name, apply in (('unapproved_event', True), (EVENT, 'true')):
            identify, read, create = mock.Mock(), mock.Mock(), mock.Mock()
            with self.subTest(name=name), self.assertRaises(manager.OperationError):
                manager.key_event(TOKEN, name, apply=apply, identify=identify, read=read, create=create)
            identify.assert_not_called()
            read.assert_not_called()
            create.assert_not_called()

    def test_invalid_or_duplicate_key_event_data_rejected(self):
        for rows in ([{}], [{'eventName': EVENT}, {'eventName': EVENT}],
                     [{'eventName': 'x' * 129}]):
            with self.subTest(rows=rows), self.assertRaises(manager.OperationError):
                manager._key_event_names(TOKEN, pages=lambda *_: rows)


class TestPrivacy(unittest.TestCase):
    def test_plan_does_not_call_writers(self):
        form, search = mock.Mock(), mock.Mock()
        for operation in ('disable_forms', 'disable_search_outbound'):
            for before, expected in ((True, 'would_disable'), (False, 'already_disabled')):
                with self.subTest(operation=operation, before=before):
                    result = manager.privacy_operation(TOKEN, operation, identify=state,
                        inspect=lambda *_: before, disable_forms=form, disable_search=search)
                    self.assertEqual(result, expected)
        form.assert_not_called()
        search.assert_not_called()

    def test_apply_invokes_exact_writer_and_reidentifies(self):
        for operation in ('disable_forms', 'disable_search_outbound'):
            calls = []
            def writer(creds, *, identify):
                calls.append((creds, identify(*creds, include_private=True)))
                return 'disabled_and_read_back'
            unused = mock.Mock()
            kwargs = {'disable_forms': writer if operation == 'disable_forms' else unused,
                      'disable_search': writer if operation == 'disable_search_outbound' else unused}
            result = manager.privacy_operation(TOKEN, operation, apply=True, identify=state,
                                               inspect=lambda *_: True, **kwargs)
            self.assertEqual(result, 'disabled_and_read_back')
            self.assertEqual(calls, [((TOKEN,), state(TOKEN))])
            unused.assert_not_called()

    def test_settings_require_exact_stream_and_boolean_values(self):
        valid = {'name': STREAM + '/enhancedMeasurementSettings', 'streamEnabled': True,
                 'formInteractionsEnabled': True}
        self.assertTrue(manager._privacy_before(TOKEN, STREAM, 'disable_forms',
                                               read=lambda *_: valid))
        self.assertFalse(manager._privacy_before(TOKEN, STREAM, 'disable_search_outbound',
                                                read=lambda *_: valid))
        for bad in ({**valid, 'name': 'properties/999/dataStreams/1/enhancedMeasurementSettings'},
                    {**valid, 'streamEnabled': False},
                    {**valid, 'formInteractionsEnabled': 'true'}):
            with self.subTest(bad=bad), self.assertRaises(manager.OperationError):
                manager._privacy_before(TOKEN, STREAM, 'disable_forms', read=lambda *_: bad)

    def test_uncertain_writer_failure_is_not_retried(self):
        writer = mock.Mock(side_effect=TimeoutError())
        with self.assertRaises(TimeoutError):
            manager.privacy_operation(TOKEN, 'disable_forms', apply=True, identify=state,
                                      inspect=lambda *_: True, disable_forms=writer)
        writer.assert_called_once()


class TestPreflight(unittest.TestCase):
    def test_valid_preflight_checks_no_google_and_does_not_print_inputs(self):
        for values in (env(), env('key_event', 'false', EVENT),
                       env('disable_forms', 'true'), env('disable_search_outbound', 'false')):
            output = io.StringIO()
            with self.subTest(operation=values['SCM_GA4_OPERATION']), contextlib.redirect_stdout(output), \
                    mock.patch.object(manager, '_identify') as identify, \
                    mock.patch.object(manager, 'key_event') as write:
                self.assertEqual(manager.check_inputs(values), 0)
            identify.assert_not_called()
            write.assert_not_called()
            self.assertIn('inputs_ok; google_requests=0', output.getvalue())
            self.assertNotIn(TOKEN, output.getvalue())
            self.assertNotIn(EVENT, output.getvalue())

    def test_preflight_rejects_invalid_context_input_and_reruns_before_auth(self):
        wrong_branch = env()
        wrong_branch['GITHUB_REF'] = identity.BRANCH_PREFIX + 'sample-repo'
        wrong_protection = env()
        wrong_protection['GITHUB_REF_PROTECTED'] = 'false'
        rerun = env('disable_forms', 'true')
        rerun['GITHUB_RUN_ATTEMPT'] = '2'
        cases = (wrong_branch, wrong_protection, rerun, env('unknown'), env('check', 'true'),
                 env('key_event', 'true', 'not_allowlisted'), env('key_event', 'false', ''),
                 env('disable_forms', 'false', EVENT))
        for values in cases:
            errors = io.StringIO()
            with self.subTest(operation=values['SCM_GA4_OPERATION']), contextlib.redirect_stderr(errors), \
                    mock.patch.object(manager, '_identify') as identify, \
                    mock.patch.object(manager, 'privacy_operation') as write:
                self.assertEqual(manager.check_inputs(values), 1)
            identify.assert_not_called()
            write.assert_not_called()
            self.assertIn('invalid_context_or_inputs; google_requests=0', errors.getvalue())
            self.assertNotIn(TOKEN, errors.getvalue())

    def test_production_workflow_scopes_checks_and_plans_separately_from_apply(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-wif.yml').read_text(encoding='utf-8')
        ga4 = workflow.split('\n  gsc:\n', 1)[0]
        read = ga4.split('- name: Obtain a short-lived GA4 token for a check or plan', 1)[1]
        read = read.split('- name: Obtain a short-lived GA4 token for an explicit apply', 1)[0]
        apply = ga4.split('- name: Obtain a short-lived GA4 token for an explicit apply', 1)[1]
        apply = apply.split('- name: Check or run the selected operation', 1)[0]
        self.assertLess(ga4.index('--check-inputs'), ga4.index('id: ga4_read_auth'))
        self.assertLess(ga4.index('--check-inputs'), ga4.index('id: ga4_apply_auth'))
        self.assertIn('if: inputs.apply != true', read)
        self.assertIn('access_token_scopes: https://www.googleapis.com/auth/analytics.readonly', read)
        self.assertNotIn('https://www.googleapis.com/auth/analytics.edit', read)
        self.assertIn('if: inputs.apply == true', apply)
        self.assertIn('https://www.googleapis.com/auth/analytics.edit', apply)
        self.assertIn('steps.ga4_apply_auth.outputs.access_token || steps.ga4_read_auth.outputs.access_token', ga4)
        self.assertNotIn('analytics.manage.users', ga4)


class TestMain(unittest.TestCase):
    def test_check_reads_report_but_logs_no_rows_or_token(self):
        values = env()
        output = io.StringIO()
        with contextlib.redirect_stdout(output), mock.patch.object(manager, '_identify', return_value=state(TOKEN)), \
                mock.patch.object(manager, 'check_report', return_value=True) as report:
            self.assertEqual(manager.main(values), 0)
        report.assert_called_once_with(TOKEN)
        self.assertNotIn('GA4_WIF_ACCESS_TOKEN', values)
        self.assertIn('ga4_writes=0', output.getvalue())
        self.assertNotIn(TOKEN, output.getvalue())

    def test_bad_context_input_and_rerun_never_reach_write(self):
        cases = [env('key_event', 'true', EVENT), env('key_event', 'true', EVENT),
                 env('check', 'true'), env('key_event', 'yes', EVENT), env('unknown')]
        cases[0]['GITHUB_REF'] = identity.BRANCH_PREFIX + 'sample-repo'
        cases[1]['GITHUB_RUN_ATTEMPT'] = '2'
        for values in cases:
            with self.subTest(values=values), contextlib.redirect_stderr(io.StringIO()), \
                    mock.patch.object(manager, 'key_event') as write, \
                    mock.patch.object(manager, 'privacy_operation') as privacy:
                self.assertEqual(manager.main(values), 1)
                write.assert_not_called()
                privacy.assert_not_called()

    def test_apply_failure_is_uncertain_and_does_not_leak(self):
        values = env('key_event', 'true', EVENT)
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), \
                mock.patch.object(manager, 'key_event', side_effect=TimeoutError(TOKEN)) as write:
            self.assertEqual(manager.main(values), 1)
        write.assert_called_once()
        self.assertIn('inspect_current_state_before_retry', errors.getvalue())
        self.assertNotIn(TOKEN, errors.getvalue())

    def test_report_uses_only_fixed_property_and_fixed_aggregate_query(self):
        fetch = mock.Mock(return_value=report_response())
        self.assertIs(manager.check_report(TOKEN, fetch=fetch), True)
        fetch.assert_called_once_with(identity.PROPERTY, TOKEN, 'runReport', manager.REPORT_BODY)
        self.assertNotIn('dimensions', manager.REPORT_BODY)
        self.assertIs(manager.check_report(TOKEN, fetch=lambda *_: report_response(with_row=False)), True)

    def test_report_rejects_malformed_success_responses(self):
        invalid = (None, {}, {'rows': []},
                   {'metricHeaders': [{'name': 'other', 'type': 'TYPE_INTEGER'}]},
                   {'metricHeaders': [{'name': 'activeUsers', 'type': 'TYPE_FLOAT'}]},
                   {**report_response(), 'kind': 'wrong'},
                   {**report_response(), 'dimensionHeaders': [{'name': 'unexpected'}]},
                   {**report_response(), 'rowCount': 0},
                   {**report_response(), 'rows': [{'metricValues': [{'value': 'private'}]}]},
                   {**report_response(), 'rows': [{'metricValues': [{'value': '1'}],
                                                   'dimensionValues': [{'value': 'unexpected'}]}]},
                   {**report_response(), 'rows': [None]},
                   {**report_response(), 'rows': report_response()['rows'] * 2})
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(manager.OperationError):
                manager.check_report(TOKEN, fetch=lambda *_: value)

    def test_http_check_is_three_gets_and_a_read_only_report_post(self):
        requests = []
        payloads = iter([*identity_responses(), report_response()])
        def open_request(req, timeout):
            requests.append(req)
            return Response(next(payloads))
        fake = mock.Mock(open=open_request)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), \
                mock.patch.object(identity.urllib.request, 'build_opener', return_value=fake):
            self.assertEqual(manager.main(env()), 0)
        self.assertEqual([request.get_method() for request in requests], ['GET', 'GET', 'GET', 'POST'])
        report = urllib.parse.urlsplit(requests[-1].full_url)
        self.assertEqual((report.hostname, report.path),
                         ('analyticsdata.googleapis.com', '/v1beta/' + identity.PROPERTY + ':runReport'))
        self.assertNotIn('987654321', output.getvalue())
        self.assertNotIn(TOKEN, output.getvalue())

    def test_branch_check_reads_report_but_rejects_every_write_operation(self):
        values = branch_env()
        output = io.StringIO()
        with contextlib.redirect_stdout(output), mock.patch.object(manager, '_identify', return_value=state(TOKEN)), \
                mock.patch.object(manager, 'check_report', return_value=True) as report:
            self.assertEqual(manager.main(values, branch_probe=True), 0)
        report.assert_called_once_with(TOKEN)
        self.assertIn('report_read_confirmed', output.getvalue())
        self.assertIn('ga4_writes=0', output.getvalue())
        for operation in manager.WRITE_OPERATIONS:
            for apply in ('false', 'true'):
                with self.subTest(operation=operation, apply=apply), contextlib.redirect_stderr(io.StringIO()), \
                        mock.patch.object(manager, 'key_event') as event, \
                        mock.patch.object(manager, 'privacy_operation') as privacy:
                    self.assertEqual(manager.main(branch_env(operation, apply), branch_probe=True), 1)
                    event.assert_not_called()
                    privacy.assert_not_called()

    def test_http_branch_check_reads_identity_and_report_without_writes(self):
        requests = []
        payloads = iter([*identity_responses(), report_response()])
        def open_request(req, timeout):
            requests.append(req)
            return Response(next(payloads))
        output = io.StringIO()
        with contextlib.redirect_stdout(output), \
                mock.patch.object(identity.urllib.request, 'build_opener', return_value=mock.Mock(open=open_request)):
            self.assertEqual(manager.main(branch_env(), branch_probe=True), 0)
        self.assertEqual([req.get_method() for req in requests], ['GET', 'GET', 'GET', 'POST'])
        self.assertTrue(requests[-1].full_url.startswith('https://analyticsdata.googleapis.com/'))
        self.assertIn('ga4_writes=0', output.getvalue())
        self.assertNotIn('987654321', output.getvalue())
        self.assertNotIn(TOKEN, output.getvalue())

    def test_read_failure_details_are_allowlisted_and_do_not_leak(self):
        for error, expected in ((identity.ProbeError('editor_required', 'permissions'),
                                 'stage=permissions; status=editor_required'),
                                (manager.reports.ReportError('http_403_service_disabled'),
                                 'stage=report; status=http_403_service_disabled'),
                                (manager.OperationError('invalid_report_response'),
                                 'stage=report; status=invalid_response')):
            errors = io.StringIO()
            with self.subTest(expected=expected), contextlib.redirect_stderr(errors), \
                    mock.patch.object(manager, '_identify', side_effect=error):
                self.assertEqual(manager.main(env()), 1)
            self.assertIn(expected, errors.getvalue())
            self.assertIn('ga4_writes=0', errors.getvalue())
            self.assertNotIn(TOKEN, errors.getvalue())
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), \
                mock.patch.object(manager, '_identify', side_effect=identity.ProbeError(TOKEN, 'permissions')):
            self.assertEqual(manager.main(env()), 1)
        self.assertNotIn(TOKEN, errors.getvalue())
        self.assertIn('check_or_plan_failed', errors.getvalue())

    def test_http_privacy_applies_only_targeted_patch_and_reads_back(self):
        name = STREAM + '/enhancedMeasurementSettings'
        for operation, keys in (('disable_forms', ('formInteractionsEnabled',)),
                                ('disable_search_outbound', ('siteSearchEnabled', 'outboundClicksEnabled'))):
            with self.subTest(operation=operation):
                before = {'name': name, 'streamEnabled': True, 'formInteractionsEnabled': True,
                          'siteSearchEnabled': True, 'outboundClicksEnabled': True}
                after = {**before, **{key: False for key in keys}}
                # Initial preflight, the writer's independent preflight, PATCH,
                # then readback through the actual existing privacy writer.
                payloads = iter([*identity_responses(), before, *identity_responses(),
                                 before, after, after])
                requests = []
                def open_request(req, timeout):
                    requests.append(req)
                    return Response(next(payloads))
                fake = mock.Mock(open=open_request)
                output = io.StringIO()
                with contextlib.redirect_stdout(output), \
                        mock.patch.object(identity.urllib.request, 'build_opener', return_value=fake):
                    self.assertEqual(manager.main(env(operation, 'true')), 0)
                patches = [req for req in requests if req.get_method() == 'PATCH']
                self.assertEqual(len(patches), 1)
                self.assertTrue(all(req.get_method() in ('GET', 'PATCH') for req in requests))
                url = urllib.parse.urlsplit(patches[0].full_url)
                self.assertEqual((url.hostname, url.path),
                                 ('analyticsadmin.googleapis.com', '/v1alpha/' + name))
                self.assertEqual(urllib.parse.parse_qs(url.query), {'updateMask': [','.join(keys)]})
                self.assertEqual(json.loads(patches[0].data), {key: False for key in keys})
                self.assertEqual(requests[-1].get_method(), 'GET')
                self.assertIn('disabled_and_read_back', output.getvalue())
                self.assertNotIn(TOKEN, output.getvalue())

    def test_http_apply_creates_exactly_one_approved_event_and_reads_it_back(self):
        requests = []
        payloads = iter([
            *identity_responses(), {'keyEvents': []},
            *identity_responses(), {'keyEvents': []},
            {'eventName': EVENT},
            *identity_responses(), {'keyEvents': [{'eventName': EVENT}]},
        ])
        def open_request(req, timeout):
            requests.append(req)
            return Response(next(payloads))
        fake = mock.Mock(open=open_request)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), \
                mock.patch.object(identity.urllib.request, 'build_opener', return_value=fake):
            self.assertEqual(manager.main(env('key_event', 'true', EVENT)), 0)
        writes = [req for req in requests if req.get_method() == 'POST']
        self.assertEqual(len(writes), 1)
        url = urllib.parse.urlsplit(writes[0].full_url)
        self.assertEqual((url.hostname, url.path),
                         ('analyticsadmin.googleapis.com', '/v1beta/' + identity.PROPERTY + '/keyEvents'))
        self.assertEqual(json.loads(writes[0].data), {'eventName': EVENT})
        self.assertIn('created_and_read_back', output.getvalue())
        self.assertNotIn(TOKEN, output.getvalue())


if __name__ == '__main__':
    unittest.main()
