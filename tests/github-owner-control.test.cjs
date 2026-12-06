'use strict';

// Offline only. All credentials below are generated or synthetic; no provider
// calls, GitHub secrets, workflow runs, or repository writes are performed.
const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const https = require('node:https');
const { EventEmitter } = require('node:events');
const { PassThrough } = require('node:stream');
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const SAMPLE_REPOSITORY = '965910-bit/example-repository';
process.env.GITHUB_REPOSITORY = SAMPLE_REPOSITORY;
const control = require('../scripts/github_owner_control.cjs');

const GITHUB_TOKEN = 'SYNTHETIC_GITHUB_TOKEN';
const ACCESS_TOKEN = 'SYNTHETIC_INSTALLATION_TOKEN';
const sampleKeys = crypto.generateKeyPairSync('rsa', {
  modulusLength: 2048,
  publicKeyEncoding: { type: 'spki', format: 'pem' },
  privateKeyEncoding: { type: 'pkcs8', format: 'pem' },
});
const KEY = sampleKeys.privateKey;
const owner = () => ({ id: control.OWNER_ID, type: 'User', login: '965910-bit' });
const context = () => ({
  GITHUB_ACTIONS: 'true', GITHUB_EVENT_NAME: 'workflow_dispatch', GITHUB_REF: 'refs/heads/main',
  GITHUB_RUN_ATTEMPT: '1', GITHUB_REPOSITORY_ID: String(control.REPO_ID),
  GITHUB_REPOSITORY: SAMPLE_REPOSITORY, GITHUB_WORKFLOW_REF: control.WORKFLOW_REF,
  GITHUB_TOKEN, SCM_OWNER_CONTROL_PRIVATE_KEY: KEY,
});
const environment = () => ({
  name: 'scm-owner-control', can_admins_bypass: false,
  protection_rules: [{ type: 'required_reviewers', prevent_self_review: false,
    reviewers: [{ type: 'User', reviewer: owner() }] }],
  deployment_branch_policy: { custom_branch_policies: true, protected_branches: false },
});
const policies = () => ({ total_count: 1, branch_policies: [{ type: 'branch', name: 'main' }] });
const app = () => ({
  id: control.APP_ID, client_id: control.CLIENT_ID, slug: control.APP_SLUG, owner: owner(),
  permissions: { actions: 'write', actions_variables: 'write', secrets: 'write', contents: 'write', metadata: 'read' },
});
const installation = () => ({
  id: 123456, app_id: control.APP_ID, app_slug: control.APP_SLUG,
  account: owner(), suspended_at: null, repository_selection: 'all',
  permissions: { actions: 'write', actions_variables: 'write', secrets: 'write', contents: 'write', metadata: 'read' },
});
const oneRepository = () => ({ total_count: 1,
  repositories: [{ id: control.REPO_ID, full_name: SAMPLE_REPOSITORY }] });

function fakeApi({ custom, calls = [] } = {}) {
  return async request => {
    calls.push(request);
    if (custom) {
      const answer = await custom(request, calls);
      if (answer !== undefined) return answer;
    }
    if (request.method === 'GET' && request.path === '/app') return { status: 200, data: app() };
    if (request.method === 'GET' && request.path === control.INSTALLATION_PATH) return { status: 200, data: installation() };
    if (request.method === 'GET' && request.path === control.ENV_PATH) return { status: 200, data: environment() };
    if (request.method === 'GET' && request.path.includes('/deployment-branch-policies?')) return { status: 200, data: policies() };
    if (request.method === 'POST' && request.path === '/app/installations/123456/access_tokens') {
      const name = Object.keys(request.body.permissions)[0];
      return { status: 201, data: { token: ACCESS_TOKEN, permissions: { [name]: 'read', metadata: 'read' } } };
    }
    if (request.method === 'GET' && request.path === control.REPOSITORIES_PATH) return { status: 200, data: oneRepository() };
    if (request.method === 'HEAD' && Object.values(control.PROBES).includes(request.path)) return { status: 200, data: null };
    if (request.method === 'DELETE' && request.path === '/installation/token') return { status: 204, data: null };
    throw new Error('unexpected fake request');
  };
}

function assertClean(value) {
  const text = JSON.stringify(value);
  for (const secret of [KEY, ACCESS_TOKEN, GITHUB_TOKEN, 'SENSITIVE_SERVER_RESPONSE', 'SENSITIVE_VARIABLE_VALUE']) {
    assert.equal(text.includes(secret), false, 'sensitive value must not appear in diagnostic output');
  }
}

test('execution context requires the exact repository, workflow, main, manual event and first attempt', () => {
  assert.equal(control.validRepositoryName(SAMPLE_REPOSITORY), true);
  for (const bad of ['other/repo', '965910-bit/..', '965910-bit/.',
    '965910-bit/name?leak=1', '965910-bit/repo/extra', '965910-bit/repo#fragment',
    '965910-bit/%2e%2e']) assert.equal(control.validRepositoryName(bad), false);
  assert.equal(control.validContext(context()), true);
  const variants = [
    ['GITHUB_ACTIONS', 'false'], ['GITHUB_EVENT_NAME', 'pull_request'], ['GITHUB_EVENT_NAME', 'schedule'],
    ['GITHUB_REF', 'refs/heads/feature'], ['GITHUB_REF', 'refs/tags/main'], ['GITHUB_RUN_ATTEMPT', '2'],
    ['GITHUB_REPOSITORY_ID', '1'], ['GITHUB_REPOSITORY', 'other/fork'], ['GITHUB_WORKFLOW_REF', 'some/other.yml@refs/heads/main'],
  ];
  for (const [key, value] of variants) assert.equal(control.validContext({ ...context(), [key]: value }), false, key);
});

test('network allowlist restricts paths, HTTP methods, repository and token permission', () => {
  const body = { repository_ids: [control.REPO_ID], permissions: { actions_variables: 'read' } };
  const post = '/app/installations/123456/access_tokens';
  assert.equal(control.permittedRequest('POST', post, body), true);
  for (const [method, url, payload] of [
    ['POST', post, { ...body, permissions: {} }],
    ['POST', post, { ...body, permissions: { actions: 'write' } }],
    ['POST', post, { ...body, permissions: { actions: 'read', secrets: 'read' } }],
    ['POST', post, { ...body, permissions: { administration: 'read' } }],
    ['POST', post, { ...body, repository_ids: [control.REPO_ID, 42] }],
    ['POST', post, { ...body, repository_ids: [42] }],
    ['POST', post, { ...body, repositories: ['another'] }],
    ['POST', '/app/installations/0/access_tokens', body],
    ['POST', '/app/installations/1/../../access_tokens', body],
    ['GET', 'https://attacker.example/app', undefined],
    ['GET', '/repos/965910-bit/other/installation', undefined],
    ['GET', control.PROBES.actions, undefined],
    ['DELETE', `/repos/${SAMPLE_REPOSITORY}`, undefined],
    ['PATCH', control.INSTALLATION_PATH, undefined],
  ]) assert.equal(control.permittedRequest(method, url, payload), false, `${method} ${url}`);
  assert.equal(control.permittedRequest('GET', '/app', undefined), true);
  assert.equal(control.permittedRequest('HEAD', control.PROBES.secrets, undefined), true);
  assert.equal(control.permittedRequest('DELETE', '/installation/token', undefined), true);
});

test('environment requires the owner alone, no bypass and exactly the main branch', () => {
  assert.equal(control.environmentPolicy(environment(), policies()), 'confirmed');
  const badEnvironments = [
    null,
    { ...environment(), name: 'other' },
    { ...environment(), can_admins_bypass: true },
    { ...environment(), can_admins_bypass: undefined },
    { ...environment(), protection_rules: [] },
    { ...environment(), protection_rules: [{ type: 'required_reviewers', reviewers: [] }] },
    { ...environment(), protection_rules: [{ type: 'required_reviewers', reviewers: [{ type: 'Team', reviewer: owner() }] }] },
    { ...environment(), protection_rules: [{ type: 'required_reviewers', reviewers: [{ type: 'User', reviewer: { ...owner(), id: 1 } }] }] },
    { ...environment(), protection_rules: [{ type: 'required_reviewers', reviewers: [{ type: 'User', reviewer: owner() }, { type: 'User', reviewer: owner() }] }] },
    { ...environment(), deployment_branch_policy: null },
    { ...environment(), deployment_branch_policy: { custom_branch_policies: false, protected_branches: true } },
  ];
  for (const item of badEnvironments) assert.notEqual(control.environmentPolicy(item, policies()), 'confirmed');
  for (const item of [null, { total_count: 2, branch_policies: policies().branch_policies },
    { total_count: 1, branch_policies: [{ type: 'tag', name: 'main' }] },
    { total_count: 1, branch_policies: [{ type: 'branch', name: '*' }] },
    { total_count: 1, branch_policies: [{ type: 'branch', name: 'feature' }] }]) {
    assert.notEqual(control.environmentPolicy(environment(), item), 'confirmed');
  }
});

test('guard reads only fixed settings, never receives or uses the App key', async () => {
  const calls = [];
  const result = await control.guard(context(), fakeApi({ calls }));
  assert.deepEqual(result, { ok: true, code: 'confirmed' });
  assert.equal(calls.length, 2);
  assert.ok(calls.every(x => x.method === 'GET' && x.token === GITHUB_TOKEN && x.body === undefined));
  assertClean(result);
  const blockedCalls = [];
  assert.equal((await control.guard({ ...context(), GITHUB_REF: 'refs/heads/feature' }, fakeApi({ calls: blockedCalls }))).code, 'context_blocked');
  assert.equal(blockedCalls.length, 0);
  const invalid = await control.guard(context(), fakeApi({ custom: req => req.path === control.ENV_PATH ? { status: 404, data: 'SENSITIVE_SERVER_RESPONSE' } : undefined }));
  assert.deepEqual(invalid, { ok: false, code: 'environment_http_404' });
  assertClean(invalid);
  const error = await control.guard(context(), async () => { throw new Error(KEY); });
  assert.deepEqual(error, { ok: false, code: 'environment_check_unavailable' });
  assertClean(error);
});

test('JWT uses RS256, the correct client ID, a short lifetime and a real RSA signature', () => {
  const jwt = control.appJwt(KEY, 1000);
  const [h, p, s] = jwt.split('.');
  assert.deepEqual(JSON.parse(Buffer.from(h, 'base64url')), { alg: 'RS256', typ: 'JWT' });
  assert.deepEqual(JSON.parse(Buffer.from(p, 'base64url')), { iat: 940, exp: 1480, iss: control.CLIENT_ID });
  assert.equal(crypto.verify('RSA-SHA256', Buffer.from(`${h}.${p}`), sampleKeys.publicKey, Buffer.from(s, 'base64url')), true);
  assert.throws(() => control.appJwt('not a key', 1000));
  const weak = crypto.generateKeyPairSync('rsa', { modulusLength: 1024, privateKeyEncoding: { type: 'pkcs8', format: 'pem' },
    publicKeyEncoding: { type: 'spki', format: 'pem' } });
  assert.throws(() => control.appJwt(weak.privateKey, 1000));
});

test('identity checks distinguish the owner app from the Arena app and other installations', () => {
  assert.equal(control.validApp(app()), true);
  assert.equal(control.validInstallation(installation()), true);
  for (const invalid of [{ ...app(), id: 4187077 }, { ...app(), slug: 'arena-ai-coding-agent' },
    { ...app(), client_id: 'other' }, { ...app(), owner: { ...owner(), id: 1 } },
    { ...app(), permissions: null }]) assert.equal(control.validApp(invalid), false);
  for (const invalid of [{ ...installation(), app_id: 4187077 }, { ...installation(), app_slug: 'other' },
    { ...installation(), id: -1 }, { ...installation(), account: { ...owner(), type: 'Organization' } },
    { ...installation(), suspended_at: '2026-01-01' }, { ...installation(), repository_selection: 'unexpected' },
    { ...installation(), permissions: null }]) assert.equal(control.validInstallation(invalid), false);
});

test('token scope is explicitly checked and unrelated or write permissions are rejected', () => {
  assert.equal(control.tokenPermissionsAreNarrow({ permissions: { actions: 'read', metadata: 'read' } }, 'actions'), true);
  for (const value of [null, { permissions: {} }, { permissions: { actions: 'write' } },
    { permissions: { actions: 'read', secrets: 'read' } },
    { permissions: { actions: 'read', metadata: 'write' } }]) {
    assert.equal(control.tokenPermissionsAreNarrow(value, 'actions'), false);
  }
  assert.equal(control.singleRepository(oneRepository()), true);
  assert.equal(control.singleRepository({ ...oneRepository(), total_count: 2 }), false);
  assert.equal(control.singleRepository({ total_count: 1, repositories: [{ id: 1, full_name: 'wrong/repo' }] }), false);
});

test('full diagnostic requests three independent read-only tokens, checks one repo, probes and revokes each', async () => {
  const calls = [];
  const result = await control.diagnose(context(), fakeApi({ calls }), 1000);
  assert.equal(result.ok, true);
  assert.ok(result.lines.includes('installation_repository_selection=all'));
  assert.ok(result.lines.includes('probe_actions=confirmed_read; revocation=confirmed_or_not_issued'));
  assert.ok(result.lines.includes('probe_secrets=confirmed_read; revocation=confirmed_or_not_issued'));
  assert.ok(result.lines.includes('probe_actions_variables=confirmed_read; revocation=confirmed_or_not_issued'));
  assert.ok(result.lines.includes('user_organization_enterprise_and_google_yandex_telegram_access=not_tested'));
  const minted = calls.filter(x => x.method === 'POST');
  assert.equal(minted.length, 3);
  assert.deepEqual(minted.map(x => x.body), [
    { repository_ids: [control.REPO_ID], permissions: { actions: 'read' } },
    { repository_ids: [control.REPO_ID], permissions: { secrets: 'read' } },
    { repository_ids: [control.REPO_ID], permissions: { actions_variables: 'read' } },
  ]);
  assert.equal(calls.filter(x => x.method === 'HEAD').length, 3);
  assert.equal(calls.filter(x => x.method === 'DELETE').length, 3);
  assert.ok(calls.every(x => control.permittedRequest(x.method, x.path, x.body)));
  assertClean(result);
});

test('identity mismatch stops before minting tokens, even if the API returns plausible data', async () => {
  const calls = [];
  const result = await control.diagnose(context(), fakeApi({ calls, custom: req => req.path === '/app' ?
    { status: 200, data: { ...app(), id: 4187077, raw: 'SENSITIVE_SERVER_RESPONSE' } } : undefined }), 1000);
  assert.deepEqual(result, { ok: false, lines: ['app_identity_unconfirmed'] });
  assert.equal(calls.length, 1);
  assertClean(result);
});

test('unlisted or unrecognized grants are skipped without attempting broad fallback tokens', async () => {
  const calls = [];
  const result = await control.diagnose(context(), fakeApi({ calls, custom: req => req.path === control.INSTALLATION_PATH ?
    { status: 200, data: { ...installation(), permissions: { actions: 'write', secrets: 'malicious', metadata: 'read' } } } : undefined }), 1000);
  assert.equal(result.ok, false);
  assert.ok(result.lines.includes('probe_secrets=skipped_unrecognized'));
  assert.ok(result.lines.includes('probe_actions_variables=skipped_not_listed'));
  assert.equal(calls.filter(x => x.method === 'POST').length, 1);
  assertClean(result);
});

test('unexpected token permissions or repository scope never reach the capability endpoint and are revoked', async () => {
  const calls1 = [];
  const broad = await control.probe('actions', 123456, 'synthetic-jwt', fakeApi({ calls: calls1, custom: req => req.method === 'POST' ?
    { status: 201, data: { token: ACCESS_TOKEN, permissions: { actions: 'read', contents: 'write' } } } : undefined }));
  assert.deepEqual(broad, { code: 'token_permissions_unconfirmed', revoked: true, stop: false });
  assert.deepEqual(calls1.map(x => x.method), ['POST', 'DELETE']);
  const calls2 = [];
  const scope = await control.probe('actions', 123456, 'synthetic-jwt', fakeApi({ calls: calls2, custom: req => req.path === control.REPOSITORIES_PATH ?
    { status: 200, data: { ...oneRepository(), total_count: 2 } } : undefined }));
  assert.deepEqual(scope, { code: 'token_scope_unconfirmed', revoked: true, stop: false });
  assert.deepEqual(calls2.map(x => x.method), ['POST', 'GET', 'DELETE']);
  assertClean([broad, scope]);
});

test('unconfirmed token issuance or revocation stops the remaining probes without logging secrets', async () => {
  for (const failure of ['issue', 'revoke', 'invalid', 'server_error']) {
    const calls = [];
    const result = await control.diagnose(context(), fakeApi({ calls, custom: req => {
      if (failure === 'issue' && req.method === 'POST') throw new Error(`SENSITIVE_SERVER_RESPONSE ${KEY}`);
      if (failure === 'revoke' && req.method === 'DELETE') return { status: 500, data: 'SENSITIVE_SERVER_RESPONSE' };
      if (failure === 'invalid' && req.method === 'POST') return { status: 201, data: { token: '', permissions: {} } };
      if (failure === 'server_error' && req.method === 'POST') return { status: 500, data: 'SENSITIVE_SERVER_RESPONSE' };
      return undefined;
    } }), 1000);
    assert.equal(result.ok, false);
    assert.ok(result.lines.includes('remaining_probes=not_run'));
    assert.equal(calls.filter(x => x.method === 'POST').length, 1);
    assertClean(result);
  }
});

test('HTTP client uses the fixed GitHub host, refuses redirects, caps response and rejects header injection', async t => {
  const original = https.request;
  t.after(() => { https.request = original; });
  let sent;
  let status = 302;
  let responseBody = 'SENSITIVE_SERVER_RESPONSE';
  https.request = (options, callback) => {
    sent = options;
    const request = new EventEmitter();
    request.setTimeout = () => request;
    request.write = () => {};
    request.end = () => {
      const response = new PassThrough();
      response.statusCode = status;
      callback(response);
      response.end(responseBody);
    };
    request.destroy = error => request.emit('error', error);
    return request;
  };
  const redirect = await control.requestGitHub({ method: 'GET', path: '/app', token: 'synthetic-jwt' });
  assert.deepEqual(redirect, { status: 302, data: null });
  assert.equal(sent.hostname, 'api.github.com');
  assert.equal(sent.protocol, 'https:');
  assert.equal(sent.port, 443);
  assert.equal(sent.path, '/app');
  assert.equal(sent.agent, false);
  status = 200;
  responseBody = 'x'.repeat(control.MAX_RESPONSE + 1);
  await assert.rejects(control.requestGitHub({ method: 'GET', path: '/app', token: 'synthetic-jwt' }));
  await assert.rejects(control.requestGitHub({ method: 'GET', path: '/app', token: 'x\r\nInjected: value' }));
  await assert.rejects(control.requestGitHub({ method: 'GET', path: 'https://example.com/app', token: 'x' }));
});

test('workflow has no automatic triggers, arbitrary commands, artifacts, or repository-level app key', () => {
  const root = path.join(__dirname, '..');
  const workflow = fs.readFileSync(path.join(root, '.github/workflows/scm-owner-control.yml'), 'utf8');
  assert.match(workflow, /workflow_dispatch:/);
  assert.doesNotMatch(workflow, /\n\s*(schedule|push|pull_request|workflow_run):/);
  assert.match(workflow, /environment: scm-owner-control/);
  assert.match(workflow, /github\.repository_id == '1102759388'/);
  assert.match(workflow, /github\.run_attempt == '1'/);
  assert.match(workflow, /needs: guard/);
  assert.match(workflow, /persist-credentials: false/g);
  assert.equal((workflow.match(/secrets\.SCM_OWNER_CONTROL_PRIVATE_KEY/g) || []).length, 1);
  assert.doesNotMatch(workflow, /SCM_PUBLICATION_APP_PRIVATE_KEY|actions\/upload-artifact|actions\/create-github-app-token|id-token: write/);
  assert.equal((workflow.match(/node scripts\/github_owner_control\.cjs/g) || []).length, 2);
  assert.doesNotMatch(workflow, /\b(actions|contents|pull-requests|issues): write/);
});

test('CLI blocks invalid context and emits no private key or token', () => {
  const script = path.join(__dirname, '..', 'scripts', 'github_owner_control.cjs');
  const result = spawnSync(process.execPath, [script, 'diagnose'], {
    encoding: 'utf8', env: { ...context(), GITHUB_REF: 'refs/heads/feature' },
  });
  assert.equal(result.status, 1);
  assert.match(result.stdout, /context_blocked/);
  assertClean(result.stdout + result.stderr);
});
