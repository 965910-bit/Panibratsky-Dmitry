'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');

// The service worker is retired (2026-12-16): sw.js must purge every
// scm-news-* cache it ever stored and unregister itself, and it must NOT
// install a fetch handler that could serve a stale page.
function setup() {
  const listeners = {};
  const removed = [];
  const added = [];
  const state = { unregistered: 0, skipped: 0 };
  const context = {
    URL, Set,
    self: {
      location: { origin: 'https://example.com' },
      skipWaiting: async () => { state.skipped += 1; },
      registration: { unregister: async () => { state.unregistered += 1; } },
      clients: { claim: async () => {} },
      addEventListener: (event, handler) => { listeners[event] = handler; },
    },
    caches: {
      open: async () => ({ add: async url => { added.push(url); }, match: async () => null }),
      keys: async () => ['scm-news-v2', 'unrelated', 'scm-news-v3'],
      delete: async key => { removed.push(key); },
    },
    fetch: async () => { throw new Error('network required'); },
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync('sw.js', 'utf8'), context);
  return { listeners, removed, added, state };
}

test('install skips waiting and caches no pages', async () => {
  const { listeners, added, state } = setup();
  assert.ok(listeners.install, 'install listener registered');
  let work;
  listeners.install({ waitUntil: promise => { work = promise; } });
  if (work) await work;
  assert.equal(state.skipped, 1);
  assert.deepEqual(added, []);
});

test('activate purges every scm-news cache and unregisters the worker', async () => {
  const { listeners, removed, state } = setup();
  let work;
  listeners.activate({ waitUntil: promise => { work = promise; } });
  await work;
  assert.deepEqual(removed.sort(), ['scm-news-v2', 'scm-news-v3']);
  assert.equal(state.unregistered, 1);
});

test('no fetch handler — navigations are never served from cache', () => {
  const { listeners } = setup();
  assert.equal(listeners.fetch, undefined);
});
