#!/usr/bin/env python3
"""Isolated synthetic delivery checks using the protected WIF identity.

The read-only mode can reconcile a previously sent event without sending it
again. Each write-capable test has its own fixed non-key event name.
"""
import os
import sys
import time

import analytics_ga4_diagnostic as admin
import analytics_ga4_reports_diagnostic as reports
import analytics_ga4_wif_read as identity

EVENT = 'scm_delivery_test'
STANDARD_EVENT = 'scm_delivery_standard_test'
EVENTS = {'ga4_delivery_test': EVENT, 'ga4_standard_delivery_test': STANDARD_EVENT}


class DeliveryError(Exception):
    pass


def check_context(env):
    identity.check_config(env)
    operation, apply = env.get('SCM_GA4_OPERATION'), env.get('SCM_GA4_APPLY')
    valid_mode = ((operation in EVENTS and apply == 'true') or
                  (operation == 'ga4_delivery_check' and apply == 'false'))
    if (env.get('GITHUB_RUN_ATTEMPT') != '1' or not valid_mode
            or env.get('SCM_GA4_EVENT_NAME', '') != ''
            or env.get('GITHUB_SHA') != env.get('GITHUB_WORKFLOW_SHA')):
        raise DeliveryError('invalid_context')


def status(token, *, event=EVENT, verify=identity.verify, list_pages=admin.pages, fetch=reports.request):
    if event not in EVENTS.values() or verify(token) is not True:
        raise DeliveryError('identity_or_event')
    configured = list_pages(identity.PROPERTY + '/keyEvents', 'keyEvents', token)
    if (not isinstance(configured, list)
            or any(not isinstance(x, dict) or not isinstance(x.get('eventName'), str) for x in configured)
            or any(x['eventName'] == event for x in configured)):
        raise DeliveryError('test_event_must_not_be_a_key_event')
    body = {'dimensions': [{'name': 'eventName'}], 'metrics': [{'name': 'eventCount'}],
            'dimensionFilter': {'filter': {'fieldName': 'eventName',
                'stringFilter': {'matchType': 'EXACT', 'value': event}}}, 'limit': '2'}
    result = fetch(identity.PROPERTY, token, 'runRealtimeReport', body)
    rows = result.get('rows', []) if isinstance(result, dict) else None
    if not isinstance(rows, list) or len(rows) > 1:
        raise DeliveryError('invalid_report')
    if not rows:
        return False
    row = rows[0]
    if not isinstance(row, dict):
        raise DeliveryError('invalid_report')
    dims, vals = row.get('dimensionValues'), row.get('metricValues')
    if (not isinstance(dims, list) or len(dims) != 1 or not isinstance(dims[0], dict)
            or dims[0].get('value') != event or not isinstance(vals, list) or len(vals) != 1
            or not isinstance(vals[0], dict)):
        raise DeliveryError('invalid_report')
    value = vals[0].get('value')
    if not isinstance(value, str) or not value.isascii() or not value.isdigit() or len(value) > 20:
        raise DeliveryError('invalid_report')
    return int(value) > 0


def main():
    token = os.environ.pop('GA4_WIF_ACCESS_TOKEN', '')
    try:
        check_context(os.environ)
        operation = os.environ['SCM_GA4_OPERATION']
        if operation == 'ga4_delivery_check' and sys.argv[1:] == ['read']:
            debug_seen = status(token, event=EVENT)
            standard_seen = status(token, event=STANDARD_EVENT)
            print('::notice title=GA4 delivery readback::debug_in_realtime=' + str(debug_seen).lower()
                  + '; standard_in_realtime=' + str(standard_seen).lower()
                  + '; no_event_sent; missing_is_inconclusive')
            return 0
        if operation not in EVENTS:
            raise DeliveryError('invalid_mode')
        event = EVENTS[operation]
        if sys.argv[1:] == ['before']:
            if status(token, event=event):
                print('::warning title=GA4 delivery::test_already_in_realtime; no_test_sent')
                return 1
            print('::notice title=GA4 delivery::baseline_absent; no_test_sent')
            return 0
        if sys.argv[1:] == ['after']:
            for attempt in range(10):
                if status(token, event=event):
                    print('::notice title=GA4 delivery::synthetic_event_observed_in_realtime; not_a_key_event; actual_goal_delivery_not_proven')
                    return 0
                if attempt < 9:
                    time.sleep(20)
            print('::error title=GA4 delivery::synthetic_event_not_observed; outcome_inconclusive; do_not_retry_blindly', file=sys.stderr)
            return 1
        raise DeliveryError('invalid_mode')
    except Exception:
        print('::error title=GA4 delivery::identity_or_report_failed; outcome_unconfirmed; do_not_retry_blindly', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
