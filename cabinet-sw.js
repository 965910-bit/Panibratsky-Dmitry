/* Cabinet PWA worker (2026-12-19): network-first for every same-origin GET,
 * cache only as an offline fallback. Never serves stale content while the
 * network is alive (the rule that survived the blank-screen incident), and
 * never touches the legacy scm-news-* caches — the retiring sw.js owns those. */
'use strict';
const CACHE = 'cabinet-pwa-v1';
const SHELL = ['/cabinet.html', '/cabinet-manifest.json'];

self.addEventListener('install', event => {
  event.waitUntil((async () => {
    try {
      const cache = await caches.open(CACHE);
      await Promise.all(SHELL.map(url => fetch(url, { cache: 'no-store' }).then(res => {
        if (res && res.ok) return cache.put(url, res);
      }).catch(() => { /* shell precache is best effort */ })));
    } catch (_) { /* caches may be unavailable */ }
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    try {
      const keys = await caches.keys();
      await Promise.all(keys
        .filter(key => key.startsWith('cabinet-pwa-') && key !== CACHE)
        .map(key => caches.delete(key)));
    } catch (_) { /* caches may be unavailable */ }
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET') return;               // never cache mutations
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;    // same-origin only
  event.respondWith((async () => {
    try {
      const response = await fetch(request);
      if (response && response.ok) {
        try {
          const cache = await caches.open(CACHE);
          cache.put(request, response.clone()).catch(() => { /* quota or network error during cache write */ });
        } catch (_) { /* quota/private mode: keep serving network response */ }
      }
      return response;
    } catch (err) {
      const cached = await caches.match(request, { ignoreSearch: request.mode === 'navigate' });
      if (cached) return cached;
      if (request.mode === 'navigate') {
        const shell = await caches.match('/cabinet.html');
        if (shell) return shell;
      }
      throw err;
    }
  })());
});
