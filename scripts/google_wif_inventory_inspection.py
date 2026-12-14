#!/usr/bin/env python3
"""Inspect fixed indexable site URLs and encrypt a bounded owner-only inventory.

This is a read-only Search Console indexed-version snapshot, not a live test,
indexing request or Telegram report. Individual statuses are never printed in
plaintext. The caller receives only authenticated ciphertext bound to the run.
"""
from datetime import datetime, timezone
import json
import os
import re
import sys
import time
import urllib.request

import analytics_ga4_wif_read as ga4
import google_wif_monitors as monitors
import google_wif_priority_inspection as encrypted
import webmaster_google_full_inspection as inspection
import webmaster_google_wif_read as gsc
from webmaster_readonly import DOMAIN_PROPERTY

OPERATION = 'gsc_inventory_encrypted'
EXTRA_PAGES = (
    'demurrage-calculator.html', 'rop-calculator.html',
    'scm-search-console.html', 'scm-search-console-privacy.html',
    'scm-search-console-terms.html',
)
URLS = tuple(inspection.URLS) + tuple(inspection.BASE + page for page in EXTRA_PAGES)
MAX_URLS = 70
MAX_RESPONSE = 1024 * 1024
MAX_SECONDS = 360
MAX_UNCLASSIFIED_LABELS = 8
# GitHub check annotation messages are truncated at 4096 characters. Keep
# every ciphertext part comfortably below that bound and use at most 9 parts.
ANNOTATION_PART_SIZE = 3800
ANNOTATION_TITLE = 'GSC encrypted inventory '
COLUMNS = ('path', 'coverage', 'verdict', 'fetch', 'robots', 'indexing',
           'google_canonical', 'user_canonical', 'last_crawl_time', 'unclassified_label')
# A legend plus integer enum codes keeps the whole authenticated inventory
# below the GitHub annotation limit even when Google returns verbose states.
ENUM_FIELDS = {'verdict': 'verdict', 'fetch': 'pageFetchState',
               'robots': 'robotsTxtState', 'indexing': 'indexingState'}
ENUM_VALUES = {name: sorted(inspection.ENUMS[source] | {'UNKNOWN'})
               for name, source in ENUM_FIELDS.items()}


class InventoryError(Exception):
    """A fixed, non-sensitive failure category."""


def validate_urls():
    """Accept only the project sitemap and five fixed, indexable omissions."""
    if (not isinstance(inspection.URLS, tuple) or
            URLS != tuple(inspection.URLS) + tuple(inspection.BASE + page for page in EXTRA_PAGES) or
            not 1 <= len(URLS) <= MAX_URLS or len(set(URLS)) != len(URLS)):
        raise InventoryError('invalid_url_set')
    for url in URLS:
        if not isinstance(url, str) or not url.startswith(inspection.BASE):
            raise InventoryError('invalid_url_set')
        path = url[len(inspection.BASE):]
        if path and not re.fullmatch(r'[a-z0-9-]+\.html', path):
            raise InventoryError('invalid_url_set')
    return URLS


def check_context(env):
    """Reuse the owner/protected-main/WIF guard without permitting other modes."""
    if env.get('SCM_WIF_OPERATION') != OPERATION:
        raise InventoryError('context_rejected')
    validated = dict(env)
    validated['SCM_WIF_OPERATION'] = encrypted.OPERATION
    try:
        recipient, run_id = encrypted.check_context(validated)
    except encrypted.InspectionError:
        raise InventoryError('context_rejected') from None
    validate_urls()
    return recipient, run_id


def request(token, url, prop):
    """POST one fixed URL to the documented inspection endpoint, without redirects."""
    if (url not in validate_urls() or prop != DOMAIN_PROPERTY or
            not isinstance(token, str) or not ga4.TOKEN.fullmatch(token)):
        raise InventoryError('invalid_request')
    body = json.dumps({'inspectionUrl': url, 'siteUrl': prop, 'languageCode': 'en-US'}).encode('utf-8')
    req = urllib.request.Request(inspection.ENDPOINT, data=body, method='POST', headers={
        'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json', 'Accept': 'application/json',
    })
    with urllib.request.build_opener(inspection.NoRedirect).open(req, timeout=15) as response:
        raw = response.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise InventoryError('response_too_large')
    return json.loads(raw)


def canonical(value, url):
    if not isinstance(value, str) or not value:
        return None
    if value == url:
        return 'same'
    if value in URLS:
        return value[len(inspection.BASE):] or '/'
    # Preserve the discrepancy, not an untrusted external URL or response text.
    return 'other'


def unclassified_label(value):
    """Keep a bounded provider label as encrypted data, never as a command."""
    if (isinstance(value, str) and 0 < len(value) <= 120 and
            re.fullmatch(r"[A-Za-z0-9 .,()'‘’:/\-]+", value)):
        return value
    return None


def inspect_inventory(token, *, verify=gsc.verify, call=request, clock=time.monotonic, now=None):
    urls = validate_urls()
    if not isinstance(token, str) or not ga4.TOKEN.fullmatch(token) or verify(token) != 'siteOwner':
        raise InventoryError('identity_unconfirmed')
    deadline = clock() + MAX_SECONDS
    rows, labels, error = [], [], None
    for url in urls:
        if clock() >= deadline:
            error = 'deadline'
            break
        try:
            payload = call(token, url, DOMAIN_PROPERTY)
            row = inspection.classify(url, payload)
            result = payload['inspectionResult']['indexStatusResult']
            label_index = None
            if row['coverage'] == 'other_or_unknown':
                label = unclassified_label(result.get('coverageState'))
                if label and (label in labels or len(labels) < MAX_UNCLASSIFIED_LABELS):
                    if label not in labels:
                        labels.append(label)
                    label_index = labels.index(label)
            codes = {name: ENUM_VALUES[name].index(row[source]) for name, source in ENUM_FIELDS.items()}
            rows.append([
                url[len(inspection.BASE):] or '/', row['coverage'], codes['verdict'],
                codes['fetch'], codes['robots'], codes['indexing'],
                canonical(result.get('googleCanonical'), url), canonical(result.get('userCanonical'), url),
                encrypted._last_crawl(result.get('lastCrawlTime')), label_index,
            ])
        except Exception as exc:
            error = monitors._inspection_error_category(exc)
            break
    stamp = now or datetime.now(timezone.utc)
    return {'schema': 1, 'source': 'Search Console indexed version, not live',
            'observed_at': stamp.isoformat(timespec='seconds'), 'columns': list(COLUMNS),
            'enum_values': ENUM_VALUES, 'requested': len(urls), 'completed': len(rows),
            'complete': len(rows) == len(urls), 'error': error,
            'unclassified_labels': labels, 'rows': rows}


def expanded_rows(report):
    """Expand the self-contained enum legend in an authenticated local report."""
    for values in report['rows']:
        row = dict(zip(report['columns'], values))
        for name in ENUM_FIELDS:
            row[name] = report['enum_values'][name][row[name]]
        index = row['unclassified_label']
        row['unclassified_label'] = report['unclassified_labels'][index] if index is not None else None
        yield row


def annotation_parts(envelope):
    """Split only ciphertext, using bounded titles and an ASCII-safe alphabet."""
    encoded = encrypted.encode_annotation(envelope)
    parts = [encoded[i:i + ANNOTATION_PART_SIZE]
             for i in range(0, len(encoded), ANNOTATION_PART_SIZE)]
    return [(f'{ANNOTATION_TITLE}{i}/{len(parts)}', part) for i, part in enumerate(parts, 1)]


def reassemble_annotations(annotations):
    """Reassemble all numbered parts; decrypt_report authenticates the result."""
    parts, total = {}, None
    for annotation in annotations:
        if not isinstance(annotation, dict):
            raise InventoryError('invalid_annotations')
        title, message = annotation.get('title', ''), annotation.get('message', '')
        if not isinstance(title, str) or not title.startswith(ANNOTATION_TITLE):
            continue
        match = re.fullmatch(re.escape(ANNOTATION_TITLE) + r'([1-9][0-9]*)/([1-9][0-9]*)', title)
        if not match or not isinstance(message, str) or not 1 <= len(message) <= ANNOTATION_PART_SIZE:
            raise InventoryError('invalid_annotations')
        index, count = map(int, match.groups())
        maximum = (encrypted.MAX_ANNOTATION + ANNOTATION_PART_SIZE - 1) // ANNOTATION_PART_SIZE
        if (not 1 <= index <= count <= maximum or (total is not None and count != total) or
                index in parts or not re.fullmatch(r'[A-Za-z0-9_-]+={0,2}', message)):
            raise InventoryError('invalid_annotations')
        total = count
        parts[index] = message
    if total is None or set(parts) != set(range(1, total + 1)):
        raise InventoryError('invalid_annotations')
    return encrypted.decode_annotation(''.join(parts[index] for index in range(1, total + 1)))


def main(args=None, env=None):
    args = sys.argv[1:] if args is None else args
    environ = os.environ if env is None else env
    token = environ.pop('GSC_WIF_ACCESS_TOKEN', '')
    try:
        if args not in ([], ['--check-config']):
            raise InventoryError('invalid_inputs')
        recipient, run_id = check_context(environ)
        if args:
            print('::notice title=GSC inventory inspection::context_ok; google_requests=0')
            return 0
        report = inspect_inventory(token)
        envelope = encrypted.encrypt_report(report, recipient, run_id)
        for title, part in annotation_parts(envelope):
            print('::notice title=' + title + '::' + part)
        print('::notice title=GSC inventory inspection::encrypted_result_ready; complete='
              + str(report['complete']).lower() + '; google_writes=0; indexing_requests=0; telegram_writes=0')
        return 0 if report['complete'] else 1
    except Exception:
        # No raw provider responses, exception strings, keys or tokens in logs.
        print('::error title=GSC inventory inspection::unconfirmed; google_writes=0; indexing_requests=0; telegram_writes=0', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
