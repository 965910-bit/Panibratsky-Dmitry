'use strict';

// Owner-approved Pages health inspection. GitHub's health GET requires a token
// with Pages AND Administration write permission, although this program cannot
// call a settings-write endpoint. The App key itself is more powerful than the
// resulting token, so the protected environment and human review remain vital.
// A first GET may start GitHub's asynchronous DNS-health calculation; it does
// not change the configured domain, DNS records, HTTPS enforcement, or Pages.
const https = require('node:https');
const control = require('./github_owner_control.cjs');

const REPOSITORY = process.env.GITHUB_REPOSITORY || '';
const REPO_PATH = `/repos/${REPOSITORY}`;
const WORKFLOW_REF = `${REPOSITORY}/.github/workflows/pages-owner-health.yml@refs/heads/main`;
const ENV_PATH = `${REPO_PATH}/environments/scm-owner-control`;
const POLICIES_PATH = `${ENV_PATH}/deployment-branch-policies?per_page=100`;
const INSTALLATION_PATH = `${REPO_PATH}/installation`;
const REPOSITORIES_PATH = '/installation/repositories?per_page=2';
const PAGES_PATH = `${REPO_PATH}/pages`;
const HEALTH_PATH = `${PAGES_PATH}/health`;
const APEX = 'scm-news.ru';
const WWW = 'www.scm-news.ru';
const REQUIRED_PERMISSIONS = Object.freeze({ administration: 'write', pages: 'write' });
const MAX_RESPONSE = 1024 * 1024;
const MAX_HEALTH_READS = 10;

function isRecord(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function validContext(env) {
  return control.validRepositoryName(REPOSITORY) && env.GITHUB_ACTIONS === 'true' &&
    env.GITHUB_EVENT_NAME === 'workflow_dispatch' && env.GITHUB_REF === 'refs/heads/main' &&
    env.GITHUB_RUN_ATTEMPT === '1' && env.GITHUB_REPOSITORY_ID === String(control.REPO_ID) &&
    env.GITHUB_REPOSITORY_OWNER_ID === String(control.OWNER_ID) &&
    env.GITHUB_REPOSITORY === REPOSITORY && env.GITHUB_WORKFLOW_REF === WORKFLOW_REF &&
    typeof env.GITHUB_SHA === 'string' && /^[0-9a-f]{40}$/.test(env.GITHUB_SHA) &&
    env.GITHUB_SHA === env.SCM_PAGES_WORKFLOW_SHA;
}

function permittedRequest(method, path, body) {
  if (!control.validRepositoryName(REPOSITORY)) return false;
  if (method === 'GET' && [
    '/app', INSTALLATION_PATH, ENV_PATH, POLICIES_PATH, REPOSITORIES_PATH, PAGES_PATH, HEALTH_PATH,
  ].includes(path)) return body === undefined;
  if (method === 'DELETE' && path === '/installation/token') return body === undefined;
  if (method !== 'POST' || !/^\/app\/installations\/[1-9][0-9]{0,15}\/access_tokens$/.test(path) ||
      !isRecord(body) || Object.keys(body).sort().join(',') !== 'permissions,repository_ids' ||
      !Array.isArray(body.repository_ids) || body.repository_ids.length !== 1 ||
      body.repository_ids[0] !== control.REPO_ID || !isRecord(body.permissions)) return false;
  return Object.keys(body.permissions).sort().join(',') === 'administration,pages' &&
    body.permissions.administration === 'write' && body.permissions.pages === 'write';
}

function requestGitHub({ method, path, token, body }) {
  if (!permittedRequest(method, path, body) || typeof token !== 'string' ||
      token.length < 1 || token.length > 20000 || /[\r\n]/.test(token)) {
    return Promise.reject(new Error('request_not_allowed'));
  }
  const payload = body === undefined ? null : JSON.stringify(body);
  const headers = {
    Accept: 'application/vnd.github+json', Authorization: `Bearer ${token}`,
    'User-Agent': 'SCM-Pages-Owner-Health/1.0', 'X-GitHub-Api-Version': '2022-11-28',
  };
  if (payload !== null) {
    headers['Content-Type'] = 'application/json';
    headers['Content-Length'] = Buffer.byteLength(payload);
  }
  return new Promise((resolve, reject) => {
    const request = https.request({
      protocol: 'https:', hostname: 'api.github.com', port: 443, method, path, headers, agent: false,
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
        // Do not follow redirects or output errors. A health 202 may be empty.
        if (status < 200 || status >= 300 || status === 204 ||
            (path === HEALTH_PATH && status === 202)) {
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

async function guard(env, request = requestGitHub) {
  if (!validContext(env)) return { ok: false, code: 'context_blocked' };
  if (!env.GITHUB_TOKEN) return { ok: false, code: 'guard_token_missing' };
  try {
    const environment = await request({ method: 'GET', path: ENV_PATH, token: env.GITHUB_TOKEN });
    if (environment.status !== 200) return { ok: false, code: `environment_${httpCode(environment)}` };
    const policies = await request({ method: 'GET', path: POLICIES_PATH, token: env.GITHUB_TOKEN });
    if (policies.status !== 200) return { ok: false, code: `branch_policy_${httpCode(policies)}` };
    const code = control.environmentPolicy(environment.data, policies.data);
    return { ok: code === 'confirmed', code };
  } catch (_) {
    return { ok: false, code: 'environment_check_unavailable' };
  }
}

function narrowPermissions(data) {
  if (!isRecord(data) || !isRecord(data.permissions) ||
      data.permissions.administration !== 'write' || data.permissions.pages !== 'write') return false;
  return Object.entries(data.permissions).every(([name, value]) =>
    (Object.hasOwn(REQUIRED_PERMISSIONS, name) && value === REQUIRED_PERMISSIONS[name]) ||
    (name === 'metadata' && value === 'read'));
}

function safeDetail(value) {
  if (value === null) return 'none';
  if (value === undefined) return 'unknown';
  // Never print arbitrary response text or allow workflow annotation injection.
  if (typeof value === 'string' && /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(value)) return value;
  return 'present_unclassified';
}

function classifyDomain(domain, expectedHost) {
  if (domain === null || domain === undefined) return { state: 'unavailable' };
  if (!isRecord(domain) || typeof domain.host !== 'string' || domain.host.toLowerCase() !== expectedHost) {
    return { state: 'unexpected' };
  }
  const result = { state: 'confirmed' };
  for (const name of [
    'dns_resolves', 'is_proxied', 'is_cloudflare_ip', 'is_old_ip_address', 'has_cname_record',
    'is_valid_domain', 'is_cname_to_github_user_domain', 'is_pointed_to_github_pages_ip',
    'is_non_github_pages_ip_present', 'is_served_by_pages', 'is_valid',
    'responds_to_https', 'enforces_https', 'is_https_eligible',
  ]) result[name] = typeof domain[name] === 'boolean' ? domain[name] : null;
  for (const name of ['reason', 'https_error', 'caa_error']) result[name] = safeDetail(domain[name]);
  return result;
}

async function readHealth(token, request, pause) {
  const lines = [];
  const repositories = await request({ method: 'GET', path: REPOSITORIES_PATH, token });
  if (repositories.status !== 200 || !control.singleRepository(repositories.data)) {
    return { ok: false, lines: ['token_scope_unconfirmed; health_not_requested'] };
  }
  const pages = await request({ method: 'GET', path: PAGES_PATH, token });
  if (pages.status !== 200 || !isRecord(pages.data) || pages.data.cname !== APEX) {
    return { ok: false, lines: ['configured_domain_unconfirmed; health_not_requested'] };
  }
  const cert = isRecord(pages.data.https_certificate) ? pages.data.https_certificate : {};
  const domains = Array.isArray(cert.domains) && cert.domains.length <= 20 &&
    cert.domains.every(name => typeof name === 'string') ? cert.domains : null;
  lines.push('configured_apex=confirmed; https_enforced=' +
    (typeof pages.data.https_enforced === 'boolean' ? pages.data.https_enforced : 'unknown') +
    '; certificate_includes_apex=' + (domains ? domains.includes(APEX) : 'unknown') +
    '; certificate_includes_www=' + (domains ? domains.includes(WWW) : 'unknown'));
  let health;
  for (let attempt = 0; attempt < MAX_HEALTH_READS; attempt++) {
    health = await request({ method: 'GET', path: HEALTH_PATH, token });
    if (health.status !== 202) break;
    if (attempt + 1 < MAX_HEALTH_READS) await pause(10000);
  }
  if (!health || health.status !== 200 || !isRecord(health.data)) {
    const code = health && health.status === 202 ? 'still_pending' :
      health && health.status === 200 ? 'invalid_response' : httpCode(health);
    lines.push(`health=${code}`);
    return { ok: false, lines };
  }
  const apex = classifyDomain(health.data.domain, APEX);
  const www = classifyDomain(health.data.alt_domain, WWW);
  lines.push('apex_health=' + JSON.stringify(apex));
  lines.push('www_health=' + JSON.stringify(www));
  return { ok: apex.state === 'confirmed' && www.state !== 'unexpected', lines };
}

async function inspect(env, request = requestGitHub, pause = ms => new Promise(resolve => setTimeout(resolve, ms)), now) {
  const lines = [];
  if (!validContext(env)) return { ok: false, lines: ['context_blocked'] };
  if (!env.SCM_OWNER_CONTROL_PRIVATE_KEY) return { ok: false, lines: ['owner_app_key_missing'] };
  let jwt;
  try {
    jwt = control.appJwt(env.SCM_OWNER_CONTROL_PRIVATE_KEY, now);
  } catch (_) {
    return { ok: false, lines: ['owner_app_key_invalid'] };
  }
  let installation;
  try {
    const app = await request({ method: 'GET', path: '/app', token: jwt });
    if (app.status !== 200 || !control.validApp(app.data)) {
      return { ok: false, lines: ['app_identity_unconfirmed; token_not_requested'] };
    }
    const response = await request({ method: 'GET', path: INSTALLATION_PATH, token: jwt });
    if (response.status !== 200 || !control.validInstallation(response.data)) {
      return { ok: false, lines: ['installation_identity_unconfirmed; token_not_requested'] };
    }
    installation = response.data;
    for (const name of ['pages', 'administration']) {
      const registration = control.permission(app.data.permissions, name);
      const grant = control.permission(installation.permissions, name);
      lines.push(`${name}_registration=${registration}; ${name}_installation=${grant}`);
      if (registration !== 'write' || grant !== 'write') {
        lines.push('required_write_grant_unavailable; token_not_requested');
        return { ok: false, lines };
      }
    }
  } catch (_) {
    return { ok: false, lines: ['app_or_installation_unconfirmed; token_not_requested'] };
  }
  let created;
  try {
    created = await request({
      method: 'POST', path: `/app/installations/${installation.id}/access_tokens`, token: jwt,
      body: { repository_ids: [control.REPO_ID], permissions: { ...REQUIRED_PERMISSIONS } },
    });
  } catch (_) {
    return { ok: false, lines: [...lines, 'token_issuance_unconfirmed; do_not_retry_blindly'] };
  }
  if (!created || created.status !== 201) {
    const status = created && created.status;
    const rejected = Number.isInteger(status) && status >= 400 && status < 500;
    return { ok: false, lines: [...lines,
      `token_${httpCode(created)}; issuance_${rejected ? 'rejected' : 'unconfirmed; do_not_retry_blindly'}`] };
  }
  const token = isRecord(created.data) ? created.data.token : null;
  if (typeof token !== 'string' || token.length < 1 || token.length > 20000 || /[\r\n]/.test(token)) {
    return { ok: false, lines: [...lines, 'issued_token_unavailable; revocation_unconfirmed; do_not_retry_blindly'] };
  }
  let ok = false;
  let revoked = false;
  try {
    if (!narrowPermissions(created.data)) {
      lines.push('token_permissions_unconfirmed; health_not_requested');
    } else {
      const result = await readHealth(token, request, pause);
      ok = result.ok;
      lines.push(...result.lines);
    }
  } catch (_) {
    lines.push('health_unconfirmed');
  } finally {
    try {
      const response = await request({ method: 'DELETE', path: '/installation/token', token });
      revoked = response.status === 204;
    } catch (_) {
      revoked = false;
    }
  }
  lines.push(`token_revocation=${revoked ? 'confirmed' : 'unconfirmed'}`);
  lines.push('health_get_may_start_background_check; domain_dns_and_https_settings_unchanged');
  return { ok: ok && revoked, lines };
}

async function main(mode, env = process.env) {
  if (mode === 'guard') {
    const result = await guard(env);
    console.log(`::notice title=Pages owner guard::environment=${result.code}`);
    return result.ok ? 0 : 1;
  }
  if (mode === 'inspect') {
    const result = await inspect(env);
    for (const line of result.lines) console.log(`::notice title=Pages owner health::${line}`);
    return result.ok ? 0 : 1;
  }
  console.error('Unsupported diagnostic mode.');
  return 1;
}

if (require.main === module) {
  main(process.argv[2]).then(code => { process.exitCode = code; }).catch(() => {
    console.error('Pages health inspection unavailable.');
    process.exitCode = 1;
  });
}

module.exports = {
  WORKFLOW_REF, ENV_PATH, POLICIES_PATH, INSTALLATION_PATH, REPOSITORIES_PATH,
  PAGES_PATH, HEALTH_PATH, MAX_RESPONSE, MAX_HEALTH_READS, validContext,
  permittedRequest, requestGitHub, guard, narrowPermissions, safeDetail,
  classifyDomain, readHealth, inspect, main,
};
