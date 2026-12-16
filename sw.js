/* Self-destructing service worker (2026-12-16): the site no longer uses a
 * service worker. This version removes every scm-news-* cache it may have
 * stored (including any page cached during the blank-screen incident) and
 * unregisters itself, so visitors always get pages straight from the network. */
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    try {
      const keys = await caches.keys();
      await Promise.all(keys.filter((key) => key.startsWith('scm-news-')).map((key) => caches.delete(key)));
    } catch (_) { /* caches may be unavailable; unregistering still proceeds */ }
    await self.registration.unregister();
  })());
});
/* No fetch handler: nothing is intercepted or served from cache. */
