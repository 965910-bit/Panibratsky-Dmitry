"""Offline security and regression tests for opt-in WIF monitoring."""
import contextlib
import io
import os
import subprocess
import sys
import textwrap
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import analytics_ga4_wif_read as ga4
import analytics_ga4_reports_diagnostic as reports
import google_wif_monitors as monitors

TOKEN = 'ya29.Test_token-123456789'
SHA = 'a' * 40
REPO = 'example/repository'
STREAM = ga4.PROPERTY + '/dataStreams/12345'


def base_env():
    return {
        'GITHUB_REPOSITORY': REPO,
        'GITHUB_REPOSITORY_ID': ga4.REPOSITORY_ID,
        'GITHUB_REPOSITORY_OWNER_ID': ga4.OWNER_ID,
        'GITHUB_REF': 'refs/heads/main',
        'GITHUB_REF_PROTECTED': 'true',
        'GITHUB_WORKFLOW_REF': REPO + '/' + ga4.MAIN_WORKFLOW + '@refs/heads/main',
        'GITHUB_SHA': SHA,
        'SCM_WIF_WORKFLOW_SHA': SHA,
        'GITHUB_RUN_ATTEMPT': '1',
        'GITHUB_RUN_ID': '1234',
    }


def preview_env(operation='ga4_privacy_preview'):
    return {**base_env(), 'GITHUB_EVENT_NAME': 'workflow_dispatch',
            'SCM_WIF_MONITOR': operation, 'SCM_WIF_APPLY': 'false',
            'SCM_WIF_EVENT_NAME': ''}


def schedule_env(cron='17 6 * * *'):
    return {**base_env(), 'GITHUB_EVENT_NAME': 'schedule',
            'SCM_WIF_MONITOR': monitors.SCHEDULES[cron], 'SCM_WIF_SCHEDULE_CRON': cron,
            'SCM_WIF_SCHEDULES_ENABLED': 'true', 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true'}


def inspection_payload():
    return {'inspectionResult': {'indexStatusResult': {
        'coverageState': 'Submitted and indexed', 'verdict': 'PASS',
        'robotsTxtState': 'ALLOWED', 'indexingState': 'INDEXING_ALLOWED',
        'pageFetchState': 'SUCCESSFUL'}}}


class TestContext(unittest.TestCase):
    def test_each_preview_and_schedule_is_exactly_allowlisted(self):
        for operation, kind in monitors.PREVIEWS.items():
            with self.subTest(operation=operation):
                self.assertEqual(monitors.check_context(preview_env(operation)), ('preview', kind))
        for cron, kind in monitors.SCHEDULES.items():
            with self.subTest(cron=cron):
                self.assertEqual(monitors.check_context(schedule_env(cron)), ('scheduled', kind))

    def test_untrusted_context_is_rejected(self):
        bad_values = {
            'GITHUB_REPOSITORY': '../bad', 'GITHUB_REPOSITORY_ID': '0',
            'GITHUB_REPOSITORY_OWNER_ID': '0', 'GITHUB_REF': 'refs/heads/feature',
            'GITHUB_REF_PROTECTED': 'false', 'GITHUB_WORKFLOW_REF': 'wrong',
            'GITHUB_SHA': 'f' * 40, 'SCM_WIF_WORKFLOW_SHA': 'not-a-sha',
            'GITHUB_RUN_ATTEMPT': '2', 'GITHUB_EVENT_NAME': 'push',
            'SCM_WIF_APPLY': 'true', 'SCM_WIF_EVENT_NAME': 'unrelated',
            'SCM_WIF_MONITOR': 'key_event',
        }
        for key, value in bad_values.items():
            values = preview_env(); values[key] = value
            with self.subTest(key=key), self.assertRaises(monitors.MonitorError):
                monitors.check_context(values)

    def test_schedule_requires_opt_in_matching_cron_and_recipient_consent(self):
        for key, value in (('SCM_WIF_SCHEDULES_ENABLED', ''),
                           ('SCM_WIF_SCHEDULES_ENABLED', 'false'),
                           ('SCM_WIF_SCHEDULES_ENABLED', 'TRUE'),
                           ('SCM_WIF_SCHEDULE_CRON', '* * * * *'),
                           ('SCM_WIF_MONITOR', 'gsc_inspection'),
                           ('GITHUB_RUN_ATTEMPT', '2')):
            values = schedule_env(); values[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(monitors.MonitorError):
                monitors.check_context(values)
        values = schedule_env('53 11 * * 1')
        values['SCM_PRIVATE_REPORTS_OWNER_CONFIRMED'] = 'false'
        with self.assertRaises(monitors.MonitorError):
            monitors.check_context(values)
        values['SCM_PRIVATE_REPORTS_OWNER_CONFIRMED'] = ''
        self.assertEqual(monitors.check_context(values), ('scheduled', 'ga4_report'))

    def test_preflight_makes_no_read_or_delivery_and_consumes_environment_token(self):
        values = preview_env(); values['MONITOR_WIF_ACCESS_TOKEN'] = TOKEN
        output = io.StringIO()
        with contextlib.redirect_stdout(output), mock.patch.object(monitors, 'preview') as run:
            self.assertEqual(monitors.main(['--check-config'], values), 0)
        run.assert_not_called()
        self.assertNotIn('MONITOR_WIF_ACCESS_TOKEN', values)
        self.assertNotIn(TOKEN, output.getvalue())
        self.assertIn('google_requests=0', output.getvalue())

    def test_bad_preview_cannot_run_any_read_or_scheduled_action(self):
        for key, bad in (('SCM_WIF_APPLY', 'true'), ('SCM_WIF_EVENT_NAME', 'unexpected'),
                         ('GITHUB_REF_PROTECTED', 'false'), ('GITHUB_RUN_ATTEMPT', '2')):
            values = preview_env(); values[key] = bad; values['MONITOR_WIF_ACCESS_TOKEN'] = TOKEN
            out = io.StringIO()
            with self.subTest(key=key), contextlib.redirect_stderr(out), \
                    mock.patch.object(monitors, 'preview') as preview, \
                    mock.patch.object(monitors, 'privacy_schedule') as privacy:
                self.assertEqual(monitors.main([], values), 1)
            preview.assert_not_called(); privacy.assert_not_called()
            self.assertNotIn(TOKEN, out.getvalue())

    def test_scheduled_kind_cannot_be_used_as_a_manual_preview(self):
        values = preview_env('ga4_privacy')
        with self.assertRaises(monitors.MonitorError):
            monitors.check_context(values)


class TestReadOnlySources(unittest.TestCase):
    def test_privacy_reads_only_verified_exact_stream_and_validates_flags(self):
        verify = mock.Mock(return_value=STREAM)
        get = mock.Mock(return_value={'name': STREAM + '/enhancedMeasurementSettings',
                                      'formInteractionsEnabled': True,
                                      'siteSearchEnabled': False})
        result = monitors.read_ga4_privacy(TOKEN, verify=verify, get=get)
        self.assertEqual(result, {'forms': True, 'search': False, 'outbound': False})
        verify.assert_called_once_with(TOKEN, include_stream=True)
        get.assert_called_once_with('v1alpha/' + STREAM + '/enhancedMeasurementSettings', TOKEN)
        for payload in ({'name': 'wrong'},
                        {'name': STREAM + '/enhancedMeasurementSettings', 'outboundClicksEnabled': 'false'}):
            with self.subTest(payload=payload), self.assertRaises(monitors.MonitorError):
                monitors.read_ga4_privacy(TOKEN, verify=verify, get=lambda *_: payload)
        get.reset_mock()
        with self.assertRaises(monitors.MonitorError):
            monitors.read_ga4_privacy(TOKEN, verify=lambda *_a, **_k: 'properties/999/dataStreams/1', get=get)
        get.assert_not_called()

    def test_report_requires_verified_identity_and_exact_property(self):
        read = mock.Mock(return_value={'observed': []})
        self.assertEqual(monitors.read_ga4_report(TOKEN, verify=lambda _t: True, read=read), {'observed': []})
        read.assert_called_once_with(ga4.PROPERTY, TOKEN)
        read.reset_mock()
        with self.assertRaises(monitors.MonitorError):
            monitors.read_ga4_report(TOKEN, verify=lambda _t: False, read=read)
        read.assert_not_called()

    def test_report_helper_reads_only_the_preexisting_bounded_query(self):
        fetch = mock.Mock(return_value={'rows': []})
        result = reports.inspect_with_token(ga4.PROPERTY, TOKEN, fetch=fetch)
        self.assertEqual(result['observed'], [])
        prop, token, method, body = fetch.call_args.args
        self.assertEqual((prop, token, method), (ga4.PROPERTY, TOKEN, 'runReport'))
        self.assertEqual(body['limit'], '100')
        self.assertEqual(body['dateRanges'], [{'startDate': '28daysAgo', 'endDate': 'yesterday'}])
        with self.assertRaises(reports.ReportError):
            reports.inspect_with_token('https://other', TOKEN, fetch=fetch)

    def test_gsc_sitemap_requires_fixed_owner_and_only_fixed_get(self):
        request = mock.Mock(return_value={'sitemap': [{'path': monitors.MAP, 'errors': '2'}]})
        result = monitors.read_gsc_sitemap(TOKEN, verify=lambda _t: 'siteOwner', request=request)
        self.assertEqual(result['sitemap_health'], 'error')
        request.assert_called_once_with(monitors.SITEMAPS_URL, TOKEN, 'Bearer')
        self.assertIn('sc-domain%3Ascm-news.ru', monitors.SITEMAPS_URL)
        request.reset_mock()
        with self.assertRaises(monitors.MonitorError):
            monitors.read_gsc_sitemap(TOKEN, verify=lambda _t: 'siteFullUser', request=request)
        request.assert_not_called()
        for payload in ({'sitemap': 'bad'}, {'sitemap': [{'path': monitors.MAP}, {'path': monitors.MAP}]},
                        {'sitemap': [{}]}):
            with self.subTest(payload=payload), self.assertRaises(monitors.MonitorError):
                monitors.read_gsc_sitemap(TOKEN, verify=lambda _t: 'siteOwner', request=lambda *_: payload)
        self.assertEqual(monitors.read_gsc_sitemap(TOKEN, verify=lambda _t: 'siteOwner',
                                                   request=lambda *_: {})['sitemap_health'], 'missing')

    def test_inspection_preview_checks_one_fixed_url_and_partial_full_run_stops(self):
        urls = ('https://scm-news.ru/', 'https://scm-news.ru/about.html', 'https://scm-news.ru/career.html')
        call = mock.Mock(return_value=inspection_payload())
        with mock.patch.object(monitors.inspection, 'URLS', urls):
            rows, total = monitors.read_gsc_inspection(TOKEN, full=False, verify=lambda _t: 'siteOwner', call=call)
            self.assertEqual((len(rows), total), (1, 3))
            call.assert_called_once_with(TOKEN, urls[0], monitors.DOMAIN_PROPERTY)
            call.reset_mock(side_effect=True)
            call.side_effect = [inspection_payload(), RuntimeError('private response')]
            rows, total = monitors.read_gsc_inspection(TOKEN, full=True, verify=lambda _t: 'siteOwner', call=call)
            self.assertEqual((len(rows), total, call.call_count), (1, 3, 2))
            self.assertEqual(rows[0]['coverage'], 'submitted_indexed')

    def test_inspection_preview_classifies_errors_without_exposing_details(self):
        failures = (
            (urllib.error.HTTPError('https://sensitive', 401, 'private', {}, None), 'inspection_http_401'),
            (urllib.error.HTTPError('https://sensitive', 403, 'private', {}, None), 'inspection_http_403'),
            (urllib.error.HTTPError('https://sensitive', 429, 'private', {}, None), 'inspection_http_429'),
            (urllib.error.HTTPError('https://sensitive', 500, 'private', {}, None), 'inspection_request'),
            (monitors.SnapshotError('HTTP 403'), 'inspection_http_403'),
            (monitors.SnapshotError('HTTP 403: sensitive body'), 'inspection_request'),
            (urllib.error.URLError('sensitive body'), 'inspection_network'),
            (TimeoutError('sensitive body'), 'inspection_timeout'),
            (RuntimeError('sensitive body'), 'inspection_unexpected'),
        )
        for error, category in failures:
            call = mock.Mock(side_effect=error)
            with self.subTest(category=category), self.assertRaises(monitors.MonitorError) as caught:
                monitors.read_gsc_inspection(TOKEN, full=False, verify=lambda _t: 'siteOwner', call=call)
            self.assertEqual(str(caught.exception), category)
            self.assertNotIn('sensitive', str(caught.exception))
            call.assert_called_once()

    def test_cli_logs_only_allowlisted_inspection_error_categories(self):
        for message, expected in (('inspection_http_403', 'inspection_http_403'),
                                  ('arbitrary sensitive text', 'read_or_delivery_unconfirmed')):
            env = preview_env('gsc_inspection_preview')
            env['MONITOR_WIF_ACCESS_TOKEN'] = TOKEN
            output = io.StringIO()
            with self.subTest(message=message), contextlib.redirect_stderr(output), \
                    mock.patch.object(monitors, 'preview', side_effect=monitors.MonitorError(message)):
                self.assertEqual(monitors.main([], env), 1)
            self.assertIn(expected, output.getvalue())
            self.assertNotIn('sensitive', output.getvalue())
            self.assertNotIn(TOKEN, output.getvalue())

    def test_inspection_reserves_time_for_partial_delivery(self):
        urls = ('https://scm-news.ru/', 'https://scm-news.ru/about.html')
        clock = iter((0, 1, monitors.INSPECTION_MAX_SECONDS + 1))
        call = mock.Mock(return_value=inspection_payload())
        with mock.patch.object(monitors.inspection, 'URLS', urls):
            rows, total = monitors.read_gsc_inspection(TOKEN, full=True, verify=lambda _t: 'siteOwner',
                                                        call=call, clock=lambda: next(clock))
        self.assertEqual((len(rows), total, call.call_count), (1, 2, 1))

    def test_inspection_rejects_untrusted_url_sets_and_permission(self):
        for urls in ((), ('https://example.org/',), ('https://scm-news.ru/?q=x',),
                     ('https://scm-news.ru/a', 'https://scm-news.ru/a')):
            with self.subTest(urls=urls), mock.patch.object(monitors.inspection, 'URLS', urls), \
                    self.assertRaises(monitors.MonitorError):
                monitors.read_gsc_inspection(TOKEN, full=False, verify=lambda _t: 'siteOwner', call=mock.Mock())
        call = mock.Mock()
        with self.assertRaises(monitors.MonitorError):
            monitors.read_gsc_inspection(TOKEN, full=True, verify=lambda _t: 'siteFullUser', call=call)
        call.assert_not_called()

    def test_demand_preview_checks_approved_chat_before_any_google_read(self):
        calls = []
        def preflight():
            calls.append('preflight')
        def verify(token):
            self.assertEqual(token, TOKEN)
            calls.append('verify')
            return 'siteOwner'
        def fetch(token, prop, *, row_limit):
            self.assertEqual((token, prop, row_limit), (TOKEN, monitors.DOMAIN_PROPERTY, 1))
            calls.append('fetch')
            return [('private-phrase', 5)], {'private': 'metadata'}
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertIsNone(monitors.read_gsc_demand_preview(TOKEN, preflight=preflight,
                                                                verify=verify, fetch=fetch))
        self.assertEqual(calls, ['preflight', 'verify', 'fetch'])
        self.assertNotIn('private', out.getvalue()); self.assertNotIn(TOKEN, out.getvalue())

    def test_demand_preview_integration_discards_private_query_and_performs_no_delivery(self):
        calls = []
        def request(url, token, scheme, body=None):
            self.assertEqual((token, scheme), (TOKEN, 'Bearer'))
            if url == monitors.gsc.URL:
                self.assertIsNone(body)
                calls.append('property')
                return {'siteUrl': monitors.DOMAIN_PROPERTY, 'permissionLevel': 'siteOwner'}
            self.assertEqual(url, monitors.google_queries.query_url(monitors.DOMAIN_PROPERTY))
            self.assertEqual(body['rowLimit'], 1)
            calls.append('query')
            return {'rows': [{'keys': ['private-phrase'], 'impressions': 7}]}
        reader = monitors.read_gsc_demand_preview
        def run(token):
            return reader(token, preflight=lambda: calls.append('preflight'),
                          verify=lambda t: monitors.gsc.verify(t, request=request),
                          fetch=lambda t, p, row_limit: monitors.google_queries.fetch_with_token(
                              t, p, row_limit=row_limit, request=request))
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output), \
                mock.patch.object(monitors, 'read_gsc_demand_preview', side_effect=run), \
                mock.patch.object(monitors.google_queries, 'write') as write_csv, \
                mock.patch.object(monitors.google_queries.demand_exports, 'write') as write_json, \
                mock.patch.object(monitors.telegram_report, 'send') as send, \
                mock.patch.object(monitors.telegram_report, 'send_document') as send_document:
            monitors.preview('gsc_demand', TOKEN)
        self.assertEqual(calls, ['preflight', 'property', 'query'])
        write_csv.assert_not_called(); write_json.assert_not_called()
        send.assert_not_called(); send_document.assert_not_called()
        self.assertNotIn('private-phrase', output.getvalue()); self.assertNotIn(TOKEN, output.getvalue())
        self.assertIn('max_query_rows=1; report_data_saved=false', output.getvalue())

    def test_demand_preview_fails_closed_before_query_for_unapproved_chat_or_wrong_identity(self):
        verify, fetch = mock.Mock(return_value='siteOwner'), mock.Mock()
        with self.assertRaises(RuntimeError):
            monitors.read_gsc_demand_preview(TOKEN, preflight=mock.Mock(side_effect=RuntimeError('private')),
                                             verify=verify, fetch=fetch)
        verify.assert_not_called(); fetch.assert_not_called()
        with self.assertRaises(monitors.MonitorError):
            monitors.read_gsc_demand_preview(TOKEN, preflight=lambda: None,
                                             verify=lambda _t: 'siteFullUser', fetch=fetch)
        fetch.assert_not_called()
        with self.assertRaises(monitors.MonitorError):
            monitors.read_gsc_demand_preview('bad', preflight=lambda: None, verify=verify, fetch=fetch)
        verify.assert_not_called(); fetch.assert_not_called()

    def test_demand_preview_cli_masks_failures_and_never_delivers(self):
        values = preview_env('gsc_demand_preview')
        values['MONITOR_WIF_ACCESS_TOKEN'] = TOKEN
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output), \
                mock.patch.object(monitors, 'read_gsc_demand_preview',
                                  side_effect=RuntimeError('private-phrase ' + TOKEN)), \
                mock.patch.object(monitors.telegram_report, 'send') as send, \
                mock.patch.object(monitors.telegram_report, 'send_document') as send_document:
            self.assertEqual(monitors.main([], values), 1)
        send.assert_not_called(); send_document.assert_not_called()
        self.assertNotIn('private-phrase', output.getvalue()); self.assertNotIn(TOKEN, output.getvalue())
        self.assertNotIn('MONITOR_WIF_ACCESS_TOKEN', values)

    def test_engine_google_uses_only_verified_read_token_and_masks_unavailable_data(self):
        snapshot = mock.Mock(return_value={'status': 'ok', 'clicks_last_month': 98765})
        verify = mock.Mock(return_value='siteOwner')
        self.assertEqual(monitors.read_engine_google(TOKEN, verify=verify, snapshot=snapshot)['status'], 'ok')
        verify.assert_called_once_with(TOKEN)
        self.assertEqual(snapshot.call_args.args, ((TOKEN,),))
        self.assertEqual(snapshot.call_args.kwargs['refresh'](TOKEN), TOKEN)
        snapshot.reset_mock()
        with self.assertRaises(monitors.MonitorError):
            monitors.read_engine_google(TOKEN, verify=lambda _t: 'siteFullUser', snapshot=snapshot)
        snapshot.assert_not_called()
        with self.assertRaises(monitors.MonitorError):
            monitors.read_engine_google('bad', verify=verify, snapshot=snapshot)
        snapshot.assert_not_called()
        with self.assertRaises(monitors.MonitorError):
            monitors.read_engine_google(TOKEN, verify=lambda _t: 'siteOwner',
                                        snapshot=lambda *_a, **_k: {'status': 'error', 'error': 'PRIVATE'})

    def test_engine_google_wif_adapter_reuses_real_snapshot_without_full_inspection(self):
        from datetime import date
        calls = []
        def request(url, token, scheme, body=None):
            self.assertEqual((token, scheme), (TOKEN, 'Bearer'))
            calls.append((url, body))
            if url.endswith('/sitemaps'):
                return {'sitemap': [{'path': monitors.SITE + 'sitemap.xml', 'errors': '0'}]}
            if url.endswith('/searchAnalytics/query'):
                return {'rows': [{'clicks': 12, 'impressions': 34}]}
            return {'siteUrl': monitors.DOMAIN_PROPERTY}
        def snapshot(credentials, *, refresh):
            return monitors.engine_snapshot.google_snapshot(credentials, request=request, refresh=refresh,
                                                            today=date(2027, 1, 2))
        result = monitors.read_engine_google(TOKEN, verify=lambda _t: 'siteOwner', snapshot=snapshot)
        self.assertEqual((result['clicks_last_month'], result['impressions_last_month']), (12, 34))
        self.assertEqual((result['period_start'], result['period_end']), ('2026-12-01', '2026-12-31'))
        self.assertEqual(len(calls), 3)
        self.assertEqual(sum(body is not None for _, body in calls), 1)
        self.assertTrue(all('urlInspection' not in url for url, _ in calls))

    def test_preview_never_sends_or_updates_issues_and_logs_no_data(self):
        cases = (('ga4_privacy', 'read_ga4_privacy', {'forms': True, 'search': False, 'outbound': False}),
                 ('ga4_report', 'read_ga4_report', {'observed': ['private-event']}),
                 ('gsc_monitor', 'read_gsc_sitemap', {'sitemap_health': 'healthy'}),
                 ('gsc_inspection', 'read_gsc_inspection', ([{'url': 'private-url'}], 51)),
                 ('gsc_demand', 'read_gsc_demand_preview', None),
                 ('engine_snapshot', 'read_engine_google', {'status': 'ok', 'metric': 'private-value'}))
        for kind, func, result in cases:
            out = io.StringIO()
            with self.subTest(kind=kind), contextlib.redirect_stdout(out), \
                    mock.patch.object(monitors, func, return_value=result), \
                    mock.patch.object(monitors, 'privacy_schedule') as issues, \
                    mock.patch.object(monitors.telegram_report, 'send_sensitive_text') as send:
                monitors.preview(kind, TOKEN)
            issues.assert_not_called(); send.assert_not_called()
            self.assertIn('google_writes=0; indexing_requests=0', out.getvalue())
            self.assertIn('issue_writes=0; telegram_writes=0', out.getvalue())
            self.assertNotIn('private-', out.getvalue()); self.assertNotIn(TOKEN, out.getvalue())
            if kind == 'ga4_privacy':
                self.assertIn('forms=enabled; search=disabled; outbound=disabled', out.getvalue())
            if kind == 'gsc_monitor':
                self.assertIn('sitemap_health=healthy', out.getvalue())

    def test_preview_refuses_unexpected_output_instead_of_logging_it(self):
        for kind, method, value in (
                ('ga4_privacy', 'read_ga4_privacy', {'forms': 'sensitive', 'search': True, 'outbound': False}),
                ('gsc_monitor', 'read_gsc_sitemap', {'sitemap_health': 'sensitive'})):
            out = io.StringIO()
            with self.subTest(kind=kind), contextlib.redirect_stdout(out), \
                    mock.patch.object(monitors, method, return_value=value), \
                    self.assertRaises(monitors.MonitorError):
                monitors.preview(kind, TOKEN)
            self.assertNotIn('sensitive', out.getvalue())


class TestScheduledDelivery(unittest.TestCase):
    def test_privacy_reads_once_and_unknown_never_closes_an_issue(self):
        calls = []
        def monitor(_creds, _repo, _run, _token, *, read):
            try:
                data = read(None)
                status = 'failure' if data['forms'] else 'success'
            except Exception:
                status = 'failure'
            calls.append(status)
            return status, 'already_open' if status == 'failure' else 'closed'
        reader = mock.Mock(return_value={'forms': False, 'search': False, 'outbound': False})
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(monitors.privacy_schedule(TOKEN, REPO, '1234', 'gh-token',
                                                        read=reader, forms=monitor, search=monitor), 0)
        reader.assert_called_once_with(TOKEN); self.assertEqual(calls, ['success', 'success'])
        calls.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(monitors.privacy_schedule(TOKEN, REPO, '1234', 'gh-token',
                                                        read=mock.Mock(side_effect=ValueError('private')),
                                                        forms=monitor, search=monitor), 1)
        self.assertEqual(calls, ['failure', 'failure'])

    def test_one_issue_failure_does_not_suppress_the_other_alert(self):
        second = mock.Mock(return_value=('success', 'clear'))
        with contextlib.redirect_stdout(io.StringIO()):
            result = monitors.privacy_schedule(TOKEN, REPO, '1234', 'gh-token',
                read=lambda _: {'forms': False, 'search': False, 'outbound': False},
                forms=mock.Mock(side_effect=ValueError('private')), search=second)
        self.assertEqual(result, 1); second.assert_called_once()

    def test_weekly_preflights_before_read_and_sends_once_without_logging_report(self):
        order = []
        report = {'observed': [reports.GOALS[0]], 'page_view_observed': False,
                  'thresholded': False, 'sampled': False}
        def preflight(): order.append('preflight'); return 'bot', 'chat'
        def read(_token): order.append('read'); return report
        def send(text, bot, chat): order.append('send'); self.assertEqual((bot, chat), ('bot', 'chat')); self.assertIn(reports.GOALS[0], text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(monitors.report_schedule(TOKEN, read=read, preflight=preflight, send=send), 0)
        self.assertEqual(order, ['preflight', 'read', 'send'])
        self.assertNotIn(reports.GOALS[0], out.getvalue()); self.assertNotIn(TOKEN, out.getvalue())

    def test_failed_preflight_never_collects_or_delivers(self):
        read = mock.Mock(); send = mock.Mock()
        with self.assertRaises(ValueError):
            monitors.report_schedule(TOKEN, read=read, preflight=mock.Mock(side_effect=ValueError()), send=send)
        read.assert_not_called(); send.assert_not_called()

    def test_unavailable_report_delivers_one_generic_failure_without_private_error(self):
        send = mock.Mock(); out = io.StringIO()
        with contextlib.redirect_stderr(out):
            status = monitors.report_schedule(TOKEN, read=mock.Mock(side_effect=ValueError('PRIVATE')),
                                               preflight=lambda: ('bot', 'chat'), send=send)
        self.assertEqual(status, 1); send.assert_called_once()
        self.assertNotIn('PRIVATE', send.call_args.args[0] + out.getvalue())
        self.assertIn('private_notice_confirmed', out.getvalue())

    def test_gsc_monitor_preflights_then_sends_only_domain_sitemap_status(self):
        order = []
        def preflight(): order.append('preflight'); return 'bot', 'chat'
        def read(_token): order.append('read'); return {'status': 'connected', 'sitemap_health': 'missing'}
        def send(text, _bot, _chat): order.append('send'); self.assertIn('доменного ресурса', text)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(monitors.gsc_monitor_schedule(TOKEN, read=read, preflight=preflight, send=send), 0)
        self.assertEqual(order, ['preflight', 'read', 'send'])

    def test_engine_snapshot_preflights_then_sends_both_sources_once_without_logging(self):
        calls = []
        def preflight():
            calls.append('preflight'); return 'bot', 'chat'
        def yandex(token):
            self.assertEqual(token, 'yandex-token'); calls.append('yandex')
            return {'status': 'ok', 'recrawl_quota_remaining': 987654, 'diagnostics': {}}
        def google(token):
            self.assertEqual(token, TOKEN); calls.append('google')
            return {'status': 'ok', 'clicks_last_month': 123456, 'impressions_last_month': 123457}
        def send(text, bot, chat):
            calls.append('send'); self.assertEqual((bot, chat), ('bot', 'chat'))
            self.assertIn('987654', text); self.assertIn('123456', text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            status = monitors.engine_schedule(TOKEN, 'yandex-token', google_read=google,
                                              yandex_read=yandex, preflight=preflight, send=send)
        self.assertEqual(status, 0)
        self.assertEqual(calls, ['preflight', 'yandex', 'google', 'send'])
        self.assertIn('private_delivery_confirmed; no_search_writes', out.getvalue())
        self.assertNotIn('987654', out.getvalue()); self.assertNotIn('123456', out.getvalue())
        self.assertNotIn(TOKEN, out.getvalue())

    def test_engine_snapshot_keeps_partial_source_and_fails_without_leaking_exception(self):
        google_ok = mock.Mock(return_value={'status': 'ok', 'clicks_last_month': 123456,
                                            'impressions_last_month': 123457})
        yandex_ok = mock.Mock(return_value={'status': 'ok', 'recrawl_quota_remaining': 987654})
        for failed in ('google', 'yandex'):
            send = mock.Mock(); out = io.StringIO()
            bad = mock.Mock(side_effect=RuntimeError('PRIVATE-TOKEN'))
            with self.subTest(failed=failed), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                status = monitors.engine_schedule(TOKEN, 'yandex-token',
                    google_read=bad if failed == 'google' else google_ok,
                    yandex_read=bad if failed == 'yandex' else yandex_ok,
                    preflight=lambda: ('bot', 'chat'), send=send)
            self.assertEqual(status, 1); send.assert_called_once()
            text = send.call_args.args[0]
            self.assertIn('987654' if failed == 'google' else '123456', text)
            self.assertIn('источник недоступен', text)
            self.assertIn('partial_private_report; source_unavailable', out.getvalue())
            self.assertNotIn('PRIVATE-TOKEN', text + out.getvalue())

    def test_engine_snapshot_keeps_yandex_when_wif_auth_did_not_issue_a_token(self):
        send = mock.Mock(); out = io.StringIO()
        with contextlib.redirect_stderr(out):
            result = monitors.engine_schedule('', 'ytoken',
                yandex_read=lambda _: {'status': 'ok', 'recrawl_quota_remaining': 987654},
                preflight=lambda: ('bot', 'chat'), send=send)
        self.assertEqual(result, 1); send.assert_called_once()
        self.assertIn('987654', send.call_args.args[0])
        self.assertIn('Google: error', send.call_args.args[0])
        self.assertIn('partial_private_report', out.getvalue())

    def test_engine_snapshot_preflight_failure_or_unconfirmed_send_never_retries(self):
        google = mock.Mock(); yandex = mock.Mock(); send = mock.Mock()
        with self.assertRaises(ValueError):
            monitors.engine_schedule(TOKEN, 'ytoken', google_read=google, yandex_read=yandex,
                preflight=mock.Mock(side_effect=ValueError('private')), send=send)
        google.assert_not_called(); yandex.assert_not_called(); send.assert_not_called()
        send.side_effect = TimeoutError('private')
        with self.assertRaises(TimeoutError):
            monitors.engine_schedule(TOKEN, 'ytoken', google_read=lambda _: {'status': 'ok'},
                yandex_read=lambda _: {'status': 'ok'}, preflight=lambda: ('bot', 'chat'), send=send)
        send.assert_called_once()

    def test_engine_schedule_dispatch_removes_tokens_even_on_invalid_context(self):
        values = schedule_env('40 6 * * *')
        values.update({'MONITOR_WIF_ACCESS_TOKEN': TOKEN, 'SCM_WM_YANDEX_ACCESS_TOKEN': 'yandex-token'})
        with mock.patch.object(monitors, 'engine_schedule', return_value=0) as run:
            self.assertEqual(monitors.main([], values), 0)
        run.assert_called_once_with(TOKEN, 'yandex-token')
        self.assertNotIn('MONITOR_WIF_ACCESS_TOKEN', values)
        self.assertNotIn('SCM_WM_YANDEX_ACCESS_TOKEN', values)
        values = schedule_env('40 6 * * *')
        values.update({'MONITOR_WIF_ACCESS_TOKEN': TOKEN, 'SCM_WM_YANDEX_ACCESS_TOKEN': 'yandex-token',
                       'GITHUB_RUN_ATTEMPT': '2'})
        with mock.patch.object(monitors, 'engine_schedule') as run, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(monitors.main([], values), 1)
        run.assert_not_called()
        self.assertNotIn('MONITOR_WIF_ACCESS_TOKEN', values)
        self.assertNotIn('SCM_WM_YANDEX_ACCESS_TOKEN', values)

    def test_old_full_inspection_schedule_is_rejected_before_any_read_or_send(self):
        values = schedule_env()
        values.update({'SCM_WIF_MONITOR': 'gsc_inspection',
                       'SCM_WIF_SCHEDULE_CRON': '13 9 * * 2',
                       'MONITOR_WIF_ACCESS_TOKEN': TOKEN})
        with mock.patch.object(monitors, 'read_gsc_inspection') as read, \
                mock.patch.object(monitors.telegram_report, 'send_sensitive_text') as send, \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(monitors.main([], values), 1)
        read.assert_not_called()
        send.assert_not_called()
        self.assertNotIn('MONITOR_WIF_ACCESS_TOKEN', values)

    def test_main_masks_errors_and_never_retries_a_delivery(self):
        values = schedule_env('53 11 * * 1')
        values['MONITOR_WIF_ACCESS_TOKEN'] = TOKEN
        delivery = mock.Mock(side_effect=RuntimeError('PRIVATE ' + TOKEN)); out = io.StringIO()
        with mock.patch.object(monitors, 'report_schedule', delivery), contextlib.redirect_stderr(out):
            self.assertEqual(monitors.main([], values), 1)
        delivery.assert_called_once_with(TOKEN)
        self.assertNotIn('PRIVATE', out.getvalue()); self.assertNotIn(TOKEN, out.getvalue())
        self.assertNotIn('MONITOR_WIF_ACCESS_TOKEN', values)


class TestWorkflow(unittest.TestCase):
    @staticmethod
    def job(workflow, name):
        marker = '\n  ' + name + ':\n'
        section = workflow.split(marker, 1)[1]
        import re
        return re.split(r'\n  [a-z][a-z0-9_]*:\n', section, maxsplit=1)[0]

    def test_preview_jobs_are_manual_read_only_and_have_no_delivery_secrets(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-wif.yml').read_text()
        for name, scope in (('ga4_monitor_preview', 'analytics.readonly'),
                            ('gsc_monitor_preview', 'webmasters.readonly')):
            job = self.job(workflow, name)
            with self.subTest(job=name):
                self.assertIn("github.event_name == 'workflow_dispatch'", job)
                self.assertIn('access_token_scopes: https://www.googleapis.com/auth/' + scope, job)
                self.assertNotIn('analytics.edit', job); self.assertNotIn('issues: write', job)
                self.assertNotIn('${{ secrets.', job); self.assertNotIn('TELEGRAM', job)
                self.assertLess(job.index('--check-config'), job.index('id: auth'))
                self.assertIn('persist-credentials: false', job)
                self.assertIn('create_credentials_file: false', job)

    def test_demand_preview_is_separate_from_the_manual_legacy_and_scheduled_report(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-wif.yml').read_text()
        self.assertIn('          - gsc_demand_preview', workflow)
        job = self.job(workflow, 'gsc_demand_preview')
        for required in ("github.event_name == 'workflow_dispatch'", 'github.run_attempt == 1',
                         "github.ref == 'refs/heads/main'", "github.repository_id == '1102759388'",
                         "github.repository_owner_id == '243865161'", "inputs.operation == 'gsc_demand_preview'",
                         'access_token_scopes: https://www.googleapis.com/auth/webmasters.readonly',
                         'SCM_DEMAND_REPORTS_OWNER_CONFIRMED', 'TELEGRAM_REPORT_BOT_TOKEN',
                         'TELEGRAM_REPORT_CHAT_ID', 'persist-credentials: false',
                         'create_credentials_file: false', 'export_environment_variables: false'):
            self.assertIn(required, job)
        self.assertLess(job.index('--check-config'), job.index('id: auth'))
        for forbidden in ('issues: write', 'actions: write', 'analytics.edit', 'upload-artifact',
                          'send_document', 'send_sensitive_text'):
            self.assertNotIn(forbidden, job)
        self.assertNotIn('gsc_demand', monitors.SCHEDULES.values())
        weekly = (ROOT / '.github/workflows/weekly-demand.yml').read_text()
        self.assertIn("- cron: '0 0 * * 0'", workflow)
        self.assertNotIn("- cron:", weekly)
        self.assertNotIn('gsc_demand_preview', weekly)

    def test_existing_scheduled_jobs_are_opt_in_scoped_and_run_preflight_first(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-wif.yml').read_text()
        self.assertEqual(workflow.count('    - cron:'), 5)
        entries = (('scheduled_ga4_privacy', '17 6 * * *', 'analytics.readonly'),
                   ('scheduled_ga4_report', '53 11 * * 1', 'analytics.readonly'),
                   ('scheduled_gsc_monitor', '29 10 * * *', 'webmasters.readonly'),
                   ('scheduled_engine_snapshot', '40 6 * * *', 'webmasters.readonly'))
        for name, cron, scope in entries:
            job = self.job(workflow, name)
            with self.subTest(job=name):
                self.assertIn("github.event_name == 'schedule'", job)
                self.assertIn("github.event.schedule == '" + cron + "'", job)
                self.assertIn("vars.SCM_WIF_SCHEDULES_ENABLED == 'true'", job)
                self.assertNotIn('&& false', job)
                self.assertIn("github.ref == 'refs/heads/main'", job)
                self.assertIn("github.repository_id == '1102759388'", job)
                self.assertIn("github.repository_owner_id == '243865161'", job)
                self.assertIn('access_token_scopes: https://www.googleapis.com/auth/' + scope, job)
                self.assertNotIn('analytics.edit', job)
                self.assertLess(job.index('--check-config'), job.index('id: auth'))
                self.assertIn("steps.guard.outcome == 'success'", job)
                self.assertIn('persist-credentials: false', job)
                self.assertIn('create_credentials_file: false', job)
                self.assertIn('export_environment_variables: false', job)
                if name == 'scheduled_ga4_privacy':
                    self.assertIn('issues: write', job); self.assertNotIn('TELEGRAM', job)
                else:
                    self.assertNotIn('issues: write', job)
                    self.assertIn('TELEGRAM_REPORT_BOT_TOKEN', job)
                    self.assertIn('SCM_PRIVATE_REPORTS_OWNER_CONFIRMED', job)
        engine = self.job(workflow, 'scheduled_engine_snapshot')
        self.assertIn('group: engine-snapshot', engine)
        self.assertIn('continue-on-error: true', engine)
        self.assertIn('SCM_WM_YANDEX_ACCESS_TOKEN', engine)
        self.assertIn('always() && !cancelled()', engine)
        self.assertIn('engine_gsc_preview', self.job(workflow, 'gsc_monitor_preview'))
        self.assertNotIn('scheduled_gsc_inspection:', workflow)
        self.assertNotIn("- cron: '13 9 * * 2'", workflow)
        self.assertNotIn('gsc_inspection', monitors.SCHEDULES.values())

    def test_full_inspection_is_manual_only_and_requires_confirmation(self):
        workflow = (ROOT / '.github/workflows/webmaster-google-full-inspection.yml').read_text()
        self.assertIn('workflow_dispatch:', workflow)
        self.assertNotIn('schedule:', workflow)
        self.assertIn("inputs.confirmation == 'SEND_FULL_REPORT'", workflow)
        self.assertIn('SCM_FULL_GSC_REPORT_CONFIRMATION: ${{ inputs.confirmation }}', workflow)
        self.assertIn('group: google-full-url-inspection', workflow)

    def test_legacy_schedule_gate_is_complementary_and_manual_runs_remain_available(self):
        entries = (('analytics-ga4-form-privacy-monitor.yml', '17 6 * * *', 'analytics-ga4-configuration'),
                   ('analytics-ga4-reports-monitor.yml', '53 11 * * 1', 'analytics-ga4-reports-monitor'),
                   ('webmaster-google-monitor.yml', '29 10 * * *', 'daily-google-webmaster-monitor'),
                   ('engine-snapshot.yml', '40 6 * * *', 'engine-snapshot'))
        expected = "(github.event_name != 'schedule' || vars.SCM_WIF_SCHEDULES_ENABLED == '')"
        for filename, cron, group in entries:
            text = (ROOT / '.github/workflows' / filename).read_text()
            with self.subTest(file=filename):
                self.assertEqual(text.count(expected), 1)
                self.assertEqual(text.count('SCM_WIF_SCHEDULES_ENABLED'), 3 if filename == 'engine-snapshot.yml' else 1)
                self.assertIn('workflow_dispatch:', text)
                self.assertIn("- cron: '" + cron + "'", text)
                self.assertIn('group: ' + group, text)
                self.assertIn('cancel-in-progress: false', text)
        # Stable values select one backend, or pause both; manual legacy jobs
        # remain possible. GitHub compares these string values case-insensitively.
        for value, expected_old, expected_wif in (('', True, False), ('true', False, True),
                                                   ('false', False, False), ('other', False, False)):
            old = value.lower() == ''
            wif = value.lower() == 'true'
            self.assertEqual((old, wif), (expected_old, expected_wif))
            self.assertFalse(old and wif)

    def test_manual_schedule_status_has_no_external_calls_and_never_prints_raw_variable(self):
        workflow = (ROOT / '.github/workflows/analytics-ga4-wif.yml').read_text()
        job = self.job(workflow, 'schedule_status')
        self.assertIn("github.event_name == 'workflow_dispatch'", job)
        self.assertIn("inputs.operation == 'schedule_status'", job)
        self.assertIn('permissions: {}', job)
        self.assertNotIn('id-token:', job); self.assertNotIn('issues:', job)
        self.assertNotIn('${{ secrets.', job); self.assertNotIn('uses:', job)
        self.assertIn('provider_and_delivery_not_checked', job)
        script = textwrap.dedent(job.split('        run: |\n', 1)[1])
        for value, mode in (('', 'legacy_selected'), ('true', 'wif_selected'),
                            ('false', 'paused'), ('SENSITIVE-$(printf hacked)', 'invalid_value')):
            env = {**os.environ, 'SWITCH_VALUE': value, 'STATUS_APPLY': 'false', 'STATUS_EVENT_NAME': ''}
            result = subprocess.run(['bash', '-c', script], env=env, text=True, capture_output=True, check=False)
            with self.subTest(value=value):
                self.assertEqual(result.returncode, 0)
                self.assertIn('mode=' + mode, result.stdout)
                self.assertIn('external_requests=0', result.stdout)
                self.assertNotIn('SENSITIVE', result.stdout)
                self.assertNotIn('hacked', result.stdout)
        for apply, event in (('true', ''), ('false', 'unexpected')):
            env = {**os.environ, 'SWITCH_VALUE': 'true', 'STATUS_APPLY': apply, 'STATUS_EVENT_NAME': event}
            result = subprocess.run(['bash', '-c', script], env=env, text=True, capture_output=True, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('invalid_inputs', result.stdout)
            self.assertNotIn('mode=', result.stdout)


if __name__ == '__main__':
    unittest.main()
