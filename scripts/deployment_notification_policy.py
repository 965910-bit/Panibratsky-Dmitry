#!/usr/bin/env python3
"""Skip automatic indexing notifications when this deployment changes the opt-out marker.

This is local Git inspection only. It neither requests indexing nor contacts a
provider. The marker's *change in the deployed commit*, not its continued
existence, is the opt-out, so later deployments keep their normal behavior.
"""
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
MARKER = '.github/skip-indexing-for-this-deployment'
SHA = re.compile(r'[a-f0-9]{40}\Z')


def git(repo, *args):
    return subprocess.run(['git', *args], cwd=repo, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=15).stdout


def should_notify(deployed_sha, *, repo=ROOT, run=git):
    """Return false only when the marker changed in the exact deployed commit.

    Compare with the first parent so both merge commits and squash commits work.
    Errors must fail the calling workflow closed rather than trigger a write.
    """
    if not isinstance(deployed_sha, str) or not SHA.fullmatch(deployed_sha):
        raise ValueError('invalid deployment')
    current = run(repo, 'rev-parse', 'HEAD').decode('ascii').strip()
    if current != deployed_sha:
        raise ValueError('checkout mismatch')
    parent = run(repo, 'rev-parse', '--verify', deployed_sha + '^1').decode('ascii').strip()
    if not SHA.fullmatch(parent):
        raise ValueError('invalid parent')
    changed = run(repo, 'diff', '--no-renames', '--name-only', '-z', parent, deployed_sha, '--', MARKER)
    if changed not in (b'', MARKER.encode('ascii') + b'\0'):
        raise ValueError('unexpected diff')
    return changed == b''


def main():
    try:
        notify = should_notify(os.environ['DEPLOYED_SHA'])
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
            output.write('notify=' + ('true' if notify else 'false') + '\n')
        print('::notice title=Deployment indexing policy::automatic_notifications=' +
              ('allowed' if notify else 'skipped_for_this_deployment') + '; provider_requests=0')
        return 0
    except (KeyError, OSError, ValueError, UnicodeError, subprocess.SubprocessError):
        print('::error title=Deployment indexing policy::unconfirmed; automatic_notifications_blocked', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
