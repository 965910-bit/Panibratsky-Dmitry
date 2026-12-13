#!/usr/bin/env python3
"""Reconcile only the public sitemap using the protected Search Console WIF identity.

One PUT at most, never retry an ambiguous result. A recently submitted or pending
sitemap is not submitted again. This does not request individual URL indexing.
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import analytics_ga4_wif_read as identity
import indexnow_submit as ix
import webmaster_google_wif_read as gsc
from webmaster_actions import GOOGLE_API, DOMAIN_PROPERTY, MAP, api


class SitemapError(Exception):
    pass


def check_context(env):
    identity.check_config(env)
    if (env.get('GITHUB_RUN_ATTEMPT') != '1'
            or env.get('SCM_GA4_OPERATION') != 'gsc_sitemap'
            or env.get('SCM_GA4_APPLY') not in ('true', 'false')
            or env.get('SCM_GA4_EVENT_NAME', '') != ''
            or env.get('GITHUB_SHA') != env.get('GITHUB_WORKFLOW_SHA')):
        raise SitemapError('invalid_context')


def current_pages(repo, gh_token, sha, *, fetch=ix.request):
    if not identity.REPO_PATTERN.fullmatch(repo or '') or not gh_token or not re.fullmatch(r'[a-f0-9]{40}', sha or ''):
        raise SitemapError('invalid_github_context')
    root = 'https://api.github.com/repos/' + repo
    _, _, raw = fetch(root + '/git/ref/heads/main', token=gh_token)
    if json.loads(raw).get('object', {}).get('sha') != sha:
        raise SitemapError('main_advanced')
    _, _, raw = fetch(root + '/pages/builds/latest', token=gh_token)
    build = json.loads(raw)
    if build.get('status') != 'built' or build.get('commit') != sha:
        raise SitemapError('pages_not_current')


def reconcile(token, apply, *, verify=gsc.verify, request=api, validate=ix.validate_live,
              preflight=lambda: None, now=None):
    if type(apply) is not bool or verify(token) != 'siteOwner':
        raise SitemapError('identity')
    base = GOOGLE_API + '/sites/' + quote(DOMAIN_PROPERTY, safe='') + '/sitemaps'
    maps = request(base, token, 'Bearer').get('sitemap', [])
    if not isinstance(maps, list) or any(not isinstance(x, dict) or not isinstance(x.get('path'), str) for x in maps):
        raise SitemapError('invalid_sitemap_list')
    matches = [x for x in maps if x['path'] == MAP]
    if len(matches) > 1:
        raise SitemapError('ambiguous_sitemap')
    if matches:
        item = matches[0]
        if item.get('isPending') is True:
            return 'already_pending'
        if item.get('isPending', False) is not False:
            raise SitemapError('invalid_pending')
        submitted = item.get('lastSubmitted')
        if not isinstance(submitted, str):
            raise SitemapError('submission_time_unknown')
        try:
            stamp = datetime.fromisoformat(submitted.replace('Z', '+00:00'))
            if stamp.tzinfo is None:
                raise ValueError()
        except (ValueError, OverflowError):
            raise SitemapError('submission_time_unknown') from None
        if stamp > (now or datetime.now(timezone.utc)) - timedelta(hours=24):
            return 'recently_submitted'
    if not apply:
        return 'would_submit'
    preflight()
    validate([])  # verifies the live sitemap matches this checkout's public URL set
    preflight()   # no write if main or its deployed Pages revision changed
    request(base + '/' + quote(MAP, safe=''), token, 'Bearer', method='PUT')
    # HTTP success confirms receipt, not Google fetching the map or indexing pages.
    return 'submitted'


def main():
    token = os.environ.pop('GSC_WIF_ACCESS_TOKEN', '')
    try:
        check_context(os.environ)
        repo, gh_token, sha = (os.environ.get('GITHUB_REPOSITORY', ''),
                               os.environ.pop('GITHUB_TOKEN', ''), os.environ.get('GITHUB_SHA', ''))
        result = reconcile(token, os.environ['SCM_GA4_APPLY'] == 'true',
                           preflight=lambda: current_pages(repo, gh_token, sha))
        print('::notice title=Google sitemap WIF::status=' + result + '; indexing_not_guaranteed')
        return 0
    except Exception:
        print('::error title=Google sitemap WIF::failed_or_uncertain; inspect_before_retry', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
