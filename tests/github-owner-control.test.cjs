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
const pagesHealth = require('../scripts/pages_owner_health.cjs');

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

// The separate Pages diagnostic is offline here. Its temporary token must be
// write-scoped because GitHub requires that for the health GET, but the network
// allowlist must still prohibit all Pages/domain/configuration mutations.
const pagesContext = () => ({
  ...context(), GITHUB_WORKFLOW_REF: pagesHealth.WORKFLOW_REF,
  GITHUB_REPOSITORY_OWNER_ID: String(control.OWNER_ID),
  GITHUB_SHA: 'a'.repeat(40), SCM_PAGES_WORKFLOW_SHA: 'a'.repeat(40),
});
const pagesApp = () => ({ ...app(), permissions: { ...app().permissions, administration: 'write', pages: 'write' } });
const pagesInstallation = () => ({ ...installation(), permissions: {
  ...installation().permissions, administration: 'write', pages: 'write',
} });
const pagesSettings = () => ({
  cname: 'scm-news.ru', https_enforced: true,
  https_certificate: { state: 'approved', domains: ['scm-news.ru'] },
});
const healthResponse = () => ({
  domain: { host: 'scm-news.ru', dns_resolves: true, is_valid: true,
    responds_to_https: true, is_https_eligible: true, reason: null, https_error: null, caa_error: null },
  alt_domain: { host: 'www.scm-news.ru', dns_resolves: true, has_cname_record: true,
    is_cname_to_github_user_domain: true, is_valid: true, responds_to_https: false,
    https_error: 'CertificateMismatch', reason: null, caa_error: null },
  raw: 'SENSITIVE_SERVER_RESPONSE',
});
function fakePagesApi({ custom, calls = [] } = {}) {
  return async request => {
    calls.push(request);
    if (custom) {
      const answer = await custom(request, calls);
      if (answer !== undefined) return answer;
    }
    if (request.method === 'GET' && request.path === pagesHealth.ENV_PATH) return { status: 200, data: environment() };
    if (request.method === 'GET' && request.path === pagesHealth.POLICIES_PATH) return { status: 200, data: policies() };
    if (request.method === 'GET' && request.path === '/app') return { status: 200, data: pagesApp() };
    if (request.method === 'GET' && request.path === pagesHealth.INSTALLATION_PATH) return { status: 200, data: pagesInstallation() };
    if (request.method === 'POST' && request.path === '/app/installations/123456/access_tokens') {
      return { status: 201, data: { token: ACCESS_TOKEN,
        permissions: { administration: 'write', pages: 'write', metadata: 'read' } } };
    }
    if (request.method === 'GET' && request.path === pagesHealth.REPOSITORIES_PATH) return { status: 200, data: oneRepository() };
    if (request.method === 'GET' && request.path === pagesHealth.PAGES_PATH) return { status: 200, data: pagesSettings() };
    if (request.method === 'GET' && request.path === pagesHealth.HEALTH_PATH) return { status: 200, data: healthResponse() };
    if (request.method === 'DELETE' && request.path === '/installation/token') return { status: 204, data: null };
    throw new Error('unexpected fake Pages request');
  };
}

test('Pages health requires the exact owner, repository, immutable workflow SHA, main and first manual attempt', () => {
  assert.equal(pagesHealth.validContext(pagesContext()), true);
  for (const [key, value] of [
    ['GITHUB_ACTIONS', 'false'], ['GITHUB_EVENT_NAME', 'push'], ['GITHUB_REF', 'refs/heads/feature'],
    ['GITHUB_RUN_ATTEMPT', '2'], ['GITHUB_REPOSITORY_ID', '1'], ['GITHUB_REPOSITORY_OWNER_ID', '1'],
    ['GITHUB_REPOSITORY', 'other/repo'], ['GITHUB_WORKFLOW_REF', control.WORKFLOW_REF],
    ['GITHUB_SHA', 'b'.repeat(40)], ['SCM_PAGES_WORKFLOW_SHA', 'c'.repeat(40)], ['GITHUB_SHA', 'invalid'],
  ]) assert.equal(pagesHealth.validContext({ ...pagesContext(), [key]: value }), false, key);
});

test('Pages health allowlist permits only the fixed GETs, narrow token creation and token revocation', () => {
  const path = '/app/installations/123456/access_tokens';
  const body = { repository_ids: [control.REPO_ID], permissions: { administration: 'write', pages: 'write' } };
  assert.equal(pagesHealth.permittedRequest('POST', path, body), true);
  for (const url of ['/app', pagesHealth.ENV_PATH, pagesHealth.POLICIES_PATH, pagesHealth.INSTALLATION_PATH,
    pagesHealth.REPOSITORIES_PATH, pagesHealth.PAGES_PATH, pagesHealth.HEALTH_PATH]) {
    assert.equal(pagesHealth.permittedRequest('GET', url, undefined), true, url);
    assert.equal(pagesHealth.permittedRequest('GET', url, {}), false, url);
  }
  for (const [method, url, payload] of [
    ['POST', path, { ...body, permissions: { pages: 'write' } }],
    ['POST', path, { ...body, permissions: { pages: 'write', administration: 'read' } }],
    ['POST', path, { ...body, permissions: { pages: 'write', administration: 'write', contents: 'read' } }],
    ['POST', path, { ...body, repository_ids: [control.REPO_ID, 1] }],
    ['POST', path, { ...body, repository_ids: [1] }], ['POST', path, { ...body, extra: true }],
    ['POST', '/app/installations/0/access_tokens', body], ['POST', pagesHealth.HEALTH_PATH, undefined],
    ['PUT', pagesHealth.PAGES_PATH, { cname: null }], ['PATCH', pagesHealth.PAGES_PATH, {}],
    ['DELETE', pagesHealth.PAGES_PATH, undefined], ['DELETE', pagesHealth.HEALTH_PATH, undefined],
    ['GET', 'https://other.example/', undefined], ['GET', `${pagesHealth.HEALTH_PATH}?x=1`, undefined],
  ]) assert.equal(pagesHealth.permittedRequest(method, url, payload), false, `${method} ${url}`);
  assert.equal(pagesHealth.permittedRequest('DELETE', '/installation/token', undefined), true);
});

test('Pages health guard checks the protected environment using only the ordinary GitHub token', async () => {
  const calls = [];
  const result = await pagesHealth.guard(pagesContext(), fakePagesApi({ calls }));
  assert.deepEqual(result, { ok: true, code: 'confirmed' });
  assert.deepEqual(calls.map(x => x.path), [pagesHealth.ENV_PATH, pagesHealth.POLICIES_PATH]);
  assert.ok(calls.every(x => x.method === 'GET' && x.token === GITHUB_TOKEN));
  const blockedCalls = [];
  const blocked = await pagesHealth.guard({ ...pagesContext(), GITHUB_REF: 'refs/heads/other' }, fakePagesApi({ calls: blockedCalls }));
  assert.deepEqual(blocked, { ok: false, code: 'context_blocked' });
  assert.equal(blockedCalls.length, 0);
  const error = await pagesHealth.guard(pagesContext(), async () => { throw new Error(KEY); });
  assert.deepEqual(error, { ok: false, code: 'environment_check_unavailable' });
  assertClean([result, error]);
});

test('Pages health checks verified identity and one repository, reads health and revokes its narrow write-scoped token', async () => {
  const calls = [];
  const result = await pagesHealth.inspect(pagesContext(), fakePagesApi({ calls }), async () => {}, 1000);
  assert.equal(result.ok, true);
  assert.deepEqual(calls.map(x => x.method), ['GET', 'GET', 'POST', 'GET', 'GET', 'GET', 'DELETE']);
  assert.deepEqual(calls[2].body, {
    repository_ids: [control.REPO_ID], permissions: { administration: 'write', pages: 'write' },
  });
  assert.ok(calls.every(x => pagesHealth.permittedRequest(x.method, x.path, x.body)));
  assert.ok(result.lines.some(x => x.includes('certificate_includes_www=false')));
  assert.ok(result.lines.some(x => x.includes('www_health=') && x.includes('CertificateMismatch')));
  assert.ok(result.lines.includes('token_revocation=confirmed'));
  assert.ok(result.lines.includes('health_get_may_start_background_check; domain_dns_and_https_settings_unchanged'));
  assertClean(result);
});

test('Pages health waits for an async check, with a fixed bound, and always attempts revocation', async () => {
  let reads = 0;
  const waits = [];
  const calls = [];
  const pendingTwice = fakePagesApi({ calls, custom: req => {
    if (req.path === pagesHealth.HEALTH_PATH && ++reads <= 2) return { status: 202, data: null };
    return undefined;
  } });
  const result = await pagesHealth.inspect(pagesContext(), pendingTwice, async ms => waits.push(ms), 1000);
  assert.equal(result.ok, true);
  assert.equal(reads, 3);
  assert.deepEqual(waits, [10000, 10000]);
  assert.equal(calls.at(-1).method, 'DELETE');
  const pendingCalls = [];
  const stillPending = await pagesHealth.inspect(pagesContext(), fakePagesApi({ calls: pendingCalls, custom: req =>
    req.path === pagesHealth.HEALTH_PATH ? { status: 202, data: null } : undefined }), async () => {}, 1000);
  assert.equal(stillPending.ok, false);
  assert.ok(stillPending.lines.includes('health=still_pending'));
  assert.equal(pendingCalls.filter(x => x.path === pagesHealth.HEALTH_PATH).length, pagesHealth.MAX_HEALTH_READS);
  assert.equal(pendingCalls.at(-1).method, 'DELETE');
  assertClean([result, stillPending]);
});

test('Pages health refuses absent grants, broad tokens, other repositories and changed configured domains', async () => {
  const scenarios = [
    { label: 'missing grant', match: req => req.path === pagesHealth.INSTALLATION_PATH,
      response: { status: 200, data: { ...pagesInstallation(), permissions: { pages: 'read', administration: 'write' } } },
      expected: 'required_write_grant_unavailable; token_not_requested', posts: 0, deletes: 0 },
    { label: 'extra permission', match: req => req.method === 'POST',
      response: { status: 201, data: { token: ACCESS_TOKEN, permissions: {
        administration: 'write', pages: 'write', contents: 'write', metadata: 'read' } } },
      expected: 'token_permissions_unconfirmed; health_not_requested', posts: 1, deletes: 1 },
    { label: 'repository scope', match: req => req.path === pagesHealth.REPOSITORIES_PATH,
      response: { status: 200, data: { ...oneRepository(), total_count: 2 } },
      expected: 'token_scope_unconfirmed; health_not_requested', posts: 1, deletes: 1 },
    { label: 'changed cname', match: req => req.path === pagesHealth.PAGES_PATH,
      response: { status: 200, data: { ...pagesSettings(), cname: 'other.example' } },
      expected: 'configured_domain_unconfirmed; health_not_requested', posts: 1, deletes: 1 },
  ];
  for (const scenario of scenarios) {
    const calls = [];
    const result = await pagesHealth.inspect(pagesContext(), fakePagesApi({ calls,
      custom: req => scenario.match(req) ? scenario.response : undefined }), async () => {}, 1000);
    assert.equal(result.ok, false, scenario.label);
    assert.ok(result.lines.includes(scenario.expected), scenario.label);
    assert.equal(calls.filter(x => x.method === 'POST').length, scenario.posts, scenario.label);
    assert.equal(calls.filter(x => x.method === 'DELETE').length, scenario.deletes, scenario.label);
    assert.equal(calls.filter(x => x.path === pagesHealth.HEALTH_PATH).length, 0, scenario.label);
    assertClean(result);
  }
});

test('Pages health fails closed on identity, uncertain issuance, provider error or unconfirmed revocation', async () => {
  for (const mode of ['identity', 'issuance', 'health', 'revoke']) {
    const calls = [];
    const result = await pagesHealth.inspect(pagesContext(), fakePagesApi({ calls, custom: req => {
      if (mode === 'identity' && req.path === '/app') return { status: 200, data: { ...pagesApp(), id: 1 } };
      if (mode === 'issuance' && req.method === 'POST') throw new Error(`SENSITIVE_SERVER_RESPONSE ${KEY}`);
      if (mode === 'health' && req.path === pagesHealth.HEALTH_PATH) throw new Error(ACCESS_TOKEN);
      if (mode === 'revoke' && req.method === 'DELETE') return { status: 503, data: 'SENSITIVE_SERVER_RESPONSE' };
      return undefined;
    } }), async () => {}, 1000);
    assert.equal(result.ok, false, mode);
    if (mode === 'identity') assert.equal(calls.filter(x => x.method === 'POST').length, 0);
    if (mode === 'issuance') assert.ok(result.lines.includes('token_issuance_unconfirmed; do_not_retry_blindly'));
    if (mode === 'health') assert.ok(result.lines.includes('token_revocation=confirmed'));
    if (mode === 'revoke') assert.ok(result.lines.includes('token_revocation=unconfirmed'));
    assertClean(result);
  }
});

test('Pages health only publishes fixed boolean fields and safe error classifications', () => {
  assert.deepEqual(pagesHealth.classifyDomain(null, 'www.scm-news.ru'), { state: 'unavailable' });
  assert.deepEqual(pagesHealth.classifyDomain({ host: 'other.example', raw: KEY }, 'www.scm-news.ru'), { state: 'unexpected' });
  const result = pagesHealth.classifyDomain({ host: 'www.scm-news.ru', dns_resolves: true,
    is_valid: 'yes', https_error: 'bad\n::error::' + ACCESS_TOKEN, reason: null,
    caa_error: 'MisconfiguredCAA', secret: KEY }, 'www.scm-news.ru');
  assert.equal(result.state, 'confirmed');
  assert.equal(result.dns_resolves, true);
  assert.equal(result.is_valid, null);
  assert.equal(result.https_error, 'present_unclassified');
  assert.equal(result.caa_error, 'MisconfiguredCAA');
  assertClean(result);
});

test('Pages owner workflow is manual, protected, pins checkout, and does not grant repository write permissions', () => {
  const workflow = fs.readFileSync(path.join(__dirname, '../.github/workflows/pages-owner-health.yml'), 'utf8');
  assert.match(workflow, /workflow_dispatch:/);
  assert.doesNotMatch(workflow, /\n\s*(schedule|push|pull_request|workflow_run):/);
  assert.match(workflow, /environment: scm-owner-control/);
  assert.match(workflow, /github\.repository_id == '1102759388'/);
  assert.match(workflow, /github\.repository_owner_id == '243865161'/);
  assert.match(workflow, /github\.run_attempt == '1'/);
  assert.match(workflow, /needs: guard/);
  assert.equal((workflow.match(/persist-credentials: false/g) || []).length, 2);
  assert.equal((workflow.match(/secrets\.SCM_OWNER_CONTROL_PRIVATE_KEY/g) || []).length, 1);
  assert.equal((workflow.match(/node scripts\/pages_owner_health\.cjs/g) || []).length, 2);
  assert.doesNotMatch(workflow, /SCM_PUBLICATION_APP_PRIVATE_KEY|actions\/upload-artifact|id-token: write/);
  assert.doesNotMatch(workflow, /\b(actions|contents|pull-requests|issues): write/);
});

test('Pages health client fixes the GitHub host, accepts an empty 202 and refuses redirects and oversized bodies', async t => {
  const original = https.request;
  t.after(() => { https.request = original; });
  let sent;
  let status = 202;
  let responseBody = '';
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
  const pending = await pagesHealth.requestGitHub({ method: 'GET', path: pagesHealth.HEALTH_PATH, token: ACCESS_TOKEN });
  assert.deepEqual(pending, { status: 202, data: null });
  assert.equal(sent.hostname, 'api.github.com');
  assert.equal(sent.protocol, 'https:');
  assert.equal(sent.port, 443);
  assert.equal(sent.agent, false);
  status = 302;
  responseBody = 'SENSITIVE_SERVER_RESPONSE';
  assert.deepEqual(await pagesHealth.requestGitHub({ method: 'GET', path: pagesHealth.HEALTH_PATH, token: ACCESS_TOKEN }),
    { status: 302, data: null });
  status = 200;
  responseBody = 'x'.repeat(pagesHealth.MAX_RESPONSE + 1);
  await assert.rejects(pagesHealth.requestGitHub({ method: 'GET', path: pagesHealth.HEALTH_PATH, token: ACCESS_TOKEN }));
  await assert.rejects(pagesHealth.requestGitHub({ method: 'GET', path: pagesHealth.HEALTH_PATH, token: 'x\r\nInjected: value' }));
  await assert.rejects(pagesHealth.requestGitHub({ method: 'PUT', path: pagesHealth.PAGES_PATH,
    token: ACCESS_TOKEN, body: { cname: null } }));
});
