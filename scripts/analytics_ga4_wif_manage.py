#!/usr/bin/env python3
"""Explicit, bounded GA4 operations using the dedicated WIF access token.

No configuration write is performed by the default check or by a plan.  An
apply run only changes the requested, allowlisted item, without automatic
write retries.  Private report rows, tokens and API response bodies are never
printed. Cloud-side OIDC restrictions are required; applying an operation
also requires sufficient GA4 editing permissions. This script does not change
or determine the service account's Administrator role.
"""
import os
import sys

import analytics_ga4_configure as configure
import analytics_ga4_diagnostic as diagnostic
import analytics_ga4_disable_form_measurement as forms
import analytics_ga4_disable_search_outbound as search
import analytics_ga4_privacy_inventory as privacy
import analytics_ga4_reports_diagnostic as reports
import analytics_ga4_wif_read as identity

OPERATIONS = ('check', 'key_event', 'disable_forms', 'disable_search_outbound')
WRITE_OPERATIONS = frozenset(OPERATIONS[1:])
# A previous write for this event had an uncertain outcome. A missing list
# result alone is not enough to authorize another POST without reconciliation.
UNCERTAIN_EVENTS = frozenset({'interest_book'})
REPORT_BODY = {
    'dateRanges': [{'startDate': '28daysAgo', 'endDate': 'yesterday'}],
    'metrics': [{'name': 'activeUsers'}],
    'limit': '1',
}


class OperationError(Exception):
    """Fixed error category; never contains private data."""


def _identify(token):
    stream = identity.verify(token, include_stream=True)
    if not isinstance(stream, str) or not identity.STREAM_NAME.fullmatch(stream):
        raise OperationError('identity_mismatch')
    return {
        'property': identity.PROPERTY,
        'stream': stream,
        'token': token,
        'can_edit': True,
        'domain_matches': True,
    }


def check_report(token, *, fetch=reports.request):
    # Data API reports are POST requests, but they do not modify GA4 settings.
    data = fetch(identity.PROPERTY, token, 'runReport', REPORT_BODY)
    if not isinstance(data, dict):
        raise OperationError('invalid_report_response')
    headers, rows = data.get('metricHeaders'), data.get('rows', [])
    if (not isinstance(headers, list) or len(headers) != 1 or not isinstance(headers[0], dict)
            or headers[0].get('name') != 'activeUsers' or headers[0].get('type') != 'TYPE_INTEGER'
            or data.get('dimensionHeaders', []) != [] or not isinstance(rows, list) or len(rows) > 1
            or ('kind' in data and data['kind'] != 'analyticsData#runReport')):
        raise OperationError('invalid_report_response')
    count = data.get('rowCount', len(rows))
    if type(count) is not int or count < len(rows):
        raise OperationError('invalid_report_response')
    for row in rows:
        if not isinstance(row, dict) or row.get('dimensionValues', []) != []:
            raise OperationError('invalid_report_response')
        values = row.get('metricValues')
        if not isinstance(values, list) or len(values) != 1 or not isinstance(values[0], dict):
            raise OperationError('invalid_report_response')
        value = values[0].get('value')
        if not isinstance(value, str) or not value.isascii() or not value.isdigit() or len(value) > 20:
            raise OperationError('invalid_report_response')
    # Zero rows is valid; neither counts nor rows are printed.
    return True


def _key_event_names(token, *, pages=diagnostic.pages):
    rows = pages(identity.PROPERTY + '/keyEvents', 'keyEvents', token)
    names = []
    for row in rows:
        name = row.get('eventName')
        if not isinstance(name, str) or not name or len(name) > 128:
            raise OperationError('invalid_event_response')
        names.append(name)
    if len(names) != len(set(names)):
        raise OperationError('invalid_event_response')
    return set(names)


def key_event(token, name, *, apply=False, identify=_identify,
              read=_key_event_names, create=configure.create):
    if name not in diagnostic.GOALS or type(apply) is not bool:
        raise OperationError('invalid_request')
    identify(token)
    before = read(token)
    if name in before:
        return 'already_present'
    if name in UNCERTAIN_EVENTS:
        return 'manual_reconciliation_required'
    # Preserve the existing conservative project's limit, including defaults.
    if len(before) >= configure.LIMIT:
        return 'limit_reached'
    if not apply:
        return 'would_create'
    identify(token)
    current = read(token)
    if name in current:
        return 'already_present'
    if len(current) >= configure.LIMIT:
        return 'limit_reached'
    # A timeout or error here may follow a successful POST. Never retry it.
    create(identity.PROPERTY, token, name)
    identify(token)
    if name not in read(token):
        raise OperationError('write_not_confirmed')
    return 'created_and_read_back'


def _privacy_before(token, stream, operation, *, read=privacy.get):
    path = 'v1alpha/' + stream + '/enhancedMeasurementSettings'
    data = read(path, token)
    if not isinstance(data, dict) or data.get('name') != stream + '/enhancedMeasurementSettings':
        raise OperationError('settings_identity_mismatch')
    if data.get('streamEnabled') is not True:
        raise OperationError('enhanced_measurement_not_enabled')
    keys = (('formInteractionsEnabled',) if operation == 'disable_forms'
            else ('siteSearchEnabled', 'outboundClicksEnabled'))
    values = []
    for key in keys:
        value = data.get(key, False)
        if type(value) is not bool:
            raise OperationError('invalid_settings_response')
        values.append(value)
    return any(values)


def privacy_operation(token, operation, *, apply=False, identify=_identify,
                      inspect=_privacy_before, disable_forms=forms.change,
                      disable_search=search.change):
    if operation not in ('disable_forms', 'disable_search_outbound') or type(apply) is not bool:
        raise OperationError('invalid_request')
    state = identify(token)
    needs_change = inspect(token, state['stream'], operation)
    if not needs_change:
        return 'already_disabled'
    if not apply:
        return 'would_disable'

    def identify_again(*_args, **_kwargs):
        return identify(token)

    # The existing targeted writers read state, PATCH only the named fields,
    # and read back. An exception must never trigger an automatic PATCH retry.
    change = disable_forms if operation == 'disable_forms' else disable_search
    return change((token,), identify=identify_again)


def _safe_read_failure(error):
    identity_codes = {'context_rejected', 'invalid_stage', 'invalid_token', 'invalid_response',
                      'network_error', 'unauthorized', 'forbidden_or_api_disabled',
                      'not_found_or_hidden', 'rate_limited', 'http_error', 'property_mismatch',
                      'stream_mismatch', 'pagination_error', 'permission_not_confirmed',
                      'editor_required'}
    if (isinstance(error, identity.ProbeError) and error.stage in
            {'config', 'property', 'streams', 'permissions'} and error.code in identity_codes):
        return error.stage, error.code
    report_codes = {'invalid_request', 'invalid_token', 'invalid_response', 'network_or_response',
                    'http_400', 'http_401', 'http_404', 'http_429', 'http_500', 'http_503',
                    'http_other'}
    report_codes.update('http_403_' + reason for reason in (
        'unknown', 'service_disabled', 'access_token_scope_insufficient', 'permission_denied',
        'rate_limit_exceeded', 'quota_exceeded', 'consumer_invalid'))
    if isinstance(error, reports.ReportError) and error.stage in report_codes:
        return 'report', error.stage
    if isinstance(error, OperationError) and error.args == ('invalid_report_response',):
        return 'report', 'invalid_response'
    return None


def validate_request(env, *, branch_probe=False):
    """Reject invalid context and input before requesting an OAuth token."""
    identity.check_config(env, branch_probe=branch_probe)
    operation = env.get('SCM_GA4_OPERATION', 'check')
    apply_value = env.get('SCM_GA4_APPLY', 'false')
    name = env.get('SCM_GA4_EVENT_NAME', '')
    if operation not in OPERATIONS or apply_value not in ('true', 'false'):
        raise OperationError('invalid_request')
    apply = apply_value == 'true'
    if (operation == 'check' and (apply or name)) or (operation != 'key_event' and name):
        raise OperationError('invalid_request')
    if operation == 'key_event' and name not in diagnostic.GOALS:
        raise OperationError('invalid_request')
    if branch_probe and operation != 'check':
        raise OperationError('invalid_request')
    if apply and (operation not in WRITE_OPERATIONS or env.get('GITHUB_RUN_ATTEMPT') != '1'):
        raise OperationError('apply_rejected')
    return operation, apply, name


def check_inputs(env=None):
    """Validate production dispatch inputs without contacting Google."""
    env = os.environ if env is None else env
    try:
        validate_request(env)
    except Exception:
        # Inputs and exception text can be untrusted; never echo them.
        print('::error title=GA4 WIF configuration::invalid_context_or_inputs; google_requests=0',
              file=sys.stderr)
        return 1
    print('::notice title=GA4 WIF configuration::inputs_ok; google_requests=0')
    return 0


def main(env=None, *, branch_probe=False):
    env = os.environ if env is None else env
    operation = env.get('SCM_GA4_OPERATION', 'check')
    apply_value = env.get('SCM_GA4_APPLY', 'false')
    try:
        operation, apply, name = validate_request(env, branch_probe=branch_probe)
        token = env.pop('GA4_WIF_ACCESS_TOKEN', '')
        if operation == 'check':
            _identify(token)
            check_report(token)
            status = 'property_stream_edit_and_report_read_confirmed'
        elif operation == 'key_event':
            status = key_event(token, name, apply=apply)
        else:
            status = privacy_operation(token, operation, apply=apply)
        writes = 'possible_or_confirmed' if apply and status in (
            'created_and_read_back', 'disabled_and_read_back') else '0'
        print('::notice title=GA4 WIF automation::operation=' + operation +
              '; status=' + status + '; ga4_writes=' + writes)
        return 0
    except Exception as error:
        if operation in WRITE_OPERATIONS and apply_value == 'true':
            message = 'apply_failed_or_uncertain; inspect_current_state_before_retry'
        else:
            detail = _safe_read_failure(error)
            message = ('stage=' + detail[0] + '; status=' + detail[1] + '; ga4_writes=0'
                       if detail else 'check_or_plan_failed; ga4_writes=0')
        print('::error title=GA4 WIF automation::' + message, file=sys.stderr)
        return 1


if __name__ == '__main__':
    args = sys.argv[1:]
    if args == ['--check-inputs']:
        sys.exit(check_inputs())
    if args not in ([], ['--branch-check']):
        print('::error title=GA4 WIF automation::invalid_arguments; ga4_writes=0', file=sys.stderr)
        sys.exit(1)
    sys.exit(main(branch_probe=args == ['--branch-check']))
