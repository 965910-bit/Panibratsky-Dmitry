"""Owner consent is bound to the tested bot and private recipient, offline only."""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import report_recipient as policy
from recipient_fixture import synthetic_policy

TOKEN = '12345:EXAMPLE_token'
CHAT = '123456789'
RUN = '9876543'


class RecipientPolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = synthetic_policy(TOKEN, CHAT)

    def test_binding_matches_the_fixed_delivery_test_algorithm(self):
        # Independent test vector for the original run-ID + chat HMAC format.
        self.assertEqual(policy.recipient_binding(TOKEN, CHAT, RUN),
                         'f014b59c9765c54aa8f7efb28856886aef833665e3e62d3323ff8627bd1e996f')
        self.assertNotEqual(policy.recipient_binding(TOKEN, CHAT, RUN),
                            policy.recipient_binding(TOKEN, CHAT, '9876544'))
        self.assertNotEqual(policy.recipient_binding(TOKEN, CHAT, RUN),
                            policy.recipient_binding(TOKEN, '123456788', RUN))
        self.assertNotEqual(policy.recipient_binding(TOKEN, CHAT, RUN),
                            policy.recipient_binding('12345:OTHER_token', CHAT, RUN))
        for args in [('', CHAT, RUN), (TOKEN, '-1', RUN), (TOKEN, CHAT, 'invalid'),
                     (TOKEN, CHAT, ''), (None, CHAT, RUN)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                policy.recipient_binding(*args)

    def test_each_kind_requires_owner_category_and_the_tested_pair(self):
        for kind in ('sensitive', 'demand'):
            with self.subTest(kind=kind):
                self.assertTrue(policy.approved(kind, TOKEN, CHAT, env={}, policy=self.policy))
                self.assertFalse(policy.approved(kind, '12345:OTHER_token', CHAT, env={}, policy=self.policy))
                self.assertFalse(policy.approved(kind, TOKEN, '123456788', env={}, policy=self.policy))
                self.assertFalse(policy.approved(kind, TOKEN, CHAT, env={},
                                                 policy={**self.policy, 'test_run_id': '9876544'}))
                self.assertFalse(policy.approved(kind, TOKEN, CHAT, env={},
                                                 policy={**self.policy, kind: False}))
                self.assertFalse(policy.approved(kind, TOKEN, CHAT, env={},
                                                 policy={**self.policy, kind: 'true'}))
        self.assertFalse(policy.approved('unknown', TOKEN, CHAT, env={}, policy=self.policy))
        self.assertFalse(policy.approved([], TOKEN, CHAT, env={}, policy=self.policy))

    def test_each_category_can_be_paused_without_changing_the_other(self):
        private = 'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED'
        demand = 'SCM_DEMAND_REPORTS_OWNER_CONFIRMED'
        for kind, key, other in [('sensitive', private, 'demand'), ('demand', demand, 'sensitive')]:
            for value in ('false', '0', 'TRUE', 'disabled', ' '):
                with self.subTest(kind=kind, value=value):
                    env = {key: value}
                    self.assertFalse(policy.approved(kind, TOKEN, CHAT, env=env, policy=self.policy))
                    self.assertTrue(policy.approved(other, TOKEN, CHAT, env=env, policy=self.policy))
            for value in ('', 'true'):
                self.assertTrue(policy.approved(kind, TOKEN, CHAT, env={key: value}, policy=self.policy))

    def test_invalid_policy_and_legacy_id_do_not_bypass_the_binding(self):
        env = {'PRIVATE_REPORT_APPROVED_CHAT_ID': CHAT, 'DEMAND_REPORT_APPROVED_CHAT_ID': CHAT,
               'SCM_PRIVATE_REPORTS_OWNER_CONFIRMED': 'true', 'SCM_DEMAND_REPORTS_OWNER_CONFIRMED': 'true'}
        malformed = [{}, {**self.policy, 'version': True}, {**self.policy, 'version': 2},
                     {**self.policy, 'binding': ''}, {**self.policy, 'binding': '0' * 64},
                     {**self.policy, 'binding': 'F' * 64}, {**self.policy, 'test_run_id': None}]
        for invalid in malformed:
            for kind in ('sensitive', 'demand'):
                with self.subTest(kind=kind, policy=invalid):
                    self.assertFalse(policy.approved(kind, TOKEN, CHAT, env=env, policy=invalid))

    def test_default_policy_is_used_not_a_matching_legacy_id(self):
        with mock.patch.object(policy, 'POLICY', synthetic_policy(TOKEN, CHAT, demand=False)):
            env = {'DEMAND_REPORT_APPROVED_CHAT_ID': CHAT, 'SCM_DEMAND_REPORTS_OWNER_CONFIRMED': 'true'}
            self.assertTrue(policy.approved('sensitive', TOKEN, CHAT, env=env))
            self.assertFalse(policy.approved('demand', TOKEN, CHAT, env=env))


if __name__ == '__main__':
    unittest.main()
