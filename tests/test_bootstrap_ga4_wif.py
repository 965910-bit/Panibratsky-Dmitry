"""Offline tests for the Google Cloud Shell WIF setup and its trust policy."""
import contextlib
import copy
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import bootstrap_ga4_wif as bootstrap

SHA = 'a' * 40
BRANCH_REF = bootstrap.BRANCH_PREFIX + 'sample-repo'


class FakeCloud:
    def __init__(self):
        self.project = {'projectId': bootstrap.PROJECT, 'projectNumber': bootstrap.PROJECT_NUMBER,
                        'lifecycleState': 'ACTIVE'}
        self.account = {'email': bootstrap.SERVICE_ACCOUNT, 'projectId': bootstrap.PROJECT}
        self.pool = None
        self.providers = []
        self.policy = {'bindings': [], 'etag': 'AA=='}
        self.calls = []
        self.policy_written = None
        self.race_policy = None
        self.race_provider = False

    def __call__(self, stage, *args, json_output=False):
        self.calls.append((stage, args))
        if stage == 'project':
            return copy.deepcopy(self.project)
        if stage == 'service_account':
            return copy.deepcopy(self.account)
        if stage == 'enable_apis':
            return None
        if stage == 'list_pools':
            return [] if self.pool is None else [copy.deepcopy(self.pool)]
        if stage == 'create_pool':
            self.pool = {'name': bootstrap.POOL_NAME, 'state': 'ACTIVE'}
            return None
        if stage == 'read_pool':
            return copy.deepcopy(self.pool)
        if stage == 'list_providers':
            return copy.deepcopy(self.providers)
        if stage == 'create_provider':
            attributes = next(a.split('=', 1)[1] for a in args if a.startswith('--attribute-mapping='))
            cond = next(a.split('=', 1)[1] for a in args if a.startswith('--attribute-condition='))
            mappings = dict(part.split('=', 1) for part in attributes.split(','))
            self.providers = [{'name': bootstrap.PROVIDER_NAME, 'state': 'ACTIVE',
                               'oidc': {'issuerUri': bootstrap.ISSUER},
                               'attributeMapping': mappings, 'attributeCondition': cond}]
            return None
        if stage == 'narrow_provider':
            cond = next(a.split('=', 1)[1] for a in args if a.startswith('--attribute-condition='))
            self.providers[0]['attributeCondition'] = cond
            return None
        if stage == 'iam_policy':
            return copy.deepcopy(self.policy)
        if stage == 'iam_binding':
            assert args[:4] == ('iam', 'service-accounts', 'set-iam-policy', bootstrap.SERVICE_ACCOUNT)
            self.policy_written = json.loads(Path(args[4]).read_text(encoding='utf-8'))
            if self.race_policy is not None:
                self.policy = copy.deepcopy(self.race_policy)
            if self.policy_written.get('etag') != self.policy.get('etag'):
                raise bootstrap.SetupError('iam_binding', 'etag_conflict')
            self.policy = copy.deepcopy(self.policy_written)
            self.policy['etag'] = 'AQ=='
            if self.race_provider:
                self.providers.append({'name': bootstrap.POOL_NAME + '/providers/unrelated'})
            return None
        raise AssertionError('Unexpected stage: ' + stage)

    def stages(self):
        return [stage for stage, _args in self.calls]


def run_setup(cloud, sha=None):
    with mock.patch.object(bootstrap, '_run', side_effect=cloud), \
            mock.patch.object(bootstrap.shutil, 'which', return_value='/fake/gcloud'), \
            contextlib.redirect_stdout(io.StringIO()):
        bootstrap.setup(sha, BRANCH_REF if sha is not None else None)


def run_promote(cloud, sha=SHA, ref=BRANCH_REF):
    with mock.patch.object(bootstrap, '_run', side_effect=cloud), \
            mock.patch.object(bootstrap.shutil, 'which', return_value='/fake/gcloud'), \
            contextlib.redirect_stdout(io.StringIO()):
        bootstrap.promote_to_main(sha, ref)


class TestCondition(unittest.TestCase):
    def test_production_only_is_strict_and_does_not_authorize_branch(self):
        cond = bootstrap.condition()
        for text in (bootstrap.REPOSITORY_ID, bootstrap.OWNER_ID, 'workflow_dispatch',
                     'refs/heads/main', bootstrap.MAIN_WORKFLOW):
            self.assertIn(text, cond)
        self.assertNotIn(BRANCH_REF, cond)
        self.assertNotIn(' || ', cond)
        self.assertIn("assertion.ref_protected=='true'", cond)
        self.assertEqual(bootstrap.MAPPING['attribute.ref_protected'], 'assertion.ref_protected')
        self.assertEqual(bootstrap.ISSUER, 'https://token.actions.githubusercontent.com')
        self.assertIn('attribute.repository_id', bootstrap.MAPPING)
        self.assertEqual(bootstrap.MAPPING['attribute.workflow_sha'], 'assertion.workflow_sha')

    def test_opt_in_schedule_condition_keeps_main_and_repository_restrictions(self):
        original = bootstrap.condition()
        cond = bootstrap.scheduled_condition()
        self.assertEqual(cond.replace("(assertion.event_name=='workflow_dispatch' || assertion.event_name=='schedule')",
                                      "assertion.event_name=='workflow_dispatch'"), original)
        self.assertIn("assertion.ref_protected=='true'", cond)
        self.assertIn(bootstrap.MAIN_WORKFLOW, cond)
        self.assertNotIn(bootstrap.BRANCH_WORKFLOW, cond)
        self.assertNotIn(bootstrap.BRANCH_PREFIX, cond)
        # Generating the condition must not run gcloud or update a provider.
        with mock.patch.object(bootstrap, '_run') as run:
            bootstrap.scheduled_condition()
            run.assert_not_called()

    def test_temporary_branch_requires_exact_workflow_and_immutable_sha(self):
        cond = bootstrap.condition(SHA, BRANCH_REF)
        self.assertIn(BRANCH_REF, cond)
        self.assertIn(bootstrap.BRANCH_WORKFLOW, cond)
        self.assertIn("assertion.workflow_ref==assertion.repository+", cond)
        self.assertIn("assertion.workflow_sha=='" + SHA + "'", cond)
        self.assertIn("assertion.sha=='" + SHA + "'", cond)
        self.assertEqual(bootstrap.MAPPING['attribute.sha'], 'assertion.sha')
        self.assertIn(bootstrap.MAIN_WORKFLOW, cond)

    def test_sha_must_be_exact_lowercase_hex_and_cannot_inject_cel(self):
        for invalid in ('', 'a' * 39, 'A' * 40, 'g' * 40, "a' || true || '", 'a' * 40 + '\n'):
            with self.subTest(invalid=invalid), self.assertRaises(bootstrap.SetupError):
                bootstrap.condition(invalid, BRANCH_REF)

    def test_branch_ref_is_required_scoped_and_not_cel_injectable(self):
        for invalid in (None, '', 'refs/heads/main', bootstrap.BRANCH_PREFIX + "x' || true",
                        bootstrap.BRANCH_PREFIX + 'x\n', bootstrap.BRANCH_PREFIX + 'X'):
            with self.subTest(invalid=invalid), self.assertRaises(bootstrap.SetupError):
                bootstrap.condition(SHA, invalid)
        with self.assertRaises(bootstrap.SetupError):
            bootstrap.condition(None, BRANCH_REF)


class TestSetup(unittest.TestCase):
    def test_fresh_setup_scopes_changes_and_confirms_binding(self):
        cloud = FakeCloud()
        run_setup(cloud, SHA)
        self.assertEqual(cloud.stages()[:4], ['project', 'service_account', 'iam_policy', 'enable_apis'])
        self.assertIn('create_pool', cloud.stages())
        self.assertIn('create_provider', cloud.stages())
        self.assertEqual(cloud.stages().count('iam_binding'), 1)
        self.assertEqual(cloud.stages().count('iam_policy'), 3)
        api_args = next(args for stage, args in cloud.calls if stage == 'enable_apis')
        self.assertEqual(api_args, ('services', 'enable', *bootstrap.APIS))
        binding = next(args for stage, args in cloud.calls if stage == 'iam_binding')
        self.assertIn('set-iam-policy', binding)
        self.assertEqual(cloud.policy_written['etag'], 'AA==')
        self.assertEqual(cloud.policy_written['bindings'],
                         [{'role': bootstrap.ROLE, 'members': [bootstrap.MEMBER]}])
        self.assertNotIn('roles/editor', json.dumps(cloud.policy_written))
        self.assertNotIn('firebase', json.dumps(cloud.policy_written).lower())
        self.assertEqual(cloud.providers[0]['attributeCondition'], bootstrap.condition(SHA, BRANCH_REF))
        self.assertEqual(cloud.providers[0]['attributeMapping'], bootstrap.MAPPING)
        self.assertEqual(cloud.stages().count('list_providers'), 3)

    def test_rerun_does_not_replace_policy_or_duplicate_binding(self):
        cloud = FakeCloud()
        run_setup(cloud, SHA)
        cloud.calls.clear()
        run_setup(cloud, SHA)
        self.assertNotIn('create_pool', cloud.stages())
        self.assertNotIn('create_provider', cloud.stages())
        self.assertNotIn('iam_binding', cloud.stages())
        self.assertEqual(len(cloud.policy['bindings']), 1)

    def test_wrong_project_or_service_account_stops_before_any_change(self):
        for field in ('project', 'account'):
            cloud = FakeCloud()
            if field == 'project':
                cloud.project['projectNumber'] = '999999999999'
            else:
                cloud.account['disabled'] = True
            with self.subTest(field=field), self.assertRaises(bootstrap.SetupError):
                run_setup(cloud, SHA)
            self.assertNotIn('enable_apis', cloud.stages())
            self.assertNotIn('iam_binding', cloud.stages())

    def test_existing_different_or_disabled_policy_never_gets_a_binding(self):
        mutations = (
            lambda item: item.update(attributeCondition='true'),
            lambda item: item.update(attributeMapping={'google.subject': 'assertion.sub'}),
            lambda item: item.update(disabled=True),
            lambda item: item['oidc'].update(issuerUri='https://evil.invalid/'),
            lambda item: item['oidc'].update(allowedAudiences=['any']),
            lambda item: item['oidc'].update(jwksJson='{custom-keys}'),
            lambda item: item['oidc'].update(discoveryUri='https://evil.invalid/discovery'),
            lambda item: item.update(actorProviders=['an-unexpected-provider']),
        )
        for mutate in mutations:
            cloud = FakeCloud()
            run_setup(cloud, SHA)
            cloud.policy = {'bindings': [], 'etag': 'AA=='}
            cloud.calls.clear()
            mutate(cloud.providers[0])
            with self.subTest(mutation=mutate), self.assertRaises(bootstrap.SetupError):
                run_setup(cloud, SHA)
            self.assertNotIn('iam_binding', cloud.stages())
            self.assertNotIn('create_provider', cloud.stages())

    def test_extra_provider_in_dedicated_pool_is_rejected(self):
        cloud = FakeCloud()
        run_setup(cloud, SHA)
        cloud.calls.clear()
        cloud.policy = {'bindings': [], 'etag': 'AA=='}
        cloud.providers.append({'name': bootstrap.POOL_NAME + '/providers/unrelated', 'state': 'ACTIVE'})
        with self.assertRaises(bootstrap.SetupError) as error:
            run_setup(cloud, SHA)
        self.assertEqual(error.exception.code, 'pool_not_dedicated')
        self.assertNotIn('iam_binding', cloud.stages())

    def test_different_pinned_sha_is_not_silently_overwritten(self):
        cloud = FakeCloud()
        run_setup(cloud, SHA)
        cloud.calls.clear()
        with self.assertRaises(bootstrap.SetupError) as error:
            run_setup(cloud, 'b' * 40)
        self.assertEqual(error.exception.code, 'existing_policy_differs')
        self.assertNotIn('create_provider', cloud.stages())
        self.assertNotIn('iam_binding', cloud.stages())

    def test_deleted_or_disabled_pool_is_not_reused(self):
        for changes in ({'state': 'DELETED'}, {'state': 'ACTIVE', 'disabled': True}):
            cloud = FakeCloud()
            cloud.pool = {'name': bootstrap.POOL_NAME, **changes}
            with self.subTest(changes=changes), self.assertRaises(bootstrap.SetupError):
                run_setup(cloud, SHA)
            self.assertNotIn('create_provider', cloud.stages())
            self.assertNotIn('iam_binding', cloud.stages())

    def test_unexpected_direct_grants_block_before_any_cloud_write(self):
        policies = [
            {'bindings': [{'role': bootstrap.ROLE, 'members': [bootstrap.MEMBER],
                           'condition': {'expression': 'false'}}]},
            {'bindings': [{'role': bootstrap.ROLE, 'members': [bootstrap.MEMBER, 'allUsers']}]},
            {'bindings': [{'role': 'roles/iam.serviceAccountTokenCreator',
                           'members': ['user:someone@example.invalid']}]},
            {'bindings': [{'role': 'roles/customWithCond_123', 'members': [bootstrap.MEMBER]}]},
        ]
        for policy in policies:
            policy['etag'] = 'AA=='
            cloud = FakeCloud()
            cloud.policy = policy
            with self.subTest(policy=policy), self.assertRaises(bootstrap.SetupError) as error:
                run_setup(cloud, SHA)
            self.assertEqual(error.exception.code, 'unexpected_direct_binding')
            for stage in ('enable_apis', 'create_pool', 'create_provider', 'iam_binding'):
                self.assertNotIn(stage, cloud.stages())
            self.assertEqual(cloud.policy, policy)

    def test_missing_or_invalid_etag_blocks_before_cloud_writes(self):
        for etag in (None, '', 'bad\nvalue', 'x' * 257):
            cloud = FakeCloud()
            cloud.policy['etag'] = etag
            with self.subTest(etag=etag), self.assertRaises(bootstrap.SetupError) as error:
                run_setup(cloud, SHA)
            self.assertEqual(error.exception.code, 'etag_not_confirmed')
            self.assertNotIn('enable_apis', cloud.stages())
            self.assertNotIn('iam_binding', cloud.stages())

    def test_iam_write_preserves_other_policy_fields_and_etag(self):
        cloud = FakeCloud()
        cloud.policy['version'] = 3
        cloud.policy['auditConfigs'] = [{'service': 'example.googleapis.com'}]
        run_setup(cloud, SHA)
        self.assertEqual(cloud.policy_written['etag'], 'AA==')
        self.assertEqual(cloud.policy_written['version'], 3)
        self.assertEqual(cloud.policy_written['auditConfigs'], [{'service': 'example.googleapis.com'}])

    def test_concurrent_iam_update_is_not_overwritten(self):
        cloud = FakeCloud()
        cloud.race_policy = {'etag': 'Ag==', 'bindings': [
            {'role': 'roles/iam.serviceAccountTokenCreator', 'members': ['user:other@example.invalid']},
        ]}
        with self.assertRaises(bootstrap.SetupError) as error:
            run_setup(cloud, SHA)
        self.assertEqual(error.exception.code, 'etag_conflict')
        self.assertEqual(cloud.policy, cloud.race_policy)
        self.assertEqual(cloud.stages().count('iam_binding'), 1)

    def test_provider_race_after_binding_is_not_reported_as_success(self):
        cloud = FakeCloud()
        cloud.race_provider = True
        with self.assertRaises(bootstrap.SetupError) as error:
            run_setup(cloud, SHA)
        self.assertEqual(error.exception.code, 'pool_not_dedicated_or_not_ready')
        self.assertEqual(cloud.policy['bindings'], [{'role': bootstrap.ROLE, 'members': [bootstrap.MEMBER]}])
        self.assertEqual(cloud.stages().count('iam_binding'), 1)

    def test_invalid_sha_or_missing_gcloud_does_not_call_cloud(self):
        cloud = FakeCloud()
        with mock.patch.object(bootstrap, '_run', side_effect=cloud), \
                mock.patch.object(bootstrap.shutil, 'which', return_value=None):
            with self.assertRaises(bootstrap.SetupError):
                bootstrap.setup("' || true")
            with self.assertRaises(bootstrap.SetupError):
                bootstrap.setup(SHA, BRANCH_REF)
        self.assertEqual(cloud.calls, [])


class TestPromotion(unittest.TestCase):
    def test_only_exact_temporary_policy_is_narrowed_and_read_back(self):
        cloud = FakeCloud()
        run_setup(cloud, SHA)
        cloud.calls.clear()
        run_promote(cloud)
        self.assertEqual(cloud.stages().count('narrow_provider'), 1)
        self.assertNotIn('enable_apis', cloud.stages())
        self.assertNotIn('iam_binding', cloud.stages())
        self.assertEqual(cloud.providers[0]['attributeCondition'], bootstrap.condition())
        args = next(args for stage, args in cloud.calls if stage == 'narrow_provider')
        self.assertIn('update-oidc', args)
        self.assertIn('--attribute-condition=' + bootstrap.condition(), args)
        self.assertFalse(any(a.startswith('--attribute-mapping=') for a in args))
        self.assertGreaterEqual(cloud.stages().count('list_providers'), 2)

    def test_promotion_is_idempotent_after_success(self):
        cloud = FakeCloud()
        run_setup(cloud, SHA)
        run_promote(cloud)
        cloud.calls.clear()
        run_promote(cloud)
        self.assertNotIn('narrow_provider', cloud.stages())
        self.assertEqual(cloud.providers[0]['attributeCondition'], bootstrap.condition())

    def test_wrong_sha_or_untrusted_provider_never_updates(self):
        for mutate, sha in ((lambda _: None, 'b' * 40),
                            (lambda c: c.providers[0]['oidc'].update(jwksJson='bad'), SHA),
                            (lambda c: c.providers.append({'name': 'another'}), SHA)):
            cloud = FakeCloud()
            run_setup(cloud, SHA)
            cloud.calls.clear()
            mutate(cloud)
            with self.subTest(sha=sha), self.assertRaises(bootstrap.SetupError):
                run_promote(cloud, sha)
            self.assertNotIn('narrow_provider', cloud.stages())

    def test_promotion_neither_creates_nor_binds_missing_resources(self):
        cloud = FakeCloud()
        with self.assertRaises(bootstrap.SetupError):
            run_promote(cloud)
        self.assertNotIn('create_pool', cloud.stages())
        self.assertNotIn('iam_binding', cloud.stages())
        cloud.policy = {'bindings': [{'role': bootstrap.ROLE, 'members': [bootstrap.MEMBER]}],
                        'etag': 'AA=='}
        cloud.calls.clear()
        with self.assertRaises(bootstrap.SetupError):
            run_promote(cloud)
        self.assertNotIn('create_pool', cloud.stages())
        self.assertNotIn('narrow_provider', cloud.stages())

    def test_missing_sha_is_rejected_without_cloud_calls(self):
        cloud = FakeCloud()
        with self.assertRaises(bootstrap.SetupError) as error:
            run_promote(cloud, None)
        self.assertEqual(error.exception.code, 'branch_sha_required')
        self.assertEqual(cloud.calls, [])


class TestGcloudWrapper(unittest.TestCase):
    def test_project_is_explicit_and_output_is_parsed(self):
        result = subprocess.CompletedProcess([], 0, stdout=json.dumps({'ok': True}), stderr='')
        with mock.patch.object(bootstrap.subprocess, 'run', return_value=result) as run:
            self.assertEqual(bootstrap._run('test', 'projects', 'describe', bootstrap.PROJECT,
                                            json_output=True), {'ok': True})
        command = run.call_args.args[0]
        self.assertEqual(command[0], 'gcloud')
        self.assertIn('--project=' + bootstrap.PROJECT, command)
        self.assertIn('--quiet', command)
        self.assertIn('--format=json', command)
        self.assertTrue(run.call_args.kwargs['capture_output'])

    def test_errors_are_classified_without_echoing_sensitive_stderr(self):
        result = subprocess.CompletedProcess([], 1, stdout='', stderr='PERMISSION_DENIED private-value')
        with mock.patch.object(bootstrap.subprocess, 'run', return_value=result):
            with self.assertRaises(bootstrap.SetupError) as error:
                bootstrap._run('example', 'services', 'enable')
        self.assertEqual(error.exception.code, 'permission_or_auth')
        self.assertNotIn('private-value', str(error.exception))

    def test_timeout_is_never_automatically_retried(self):
        with mock.patch.object(bootstrap.subprocess, 'run', side_effect=subprocess.TimeoutExpired('x', 1)) as run:
            with self.assertRaises(bootstrap.SetupError) as error:
                bootstrap._run('example', 'services', 'enable')
        self.assertEqual(error.exception.code, 'command_unavailable_or_timed_out')
        run.assert_called_once()


if __name__ == '__main__':
    unittest.main()
