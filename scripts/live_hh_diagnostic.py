#!/usr/bin/env python3
"""Compare published HH JSON bytes with the latest completed Pages build.

Manual, non-main diagnostic only. It reads three fixed public URLs and the
Pages build API; it never calls hh.ru, submits indexing requests, or writes an
issue, message, artifact, commit or deployment.
"""
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ID = '1102759388'
OWNER_ID = '243865161'
# The immutable repository ID avoids depending on a historical repository name.
BUILD_URL = 'https://api.github.com/repositories/' + REPOSITORY_ID + '/pages/builds/latest'
SITE = 'https://scm-news.ru/data/'
FILES = ('hh_warehouse.json', 'hh_transport.json', 'hh_history.json')
MAX_RESPONSE = 2 * 1024 * 1024


class DiagnosticError(Exception):
    """An intentionally non-sensitive failure category."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_url(url, token=''):
    """Read one fixed URL with bounded response size and no redirect handling."""
    if url not in (BUILD_URL, *(SITE + name for name in FILES)):
        raise DiagnosticError('invalid_url')
    if bool(token) != (url == BUILD_URL):
        raise DiagnosticError('invalid_auth_context')
    headers = {'User-Agent': 'SCM-News-HH-Live-Diagnostic/1.0',
               'Accept-Encoding': 'identity', 'Cache-Control': 'no-cache'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
        headers['Accept'] = 'application/vnd.github+json'
    request = urllib.request.Request(url, headers=headers, method='GET')
    with urllib.request.build_opener(NoRedirect).open(request, timeout=20) as response:
        if response.status != 200:
            raise DiagnosticError('http_error')
        result = response.read(MAX_RESPONSE + 1)
    if len(result) > MAX_RESPONSE:
        raise DiagnosticError('response_too_large')
    return result


def build_sha(token, *, read=read_url):
    payload = json.loads(read(BUILD_URL, token))
    if not isinstance(payload, dict) or payload.get('status') != 'built':
        raise DiagnosticError('build_unconfirmed')
    sha = payload.get('commit')
    if not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{40}', sha):
        raise DiagnosticError('invalid_build_sha')
    return sha


def git_env():
    """Local git reads must not inherit provider or publication credentials."""
    env = os.environ.copy()
    for name in ('GITHUB_TOKEN', 'GH_TOKEN', 'GH_ENTERPRISE_TOKEN', 'HH_APP_ACCESS_TOKEN'):
        env.pop(name, None)
    return env


def git_blob(sha, filename):
    if not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{40}', sha) or filename not in FILES:
        raise DiagnosticError('invalid_blob')
    path = 'data/' + filename
    def git(*args):
        return subprocess.run(['git', *args], cwd=ROOT, env=git_env(), check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20).stdout
    # Reject symlinks and executable files, and check size before buffering data.
    entry = git('ls-tree', '-z', sha, '--', path)
    if not re.fullmatch(rb'100644 blob [0-9a-f]{40}\t' + re.escape(path.encode('ascii')) + rb'\0', entry):
        raise DiagnosticError('invalid_blob_mode')
    size = git('cat-file', '-s', sha + ':' + path)
    if not re.fullmatch(rb'(?:0|[1-9][0-9]{0,6})\n', size) or int(size) > MAX_RESPONSE:
        raise DiagnosticError('blob_too_large_or_invalid')
    result = git('show', sha + ':' + path)
    if len(result) != int(size):
        raise DiagnosticError('blob_size_changed')
    return result


def compare(token, *, read=read_url, blob=git_blob):
    """Return comparisons only when the Pages build stayed fixed throughout."""
    first = build_sha(token, read=read)
    rows = []
    for name in FILES:
        expected = blob(first, name)
        actual = read(SITE + name)
        rows.append((name, len(actual), actual == expected))
    if build_sha(token, read=read) != first:
        raise DiagnosticError('build_changed')
    return first, rows


def main():
    token = os.environ.pop('GITHUB_TOKEN', '')
    ref = os.environ.get('GITHUB_REF', '')
    if (os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or os.environ.get('GITHUB_REPOSITORY_ID') != REPOSITORY_ID
            or os.environ.get('GITHUB_REPOSITORY_OWNER_ID') != OWNER_ID
            or not ref.startswith('refs/heads/') or ref == 'refs/heads/main' or not token):
        print('::error title=HH live data::Invalid diagnostic context; no requests made.', file=sys.stderr)
        return 1
    try:
        sha, rows = compare(token)
        for name, size, matched in rows:
            print('::notice title=HH live data::built_sha=' + sha + '; file=' + name
                  + '; bytes=' + str(size) + '; match=' + str(matched).lower())
        if not all(matched for _, _, matched in rows):
            print('::error title=HH live data::At least one public file differs from the built commit.', file=sys.stderr)
            return 1
        print('::notice title=HH live data::all_three_match=true; hh_requests=0; writes=0')
        return 0
    except Exception:
        # Never expose token, redirects, provider responses, or arbitrary exception text.
        print('::error title=HH live data::Comparison unconfirmed; no inferred success.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
