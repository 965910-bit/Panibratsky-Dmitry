#!/usr/bin/env python3
"""Run a test command without interpreting fixture output as Actions commands.

GitHub parses ::error, ::warning and other workflow commands printed by tests.
Suspend command processing with an unpredictable marker only while the child
runs, restore it before exiting, and propagate the child's status unchanged.
This does not suppress output or treat a failed test as successful.
"""
import os
import secrets
import subprocess
import sys


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print('A test command is required.', file=sys.stderr)
        return 2
    marker = secrets.token_hex(32) if os.environ.get('GITHUB_ACTIONS') == 'true' else None
    if marker:
        print(f'::stop-commands::{marker}', flush=True)
    try:
        # Use one stream so a trailing stderr command cannot overtake the
        # stdout resume marker when the runner drains separate pipes.
        status = subprocess.run(args, check=False, stderr=subprocess.STDOUT).returncode
    except OSError:
        status = 127
    finally:
        if marker:
            print(f'::{marker}::', flush=True)
    if status == 127:
        print('Test command could not be started or returned 127.', file=sys.stderr)
    # Signal deaths are negative in Python; use the conventional shell status.
    return 128 - status if status < 0 else status


if __name__ == '__main__':
    sys.exit(main())
