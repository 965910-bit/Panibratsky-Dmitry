#!/usr/bin/env python3
"""Bind owner-approved report categories to the already verified Telegram chat.

The owner confirmed receiving the neutral private-chat test in run 47625383881
and separately approved both private reports and search-demand exports. The
commitment is HMAC-SHA256 keyed by the existing bot token, with the run ID as a
salt. It contains neither the chat ID nor the token. Changing either credential
fails closed until the owner confirms the new destination. This file is public;
its security relies on the token remaining secret, not on hiding the digest.
"""
import hashlib
import hmac
import os
import re

# Evidence: the delivery test is linked in the project's documentation; the
# owner's category choices are recorded by the session's approval prompt.
POLICY = {
    'version': 1,
    'test_run_id': '47625383881',
    'binding': 'aa0bf244a10076ffa4b659f1f3d7eaa6071f41d0e5a56e581193c1ae56f27477',
    'sensitive': True,
    'demand': True,
}
OVERRIDES = {'sensitive': 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED',
             'demand': 'SCM_DEMAND_REPORTS_OWNER_CONFIRMED'}


def recipient_binding(token, chat, run_id):
    """Return a run-specific HMAC; never print or store the token or chat ID."""
    if (not isinstance(token, str) or not re.fullmatch(r'[0-9]{1,20}:[A-Za-z0-9_-]{1,128}', token)
            or not isinstance(chat, str) or not re.fullmatch(r'[1-9][0-9]{0,19}', chat)
            or not isinstance(run_id, str) or not re.fullmatch(r'[1-9][0-9]{0,19}', run_id)):
        raise ValueError('invalid recipient binding input')
    message = b'scm-private-recipient-test-v1\0' + run_id.encode('ascii') + b'\0' + chat.encode('ascii')
    return hmac.new(token.encode('utf-8'), message, hashlib.sha256).hexdigest()


def approved(kind, token, chat, *, env=None, policy=None):
    """Require the explicit category, unchanged tested credentials and no opt-out.

    An absent variable uses the recorded owner approval; any nonempty value
    other than the exact string 'true' disables that category. Errors fail
    closed, and the caller must still check Telegram's private chat type.
    """
    env = os.environ if env is None else env
    policy = POLICY if policy is None else policy
    try:
        if (kind not in OVERRIDES or not isinstance(policy, dict)
                or type(policy.get('version')) is not int or policy['version'] != 1
                or policy.get(kind) is not True
                or env.get(OVERRIDES[kind], '') not in ('', 'true')):
            return False
        expected = policy.get('binding')
        if not isinstance(expected, str) or not re.fullmatch(r'[0-9a-f]{64}', expected):
            return False
        actual = recipient_binding(token, chat, policy.get('test_run_id'))
        return hmac.compare_digest(actual, expected)
    except (TypeError, ValueError, AttributeError):
        return False
