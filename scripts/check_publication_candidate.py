#!/usr/bin/env python3
"""Offline, fail-closed path/history check for a proposed data-only Git commit.

This is a building block, not a publisher: it never pushes, opens or merges a
PR, or reads credentials. It does not validate data content, source or freshness.
With an expected run identity, it also requires the exact deployment opt-out.
Run only trusted code, not a copy supplied by an untrusted candidate commit.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

HH = {'data/hh_warehouse.json', 'data/hh_transport.json', 'data/hh_history.json'}
NEWS = {'data/news.json', 'data/news-topic-history.json', 'data/gov_news.json', 'data/ati_stats.json', 'trends.html', 'sitemap.xml', 'rss.xml'}
ARCHIVE = re.compile(r'data/open-logistics-archives/[0-9a-f]{64}/(?:manifest|world_bank|eurostat)\.json\Z')
MARKER = '.github/skip-indexing-for-this-deployment'
MARKER_LIMIT = 1_000_000


def marker_suffix(kind, run_id, attempt):
    """A fixed, unique deployment opt-out; no free-form text is accepted."""
    if (kind not in ('news', 'open-data', 'hh') or not isinstance(run_id, str)
            or not isinstance(attempt, str) or not re.fullmatch(r'[1-9][0-9]{0,19}', run_id)
            or not re.fullmatch(r'[1-9][0-9]{0,3}', attempt)):
        raise ValueError('Invalid deployment opt-out identity')
    return (f'\nAutomated data-only deployment {kind} {run_id}-{attempt}: '
            'skip automatic indexing notifications.\n').encode('ascii')


def git(repo, *args):
    result = subprocess.run(['git', '-C', str(repo), *args], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, check=True)
    return result.stdout


def commit_oid(repo, value):
    if not re.fullmatch(r'[0-9a-f]{40}', value):
        raise ValueError('Commit must be a full lowercase 40-character SHA')
    result = git(repo, 'rev-parse', '--verify', value + '^{commit}').decode('ascii').strip()
    if result != value:
        raise ValueError('Expected a commit SHA, not a tag')
    return result


def mode(repo, oid, path):
    result = git(repo, 'ls-tree', '-z', oid, '--', path)
    if not result:
        return None
    records = result.rstrip(b'\0').split(b'\0')
    if len(records) != 1:
        raise ValueError('Ambiguous tree entry')
    meta, found_path = records[0].split(b'\t', 1)
    if found_path.decode('utf-8') != path:
        raise ValueError('Unexpected tree entry')
    parts = meta.split(b' ')
    return (parts[0], parts[1])


def check_marker(repo, base, candidate, suffix):
    contents = []
    for commit in (base, candidate):
        obj = commit + ':' + MARKER
        size = git(repo, 'cat-file', '-s', obj).decode('ascii').strip()
        if not re.fullmatch(r'[0-9]{1,7}', size) or int(size) > MARKER_LIMIT:
            raise ValueError('Invalid deployment marker size')
        contents.append(git(repo, 'show', obj))
    before, after = contents
    if not before or not before.endswith(b'\n') or after != before + suffix:
        raise ValueError('Invalid deployment opt-out change')


def check(repo, base, candidate, kind, *, opt_out=None):
    if kind not in ('news', 'open-data', 'hh'):
        raise ValueError('Unknown publication kind')
    if opt_out is not None and (not isinstance(opt_out, tuple) or len(opt_out) != 2):
        raise ValueError('Invalid deployment opt-out identity')
    suffix = marker_suffix(kind, *opt_out) if opt_out is not None else None
    base = commit_oid(repo, base)
    candidate = commit_oid(repo, candidate)
    parents = git(repo, 'rev-list', '--parents', '-n', '1', candidate).decode('ascii').split()
    if parents != [candidate, base]:
        raise ValueError('Candidate must have exactly the expected base as its sole parent')
    parts = git(repo, 'diff-tree', '--no-commit-id', '--name-status', '-r', '--no-renames', '-z',
                base, candidate).split(b'\0')
    if parts[-1] != b'':
        raise ValueError('Invalid diff output')
    parts.pop()
    if not parts or len(parts) % 2:
        raise ValueError('Candidate must contain changes')
    changed = []
    for index in range(0, len(parts), 2):
        status = parts[index].decode('ascii')
        path = parts[index + 1].decode('utf-8')
        if path == MARKER:
            if suffix is None or status != 'M':
                raise ValueError('Unexpected deployment marker change')
        elif kind == 'news':
            if path not in NEWS or status != 'M':
                raise ValueError('Unexpected news change: ' + path)
        elif kind == 'hh':
            if path not in HH or status != 'M':
                raise ValueError('Unexpected HH change: ' + path)
        elif path == 'data/open-logistics.json':
            if status != 'M':
                raise ValueError('Unexpected snapshot change')
        elif not ARCHIVE.fullmatch(path) or status != 'A':
            raise ValueError('Unexpected open-data change: ' + path)
        if mode(repo, candidate, path) != (b'100644', b'blob'):
            raise ValueError('Candidate contains a non-regular or executable file: ' + path)
        if status == 'M' and mode(repo, base, path) != (b'100644', b'blob'):
            raise ValueError('Base contains a non-regular or executable file: ' + path)
        if path == MARKER:
            check_marker(repo, base, candidate, suffix)
        changed.append(path)
    if suffix is not None and (MARKER not in changed or not any(path != MARKER for path in changed)):
        raise ValueError('Data change and deployment opt-out are both required')
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument('--base', required=True)
    parser.add_argument('--candidate', required=True)
    parser.add_argument('--kind', required=True, choices=['news', 'open-data', 'hh'])
    parser.add_argument('--run-id', help='require the exact deployment opt-out for this run')
    parser.add_argument('--attempt', help='required with --run-id')
    args = parser.parse_args()
    if (args.run_id is None) != (args.attempt is None):
        parser.error('--run-id and --attempt must be supplied together')
    opt_out = (args.run_id, args.attempt) if args.run_id is not None else None
    try:
        paths = check(args.repo, args.base, args.candidate, args.kind, opt_out=opt_out)
    except (ValueError, UnicodeError, OSError, subprocess.CalledProcessError) as error:
        print(f'Publication candidate rejected: {error}', file=sys.stderr)
        return 1
    print(f'Candidate path/history check passed for {len(paths)} file(s); content is not verified.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
