'use strict';
// Regression: saving a manual review with empty position/company was rejected by the
// database (CHECK position 2-120 chars or NULL; company only with company_public).
// The fake server below applies the same rules as the table, so this run fails if the
// store sends '' instead of NULL.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const code = fs.readFileSync('js/scm-store.js', 'utf8');
const cfgCode = 'window.SCM_SUPABASE = { url: "https://db.example.test", anonKey: "anon" };';

function setup(serverRules = true) {
  const sent = [];
  const fakeFetch = async (url, opts = {}) => {
    if (String(url).includes('/auth/v1/token')) {
      return { ok: true, json: async () => ({ access_token: 'tok' }) };
    }
    const body = opts.body ? JSON.parse(opts.body) : undefined;
    sent.push({ method: opts.method, url: String(url), body });
    if (serverRules && body) {
      const bad = (('position' in body) && body.position !== null && (body.position.length < 2 || body.position.length > 120))
        || (('company' in body) && body.company !== null && body.company_public !== true)
        || (body.company_public === false && body.company !== null && body.company !== undefined);
      if (bad) return { ok: false, status: 400, text: async () => '' };
    }
    return { ok: true, status: 204, text: async () => '' };
  };
  const sessionStorage = { getItem: () => JSON.stringify({ refresh: 'r' }), setItem() {}, removeItem() {} };
  const ctx = { console, fetch: fakeFetch, sessionStorage, localStorage: { getItem: () => null, setItem() {} }, Promise, JSON, String, Number, Math, Date, Object, Array, Set, Map, crypto: {} };
  ctx.window = ctx;
  vm.createContext(ctx);
  vm.runInContext(cfgCode, ctx);
  vm.runInContext(code, ctx, { filename: 'js/scm-store.js' });
  return { store: ctx.SCMStore, sent };
}

test('empty position and company are saved as NULL, not rejected by the table rules', async () => {
  const { store, sent } = setup(true);
  await store.reviews.update('id-1', {
    author: 'Егор', body: 'x'.repeat(60), rating: 5,
    position: '', company: '', company_public: false, reply: null, status: 'pending',
  });
  const patch = sent.at(-1).body;
  assert.equal(patch.position, null);
  assert.equal(patch.company, null);
  assert.equal(patch.company_public, false);
  assert.equal(patch.status, 'pending');
});

test('a filled position and a public company are kept as given', async () => {
  const { store, sent } = setup(true);
  await store.reviews.update('id-2', {
    position: '  Директор по логистике ', company: ' ООО Ромашка ', company_public: true,
  });
  const patch = sent.at(-1).body;
  assert.equal(patch.position, 'Директор по логистике');
  assert.equal(patch.company, 'ООО Ромашка');
  assert.equal(patch.company_public, true);
});

test('a company is dropped when it is not public', async () => {
  const { store, sent } = setup(true);
  await store.reviews.update('id-3', { company: 'ООО Ромашка', company_public: false });
  assert.equal(sent.at(-1).body.company, null);
});
