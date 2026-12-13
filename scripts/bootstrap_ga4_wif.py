#!/usr/bin/env python3
"""One-time Google Cloud Shell setup for the dedicated GA4 GitHub identity.

Enables the needed APIs, creates a *dedicated* WIF pool/provider if missing,
verifies their exact trust policy, and adds one service-account IAM binding.
It does not grant GA4 access, create keys, alter Firebase, write GitHub secrets,
or change GA4 settings. Existing conflicting resources are never overwritten.
The optional branch probe is pinned to an immutable workflow commit.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile

PROJECT = 'my-portfolio-analytics-d36ff'
PROJECT_NUMBER = '321281212756'
SERVICE_ACCOUNT = 'github-ga4-automation@' + PROJECT + '.iam.gserviceaccount.com'
POOL = 'scm-ga4-github'
PROVIDER = 'scm-ga4-github'
POOL_NAME = 'projects/' + PROJECT_NUMBER + '/locations/global/workloadIdentityPools/' + POOL
PROVIDER_NAME = POOL_NAME + '/providers/' + PROVIDER
REPOSITORY_ID = '1102759388'
OWNER_ID = '243865161'
MAIN_WORKFLOW = '/.github/workflows/analytics-ga4-wif.yml@refs/heads/main'
BRANCH_PREFIX = 'refs/heads/arena/7898143a-'
BRANCH_WORKFLOW = '/.github/workflows/analytics-ga4-users-probe.yml@'
BRANCH_PATTERN = re.compile(re.escape(BRANCH_PREFIX) + r'[a-z0-9][a-z0-9-]{0,78}\Z')
# Match the issuer in GitHub's public OIDC discovery document exactly.
ISSUER = 'https://token.actions.githubusercontent.com'
MEMBER = 'principalSet://iam.googleapis.com/' + POOL_NAME + '/attribute.repository_id/' + REPOSITORY_ID
ROLE = 'roles/iam.workloadIdentityUser'
MAPPING = {
    'google.subject': 'assertion.sub',
    'attribute.repository': 'assertion.repository',
    'attribute.repository_id': 'assertion.repository_id',
    'attribute.repository_owner_id': 'assertion.repository_owner_id',
    'attribute.ref': 'assertion.ref',
    'attribute.ref_protected': 'assertion.ref_protected',
    'attribute.event_name': 'assertion.event_name',
    'attribute.workflow_ref': 'assertion.workflow_ref',
    'attribute.workflow_sha': 'assertion.workflow_sha',
    'attribute.sha': 'assertion.sha',
}
APIS = (
    'iam.googleapis.com', 'iamcredentials.googleapis.com', 'sts.googleapis.com',
    'analyticsadmin.googleapis.com', 'analyticsdata.googleapis.com',
)


class SetupError(Exception):
    def __init__(self, stage, code):
        super().__init__(code)
        self.stage = stage
        self.code = code


def condition(branch_sha=None, branch_ref=None):
    if branch_sha is not None and (not isinstance(branch_sha, str)
                                   or not re.fullmatch(r'[0-9a-f]{40}', branch_sha)):
        raise SetupError('arguments', 'invalid_branch_sha')
    if branch_sha is None and branch_ref is not None:
        raise SetupError('arguments', 'branch_sha_required')
    if branch_sha is not None and (not isinstance(branch_ref, str)
                                   or not BRANCH_PATTERN.fullmatch(branch_ref)):
        raise SetupError('arguments', 'invalid_branch_ref')
    # The signed repository claim supplies the name, while immutable IDs below
    # authorize the identity. Neither user input can inject CEL into a policy.
    main = ("(assertion.ref=='refs/heads/main' && assertion.ref_protected=='true'"
            + " && assertion.workflow_ref==assertion.repository+'" + MAIN_WORKFLOW + "')")
    branches = main
    if branch_sha:
        branches += (" || (assertion.ref=='" + branch_ref
                     + "' && assertion.workflow_ref==assertion.repository+'" + BRANCH_WORKFLOW
                     + "'+assertion.ref && assertion.workflow_sha=='" + branch_sha
                     + "' && assertion.sha=='" + branch_sha + "')")
    return ("assertion.repository_owner_id=='" + OWNER_ID
            + "' && assertion.repository_id=='" + REPOSITORY_ID
            + "' && assertion.event_name=='workflow_dispatch' && (" + branches + ')')


def scheduled_condition():
    """Build, but never apply, the separately approved main-only schedule policy.

    The existing setup and promotion commands continue to require the original
    dispatch-only condition; they reject an already changed provider rather than
    silently changing it. No temporary branch is included in this policy.
    """
    original = "assertion.event_name=='workflow_dispatch'"
    replacement = "(assertion.event_name=='workflow_dispatch' || assertion.event_name=='schedule')"
    current = condition()
    if current.count(original) != 1:
        raise SetupError('arguments', 'unexpected_condition')
    return current.replace(original, replacement, 1)


def _run(stage, *args, json_output=False):
    command = ['gcloud', *args, '--project=' + PROJECT, '--quiet']
    if json_output:
        command.append('--format=json')
    try:
        result = subprocess.run(command, text=True, capture_output=True, timeout=600, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise SetupError(stage, 'command_unavailable_or_timed_out') from None
    if result.returncode != 0:
        # Do not print stderr: it can include account or environment details.
        details = result.stderr.lower()
        reason = ('permission_or_auth' if any(item in details for item in
                  ('permission_denied', 'permission denied', 'not authorized', 'unauthenticated'))
                  else 'command_failed_or_outcome_uncertain')
        raise SetupError(stage, reason)
    if not json_output:
        return None
    if len(result.stdout) > 4 * 1024 * 1024:
        raise SetupError(stage, 'invalid_response')
    try:
        return json.loads(result.stdout)
    except (ValueError, RecursionError):
        raise SetupError(stage, 'invalid_response') from None


def _project_and_account():
    project = _run('project', 'projects', 'describe', PROJECT, json_output=True)
    if (not isinstance(project, dict) or project.get('projectId') != PROJECT
            or str(project.get('projectNumber', '')) != PROJECT_NUMBER
            or project.get('lifecycleState', 'ACTIVE') != 'ACTIVE'):
        raise SetupError('project', 'project_identity_mismatch')
    account = _run('service_account', 'iam', 'service-accounts', 'describe', SERVICE_ACCOUNT,
                   json_output=True)
    if (not isinstance(account, dict) or account.get('email') != SERVICE_ACCOUNT
            or account.get('projectId') != PROJECT or account.get('disabled', False) is not False):
        raise SetupError('service_account', 'service_account_not_confirmed')


def _pool(*, create=True):
    pools = _run('list_pools', 'iam', 'workload-identity-pools', 'list',
                 '--location=global', '--show-deleted', json_output=True)
    if not isinstance(pools, list) or any(not isinstance(pool, dict) for pool in pools):
        raise SetupError('list_pools', 'invalid_response')
    found = [pool for pool in pools if pool.get('name') == POOL_NAME]
    if len(found) > 1:
        raise SetupError('pool', 'ambiguous_existing_pool')
    if not found and not create:
        raise SetupError('pool', 'existing_pool_not_found')
    if not found:
        _run('create_pool', 'iam', 'workload-identity-pools', 'create', POOL,
             '--location=global', '--display-name=SCM GA4 GitHub')
        found = [_run('read_pool', 'iam', 'workload-identity-pools', 'describe', POOL,
                      '--location=global', json_output=True)]
    pool = found[0]
    if (not isinstance(pool, dict) or pool.get('name') != POOL_NAME
            or pool.get('state') != 'ACTIVE' or pool.get('disabled', False) is not False):
        raise SetupError('pool', 'existing_pool_not_usable')


def _providers():
    providers = _run('list_providers', 'iam', 'workload-identity-pools', 'providers', 'list',
                     '--location=global', '--workload-identity-pool=' + POOL,
                     '--show-deleted', json_output=True)
    if not isinstance(providers, list) or any(not isinstance(item, dict) for item in providers):
        raise SetupError('list_providers', 'invalid_response')
    return providers


def _verify_provider(provider, expected_condition):
    if not isinstance(provider, dict):
        raise SetupError('provider', 'invalid_response')
    oidc = provider.get('oidc')
    if (provider.get('name') != PROVIDER_NAME or provider.get('state') != 'ACTIVE'
            or provider.get('disabled', False) is not False or not isinstance(oidc, dict)
            or provider.get('actorProviders', []) != []
            or oidc.get('issuerUri') != ISSUER or oidc.get('allowedAudiences', []) != []
            # Custom keys or discovery could validate tokens not issued by GitHub.
            or oidc.get('jwksJson', '') != '' or oidc.get('discoveryUri', '') != ''
            or provider.get('attributeMapping') != MAPPING
            or provider.get('attributeCondition') != expected_condition):
        raise SetupError('provider', 'existing_policy_differs')


def _verify_single_provider(expected_condition):
    providers = _providers()
    if len(providers) != 1:
        raise SetupError('provider', 'pool_not_dedicated_or_not_ready')
    _verify_provider(providers[0], expected_condition)


def _provider(expected_condition):
    providers = _providers()
    # An impersonation principalSet is pool-wide; another provider in this
    # pool could otherwise issue the same mapped repository attribute.
    if any(item.get('name') != PROVIDER_NAME for item in providers) or len(providers) > 1:
        raise SetupError('provider', 'pool_not_dedicated')
    if not providers:
        mappings = ','.join(key + '=' + value for key, value in MAPPING.items())
        _run('create_provider', 'iam', 'workload-identity-pools', 'providers', 'create-oidc',
             PROVIDER, '--location=global', '--workload-identity-pool=' + POOL,
             '--issuer-uri=' + ISSUER, '--attribute-mapping=' + mappings,
             '--attribute-condition=' + expected_condition)
    # Always re-list before granting impersonation, including on the first run.
    _verify_single_provider(expected_condition)


def _iam_policy():
    return _run('iam_policy', 'iam', 'service-accounts', 'get-iam-policy', SERVICE_ACCOUNT,
                json_output=True)


def _has_binding(policy):
    """Require an empty or exclusive direct policy; inherited access is separate."""
    if not isinstance(policy, dict) or not isinstance(policy.get('bindings', []), list):
        raise SetupError('iam_policy', 'invalid_response')
    etag = policy.get('etag')
    if not isinstance(etag, str) or not re.fullmatch(r'[A-Za-z0-9_+/=-]{1,256}', etag):
        raise SetupError('iam_policy', 'etag_not_confirmed')
    bindings = policy.get('bindings', [])
    if not bindings:
        return False
    if any(not isinstance(binding, dict) or not isinstance(binding.get('members'), list)
           for binding in bindings):
        raise SetupError('iam_policy', 'invalid_response')
    if (len(bindings) != 1 or bindings[0].get('role') != ROLE
            or bindings[0].get('condition') is not None or bindings[0]['members'] != [MEMBER]):
        # Do not silently coexist with or modify unexpected direct grants.
        # This cannot enumerate inherited, project, organization, or custom access.
        raise SetupError('iam_policy', 'unexpected_direct_binding')
    return True


def _bind():
    policy = _iam_policy()
    if not _has_binding(policy):
        # set-iam-policy is a full replacement, so preserve every other field
        # and the just-validated etag. Google rejects a concurrent policy change
        # rather than silently adding our binding beside unexpected grants.
        updated = dict(policy)
        updated['bindings'] = [{'role': ROLE, 'members': [MEMBER]}]
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', suffix='.json') as file:
            json.dump(updated, file)
            file.flush()
            _run('iam_binding', 'iam', 'service-accounts', 'set-iam-policy', SERVICE_ACCOUNT,
                 file.name)
    if not _has_binding(_iam_policy()):
        raise SetupError('iam_binding', 'binding_not_confirmed')


def setup(branch_sha=None, branch_ref=None):
    expected_condition = condition(branch_sha, branch_ref)
    if not shutil.which('gcloud'):
        raise SetupError('preflight', 'gcloud_not_found')
    # Check the project number and dedicated service account before changing
    # anything. The project number was observed in the site's Firebase config,
    # but is treated as unconfirmed until Cloud returns an exact match.
    _project_and_account()
    _has_binding(_iam_policy())  # Reject unexpected direct grants before writes.
    print('Проект и отдельная сервисная учётная запись подтверждены.', flush=True)
    _run('enable_apis', 'services', 'enable', *APIS)
    _pool()
    _provider(expected_condition)
    _bind()
    # A provider could have been added or modified while the binding was set.
    # There is no atomic transaction across these resources; detect a mismatch
    # and stop instead of reporting a safe setup. Do not delete others' grants.
    _verify_single_provider(expected_condition)
    print('Cloud WIF настроен и проверен. Ключи и GitHub Secrets не создавались.')
    print('Доступ Editor в GA4 и работа GitHub ещё требуют отдельной проверки; настройки GA4 не менялись.')


def promote_to_main(branch_sha, branch_ref):
    """Remove only the exact temporary branch condition, never widen trust."""
    if branch_sha is None:
        raise SetupError('arguments', 'branch_sha_required')
    temporary_condition = condition(branch_sha, branch_ref)
    main_condition = condition()
    if not shutil.which('gcloud'):
        raise SetupError('preflight', 'gcloud_not_found')
    _project_and_account()
    if not _has_binding(_iam_policy()):
        raise SetupError('iam_policy', 'binding_not_confirmed')
    _pool(create=False)
    providers = _providers()
    if len(providers) != 1 or providers[0].get('name') != PROVIDER_NAME:
        raise SetupError('provider', 'pool_not_dedicated_or_not_ready')
    current_condition = providers[0].get('attributeCondition')
    if current_condition not in (temporary_condition, main_condition):
        raise SetupError('provider', 'existing_policy_differs')
    _verify_provider(providers[0], current_condition)
    if current_condition == temporary_condition:
        # A timeout may mean the update succeeded. A rerun only accepts the
        # exact temporary or main-only policy and therefore remains narrow.
        _run('narrow_provider', 'iam', 'workload-identity-pools', 'providers', 'update-oidc',
             PROVIDER, '--location=global', '--workload-identity-pool=' + POOL,
             '--attribute-condition=' + main_condition)
    providers = _providers()
    if len(providers) != 1:
        raise SetupError('provider', 'pool_not_dedicated_or_not_ready')
    _verify_provider(providers[0], main_condition)
    if not _has_binding(_iam_policy()):
        raise SetupError('iam_policy', 'binding_not_confirmed')
    print('Временный доступ ветки отключён: WIF разрешает только workflow в main.')
    print('Ранее выданные токены сохраняют силу до истечения своего срока.')


def main(argv=None):
    parser = argparse.ArgumentParser(description='Подключить GA4 к GitHub без ключа сервисной учётной записи.')
    parser.add_argument('--branch-sha', help='Полный SHA временной проверки ветки.')
    parser.add_argument('--branch-ref', help='Полный ref той же ветки (refs/heads/...).')
    parser.add_argument('--production-only', action='store_true',
                        help='Убрать временный доступ; нужны прежние --branch-sha и --branch-ref.')
    args = parser.parse_args(argv)
    try:
        if args.production_only:
            promote_to_main(args.branch_sha, args.branch_ref)
        else:
            setup(args.branch_sha, args.branch_ref)
        return 0
    except SetupError as error:
        print('Настройка остановлена: этап=' + error.stage + '; причина=' + error.code + '.', file=sys.stderr)
        print('Возможно, часть Cloud-ресурсов уже создана; повтор не перезаписывает чужую политику.', file=sys.stderr)
        print('Не присылайте ключи или токены. Сообщите только этап и причину.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
