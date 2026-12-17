#!/usr/bin/env python3
"""Show exactly how the live homepage differs from the checked-out source.

Byte-level comparison (same rules as the IndexNow preflight): fetch the
published page without redirects, diff it against index.html, and annotate
the first divergence with context so the modifier can be identified.
"""
import hashlib
import os
import sys
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    url = argv[0] if argv else 'https://scm-news.ru/'
    rel = argv[1] if len(argv) > 1 else 'index.html'
    req = urllib.request.Request(
        url, headers={'User-Agent': 'SCM-Home-Diff/1.0', 'Accept': 'text/html',
                      'Accept-Encoding': 'identity'})
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            status = response.status
            headers = dict(response.headers)
            live = response.read()
    except Exception as exc:  # noqa: BLE001 - annotated, not raised
        print(f'::error title=Home diff::fetch_failed:{type(exc).__name__}:{exc}')
        return 1
    with open(os.path.join(ROOT, rel), 'rb') as handle:
        source = handle.read()
    print(f'::notice title=Home diff({rel})::status={status}; '
          f'live={len(live)}B sha={hashlib.sha256(live).hexdigest()[:12]}; '
          f'source={len(source)}B sha={hashlib.sha256(source).hexdigest()[:12]}; '
          f'content_type={headers.get("Content-Type", "-")}; '
          f'content_encoding={headers.get("Content-Encoding", "-")}; '
          f'cf_cache={headers.get("CF-Cache-Status", "-")}; age={headers.get("Age", "-")}; '
          f'server={headers.get("Server", "-")}')
    if live == source:
        print(f'::notice title=Home diff({rel})::identical')
        return 0
    pos = next((i for i, pair in enumerate(zip(live, source)) if pair[0] != pair[1]),
               min(len(live), len(source)))
    lo, hi = max(0, pos - 80), pos + 120
    print(f'::error title=Home diff({rel})::first_diff_at={pos}; '
          f'live[{lo}:{hi}]={live[lo:hi].decode("utf-8", "replace")!r}; '
          f'source[{lo}:{hi}]={source[lo:hi].decode("utf-8", "replace")!r}')
    return 1


if __name__ == '__main__':
    sys.exit(main())
