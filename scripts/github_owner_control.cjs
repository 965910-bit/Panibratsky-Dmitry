#!/usr/bin/env node
'use strict';

// Manual, read-only diagnostic for the owner's separate GitHub App. The App's
// private key is a root credential: the workflow must run only after an owner
// has reviewed this exact code and approved the protected environment job.
// No third-party packages, shell commands, redirects, artifacts, or provider
// credentials are used. Token creation and revocation are the only POST/DELETE.
const crypto = require('node:crypto');
const https = require('node:https');

const APP_ID = 6083539;
const CLIENT_ID = 'Iv23lij3GUaQu5IvxrEl';
const APP_SLUG = 'scm-owner-control-965910';
const OWNER_ID = 243865161;
const OWNER = '965910-bit';
const REPO_ID = 1102759388;
const ENVIRONMENT = 'scm-owner-control';
// The runner supplies the repository name; its immutable ID is checked below.
// Keeping the old repository slug out of source avoids republishing it in text.
const REPOSITORY = process.env.GITHUB_REPOSITORY || '';
const WORKFLOW_REF = `${REPOSITORY}/.github/workflows/scm-owner-control.yml@refs/heads/main`;
const REPO_PATH = `/repos/${REPOSITORY}`;
const ENV_PATH = `${REPO_PATH}/environments/${ENVIRONMENT}`;
const INSTALLATION_PATH = `${REPO_PATH}/installation`;
const REPOSITORIES_PATH = '/installation/repositories?per_page=2';
const PROBES = Object.freeze({
  actions: `${REPO_PATH}/actions/workflows?per_page=1`,
  secrets: `${REPO_PATH}/actions/secrets?per_page=1`,
  actions_variables: `${REPO_PATH}/actions/variables?per_page=1`,
});
const MAX_RESPONSE = 1024 * 1024;

function isRecord(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function validRepositoryName(repository) {
  if (typeof repository !== 'string' || !/^965910-bit\/[A-Za-z0-9_.-]{1,100}$/i.test(repository)) return false;
  const name = repository.split('/')[1];
  return name !== '.' && name !== '..';
}

function validContext(env) {
  return env.GITHUB_ACTIONS === 'true' &&
    env.GITHUB_EVENT_NAME === 'workflow_dispatch' &&
    env.GITHUB_REF === 'refs/heads/main' &&
    env.GITHUB_RUN_ATTEMPT === '1' &&
    env.GITHUB_REPOSITORY_ID === String(REPO_ID) &&
    validRepositoryName(REPOSITORY) && env.GITHUB_REPOSITORY === REPOSITORY &&
    env.GITHUB_WORKFLOW_REF === WORKFLOW_REF;
}

function permittedRequest(method, path, body) {
  // Reject arbitrary endpoints and token requests, even if a future caller is
  // accidentally wired to user input. GitHub response URLs are never followed.
  if (!validRepositoryName(REPOSITORY)) return false;
  if (method === 'GET' && [
    '/app', INSTALLATION_PATH, ENV_PATH,
    `${ENV_PATH}/deployment-branch-policies?per_page=100`, REPOSITORIES_PATH,
  ].includes(path)) return body === undefined;
  if (method === 'HEAD' && Object.values(PROBES).includes(path)) return body === undefined;
  if (method === 'DELETE' && path === '/installation/token') return body === undefined;
  if (method !== 'POST' || !/^\/app\/installations\/[1-9][0-9]{0,15}\/access_tokens$/.test(path) ||
      !isRecord(body) || Object.keys(body).sort().join(',') !== 'permissions,repository_ids' ||
      !Array.isArray(body.repository_ids) || body.repository_ids.length !== 1 ||
      body.repository_ids[0] !== REPO_ID || !isRecord(body.permissions)) return false;
  const permissionNames = Object.keys(body.permissions);
  return permissionNames.length === 1 && Object.hasOwn(PROBES, permissionNames[0]) &&
    body.permissions[permissionNames[0]] === 'read';
}

function requestGitHub({ method, path, token, body }) {
  if (!permittedRequest(method, path, body) || typeof token !== 'string' ||
      token.length < 1 || token.length > 20000 || /[\r\n]/.test(token)) {
    return Promise.reject(new Error('request_not_allowed'));
  }
  const payload = body === undefined ? null : JSON.stringify(body);
  const headers = {
    Accept: 'application/vnd.github+json',
    Authorization: `Bearer ${token}`,
    'User-Agent': 'SCM-Owner-Control-Diagnostic/1.0',
    'X-GitHub-Api-Version': '2022-11-28',
  };
  if (payload !== null) {
    headers['Content-Type'] = 'application/json';
    headers['Content-Length'] = Buffer.byteLength(payload);
  }
  return new Promise((resolve, reject) => {
    const request = https.request({
      protocol: 'https:', hostname: 'api.github.com', port: 443,
      method, path, headers, agent: false,
    }, response => {
      let size = 0;
      const chunks = [];
      response.on('data', chunk => {
        size += chunk.length;
        if (size > MAX_RESPONSE) {
          response.destroy(new Error('response_too_large'));
          return;
        }
        chunks.push(chunk);
      });
      response.on('error', reject);
      response.on('end', () => {
        const status = response.statusCode;
        // Error responses and HEAD response contents are deliberately discarded.
        if (status < 200 || status >= 300 || method === 'HEAD' || status === 204) {
          resolve({ status, data: null });
          return;
        }
        try {
          resolve({ status, data: JSON.parse(Buffer.concat(chunks).toString('utf8')) });
        } catch (_) {
          reject(new Error('invalid_json'));
        }
      });
    });
    request.setTimeout(15000, () => request.destroy(new Error('request_timeout')));
    request.on('error', reject);
    if (payload !== null) request.write(payload);
    request.end();
  });
}

function httpCode(response) {
  const status = response && response.status;
  return Number.isInteger(status) && status >= 100 && status <= 599 ? `http_${status}` : 'http_unknown';
}

function environmentPolicy(environment, policies) {
  if (!isRecord(environment) || environment.name !== ENVIRONMENT) return 'environment_unconfirmed';
  if (environment.can_admins_bypass !== false) return 'admin_bypass_not_disabled';
  if (!Array.isArray(environment.protection_rules)) return 'required_reviewer_unconfirmed';
  const reviewRules = environment.protection_rules.filter(rule => isRecord(rule) && rule.type === 'required_reviewers');
  if (reviewRules.length !== 1 || !Array.isArray(reviewRules[0].reviewers) ||
      reviewRules[0].reviewers.length !== 1) return 'required_reviewer_unconfirmed';
  const entry = reviewRules[0].reviewers[0];
  if (!isRecord(entry) || entry.type !== 'User' || !isRecord(entry.reviewer) ||
      entry.reviewer.id !== OWNER_ID || typeof entry.reviewer.login !== 'string' ||
      entry.reviewer.login.toLowerCase() !== OWNER.toLowerCase()) return 'required_reviewer_unconfirmed';
  const branchPolicy = environment.deployment_branch_policy;
  if (!isRecord(branchPolicy) || branchPolicy.custom_branch_policies !== true ||
      branchPolicy.protected_branches !== false) return 'branch_policy_unconfirmed';
  if (!isRecord(policies) || policies.total_count !== 1 || !Array.isArray(policies.branch_policies) ||
      policies.branch_policies.length !== 1 || policies.branch_policies[0].type !== 'branch' ||
      policies.branch_policies[0].name !== 'main') return 'branch_policy_unconfirmed';
  return 'confirmed';
}

async function guard(env, request = requestGitHub) {
  if (!validContext(env)) return { ok: false, code: 'context_blocked' };
  const token = env.GITHUB_TOKEN;
  if (!token) return { ok: false, code: 'guard_token_missing' };
  try {
    const environment = await request({ method: 'GET', path: ENV_PATH, token });
    if (environment.status !== 200) return { ok: false, code: `environment_${httpCode(environment)}` };
    const policies = await request({ method: 'GET', path: `${ENV_PATH}/deployment-branch-policies?per_page=100`, token });
    if (policies.status !== 200) return { ok: false, code: `branch_policy_${httpCode(policies)}` };
    const code = environmentPolicy(environment.data, policies.data);
    return { ok: code === 'confirmed', code };
  } catch (_) {
    return { ok: false, code: 'environment_check_unavailable' };
  }
}

function appJwt(pem, now = Math.floor(Date.now() / 1000)) {
  if (typeof pem !== 'string' || pem.length < 1 || pem.length > 20000 || !Number.isSafeInteger(now)) {
    throw new Error('invalid_app_key');
  }
  const key = crypto.createPrivateKey(pem.replace(/\\n/g, '\n'));
  if (key.asymmetricKeyType !== 'rsa' || !key.asymmetricKeyDetails ||
      key.asymmetricKeyDetails.modulusLength < 2048) throw new Error('invalid_app_key');
  const encode = object => Buffer.from(JSON.stringify(object)).toString('base64url');
  const input = `${encode({ alg: 'RS256', typ: 'JWT' })}.${encode({ iat: now - 60, exp: now + 480, iss: CLIENT_ID })}`;
  return `${input}.${crypto.sign('RSA-SHA256', Buffer.from(input), key).toString('base64url')}`;
}

function validApp(app) {
  return isRecord(app) && app.id === APP_ID && app.slug === APP_SLUG &&
    isRecord(app.owner) && app.owner.id === OWNER_ID && app.owner.type === 'User' &&
    typeof app.owner.login === 'string' && app.owner.login.toLowerCase() === OWNER.toLowerCase() &&
    (app.client_id === undefined || app.client_id === CLIENT_ID) && isRecord(app.permissions);
}

function validInstallation(installation) {
  return isRecord(installation) && Number.isSafeInteger(installation.id) && installation.id > 0 &&
    installation.id < 1e16 && installation.app_id === APP_ID && installation.app_slug === APP_SLUG &&
    isRecord(installation.account) && installation.account.id === OWNER_ID &&
    installation.account.type === 'User' && typeof installation.account.login === 'string' &&
    installation.account.login.toLowerCase() === OWNER.toLowerCase() && installation.suspended_at === null &&
    ['all', 'selected'].includes(installation.repository_selection) && isRecord(installation.permissions);
}

function permission(grants, name) {
  if (!Object.hasOwn(grants, name)) return 'not_listed';
  return ['read', 'write', 'admin'].includes(grants[name]) ? grants[name] : 'unrecognized';
}

function tokenPermissionsAreNarrow(data, name) {
  if (!isRecord(data) || !isRecord(data.permissions) || data.permissions[name] !== 'read') return false;
  return Object.entries(data.permissions).every(([key, value]) =>
    (key === name && value === 'read') || (key === 'metadata' && value === 'read'));
}

function singleRepository(data) {
  return isRecord(data) && data.total_count === 1 && Array.isArray(data.repositories) &&
    data.repositories.length === 1 && data.repositories[0].id === REPO_ID &&
    typeof data.repositories[0].full_name === 'string' &&
    data.repositories[0].full_name.toLowerCase() === REPOSITORY.toLowerCase();
}

async function probe(name, installationId, jwt, request = requestGitHub) {
  // Even when the installation is broad, request exactly one repository and one
  // read permission. Never fall back to an unspecified/full permission set.
  let created;
  try {
    created = await request({
      method: 'POST', path: `/app/installations/${installationId}/access_tokens`, token: jwt,
      body: { repository_ids: [REPO_ID], permissions: { [name]: 'read' } },
    });
  } catch (_) {
    return { code: 'token_request_unconfirmed', revoked: false, stop: true };
  }
  if (created.status !== 201) {
    // A 4xx response indicates that GitHub rejected the request. For a 3xx,
    // 5xx, or malformed status, issuance is uncertain; do not mint more.
    const rejected = Number.isInteger(created.status) && created.status >= 400 && created.status < 500;
    return { code: `token_${httpCode(created)}`, revoked: rejected, stop: !rejected };
  }
  const data = created.data;
  const token = isRecord(data) ? data.token : null;
  if (typeof token !== 'string' || token.length < 1 || token.length > 20000 || /[\r\n]/.test(token)) {
    // GitHub may have issued a token which cannot be extracted/revoked; stop.
    return { code: 'token_response_unconfirmed', revoked: false, stop: true };
  }
  let code = 'probe_unconfirmed';
  let revoked = false;
  try {
    if (!tokenPermissionsAreNarrow(data, name)) {
      code = 'token_permissions_unconfirmed';
    } else {
      const repositories = await request({ method: 'GET', path: REPOSITORIES_PATH, token });
      if (repositories.status !== 200 || !singleRepository(repositories.data)) {
        code = 'token_scope_unconfirmed';
      } else {
        const result = await request({ method: 'HEAD', path: PROBES[name], token });
        code = result.status === 200 ? 'confirmed_read' : `endpoint_${httpCode(result)}`;
      }
    }
  } catch (_) {
    code = 'probe_unavailable';
  } finally {
    try {
      const result = await request({ method: 'DELETE', path: '/installation/token', token });
      revoked = result.status === 204;
    } catch (_) {
      revoked = false;
    }
  }
  return { code, revoked, stop: !revoked };
}

async function diagnose(env, request = requestGitHub, now) {
  const lines = [];
  if (!validContext(env)) return { ok: false, lines: ['context_blocked'] };
  if (!env.SCM_OWNER_CONTROL_PRIVATE_KEY) return { ok: false, lines: ['owner_app_key_missing'] };
  let jwt;
  try {
    jwt = appJwt(env.SCM_OWNER_CONTROL_PRIVATE_KEY, now);
  } catch (_) {
    return { ok: false, lines: ['owner_app_key_invalid'] };
  }
  try {
    const app = await request({ method: 'GET', path: '/app', token: jwt });
    if (app.status !== 200) return { ok: false, lines: [`app_${httpCode(app)}`] };
    if (!validApp(app.data)) return { ok: false, lines: ['app_identity_unconfirmed'] };
    const installation = await request({ method: 'GET', path: INSTALLATION_PATH, token: jwt });
    if (installation.status !== 200) return { ok: false, lines: [`installation_${httpCode(installation)}`] };
    if (!validInstallation(installation.data)) return { ok: false, lines: ['installation_identity_unconfirmed'] };
    const registration = app.data.permissions;
    const grants = installation.data.permissions;
    lines.push('owner_app_identity=confirmed; personal_installation=confirmed');
    lines.push(`installation_repository_selection=${installation.data.repository_selection}`);
    // These are selected API-visible categories, not a complete user, org or
    // enterprise authorization audit. Only fixed names and fixed levels enter logs.
    const relevant = ['actions', 'actions_variables', 'secrets', 'administration', 'contents', 'workflows', 'metadata'];
    for (const name of relevant) {
      lines.push(`${name}: registration=${permission(registration, name)}; installation=${permission(grants, name)}`);
    }
    let allConfirmed = true;
    for (const name of Object.keys(PROBES)) {
      const level = permission(grants, name);
      if (!['read', 'write'].includes(level)) {
        lines.push(`probe_${name}=skipped_${level}`);
        allConfirmed = false;
        continue;
      }
      const result = await probe(name, installation.data.id, jwt, request);
      lines.push(`probe_${name}=${result.code}; revocation=${result.revoked ? 'confirmed_or_not_issued' : 'unconfirmed'}`);
      if (result.code !== 'confirmed_read' || !result.revoked) allConfirmed = false;
      if (result.stop) {
        lines.push('remaining_probes=not_run');
        break;
      }
    }
    lines.push('user_organization_enterprise_and_google_yandex_telegram_access=not_tested');
    lines.push('no_repository_configuration_changed');
    return { ok: allConfirmed, lines };
  } catch (_) {
    lines.push('diagnostic_unavailable');
    return { ok: false, lines };
  }
}

async function main(mode, env = process.env) {
  if (mode === 'guard') {
    const result = await guard(env);
    console.log(`owner_control_environment=${result.code}`);
    return result.ok ? 0 : 1;
  }
  if (mode === 'diagnose') {
    const result = await diagnose(env);
    for (const line of result.lines) console.log(line);
    return result.ok ? 0 : 1;
  }
  console.error('Unsupported diagnostic mode.');
  return 1;
}

if (require.main === module) {
  main(process.argv[2]).then(code => { process.exitCode = code; }).catch(() => {
    // Never echo exceptions, HTTP responses, environment values or credentials.
    console.error('Owner-control diagnostic unavailable.');
    process.exitCode = 1;
  });
}

module.exports = {
  APP_ID, APP_SLUG, CLIENT_ID, OWNER_ID, REPO_ID, WORKFLOW_REF, ENV_PATH,
  INSTALLATION_PATH, REPOSITORIES_PATH, PROBES, MAX_RESPONSE,
  validRepositoryName, validContext, permittedRequest, requestGitHub, environmentPolicy, guard,
  appJwt, validApp, validInstallation, permission, tokenPermissionsAreNarrow,
  singleRepository, probe, diagnose, main,
};
