/* First-party pageview counter for scm-news.ru.
 *
 * One Cloudflare Worker in front of GitHub Pages does three jobs:
 *   GET  /api/pv.js      - serve the cookieless beacon;
 *   POST /api/pv         - count one pageview into D1 (bot-filtered, DNT-aware);
 *   GET  /api/pv/stats   - aggregate JSON for the cabinet dashboard;
 *   any  /*              - proxy Pages and inject the beacon into HTML.
 *
 * Privacy pins (tests/test_pv_counter.py): no cookies, no browser
 * storage, no IP capture, no referrer storage - only day/hour/path counters.
 */
const PV_JS = `(function () {
  if (window.__pv) return;
  window.__pv = 1;
  try {
    if (navigator.doNotTrack === '1' || window.doNotTrack === '1' || navigator.secureContext === false) return;
  } catch (_) {}
  var payload = { p: location.pathname };
  try {
    if (document.referrer && document.referrer.indexOf(location.origin) !== 0) {
      payload.r = new URL(document.referrer).origin;
    }
  } catch (_) {}
  function send() {
    try {
      navigator.sendBeacon('/api/pv', new Blob([JSON.stringify(payload)], { type: 'application/json' }));
    } catch (_) {
      fetch('/api/pv', { method: 'POST', body: JSON.stringify(payload), keepalive: true, mode: 'same-origin' }).catch(function () {});
    }
  }
  if (document.readyState === 'complete') send();
  else window.addEventListener('load', send, { once: true });
})();`;

const BOT_RE = /bot|crawl|spider|slurp|preview|curl|wget|headless|lighthouse|facebookexternalhit|whatsapp|telegrambot|yandex|googlebot|bingbot|applebot|semrush|ahrefs|mj12|dotbot|gptbot|ccbot|claudebot|perplexity|bytespider|python-requests|go-http-client|libwww|scrapy|uptime|pingdom|statuscake|monitor/i;

const dayFormat = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Europe/Moscow', year: 'numeric', month: '2-digit', day: '2-digit',
});
const hourFormat = new Intl.DateTimeFormat('ru-RU', {
  timeZone: 'Europe/Moscow', hour: '2-digit', hourCycle: 'h23',
});

/* Best-effort per-isolate throttle: transient timestamps only - no IP, no
   path, nothing that outlives the isolate. */
const recent = [];
const THROTTLE_WINDOW_MS = 60000;
const THROTTLE_MAX = 40;

function throttled(now) {
  while (recent.length && now - recent[0] > THROTTLE_WINDOW_MS) recent.shift();
  if (recent.length >= THROTTLE_MAX) return true;
  recent.push(now);
  return false;
}

/* Server-side category for the by-category stats (idea: счётчик по
   категориям). Derived only from the path - no client change, no
   extra personal data. Mirrors CAT_BACKFILL in pv_counter_provision.py. */
function catOf(path) {
  if (path.indexOf('/scm-') === 0 || path.indexOf('/wiki') === 0 || path.indexOf('/blog') === 0) return 'knowledge';
  if (path.indexOf('/calcul') === 0 || path.indexOf('/calc-') === 0 || path.indexOf('/kontur') === 0) return 'tools';
  if (path.indexOf('/trends') === 0 || path.indexOf('/news') === 0) return 'news';
  if (path.indexOf('/cabinet') === 0 || path.indexOf('/kabinet') === 0) return 'cabinet';
  return 'portfolio';
}

function json(body, status, headers) {
  return new Response(JSON.stringify(body), {
    status,
    headers: Object.assign({ 'content-type': 'application/json; charset=utf-8',
      'cache-control': 'no-store',
      // Stats are public and credential-less: allow any origin (e.g. the
      // local cabinet preview) to read them; no cookies are ever sent.
      'access-control-allow-origin': '*' }, headers || {}),
  });
}

async function handleCount(request, env) {
  if (request.headers.get('dnt') === '1' || request.headers.get('sec-gpc') === '1') {
    return new Response(null, { status: 204 });
  }
  const ua = request.headers.get('user-agent') || '';
  if (!ua || BOT_RE.test(ua)) return new Response(null, { status: 204 });
  const now = Date.now();
  if (throttled(now)) return new Response(null, { status: 204 });
  let payload;
  try {
    payload = await request.json();
  } catch (_) {
    return new Response(null, { status: 204 });
  }
  const path = payload && typeof payload.p === 'string' ? payload.p : '';
  if (!path.startsWith('/') || path.length > 300 || /[\s<>"']/.test(path)) {
    return new Response(null, { status: 204 });
  }
  const day = dayFormat.format(new Date());
  const parsed = Number(hourFormat.format(new Date()));
  const hour = Number.isInteger(parsed) && parsed >= 0 && parsed <= 23 ? parsed : 0;
  try {
    await env.DB.prepare(
      'INSERT INTO pv_daily (day, hour, path, cat, views) VALUES (?, ?, ?, ?, 1) '
      + 'ON CONFLICT (day, hour, path) DO UPDATE SET views = views + 1',
    ).bind(day, hour, path, catOf(path)).run();
  } catch (_) {
    /* The page never waits for the counter; a failed write must not surface. */
  }
  return new Response(null, { status: 204, headers: { 'cache-control': 'no-store' } });
}

async function handleStats(env) {
  try {
    const dayCutoff = dayFormat.format(new Date(Date.now() - 13 * 86400000));
    const today = dayFormat.format(new Date());
    const [byDay, byPath, byHour, byCat] = await env.DB.batch([
      env.DB.prepare('SELECT day, SUM(views) AS v FROM pv_daily WHERE day >= ? GROUP BY day ORDER BY day').bind(dayCutoff),
      env.DB.prepare('SELECT path, SUM(views) AS v FROM pv_daily WHERE day >= ? GROUP BY path ORDER BY v DESC LIMIT 10').bind(dayCutoff),
      env.DB.prepare('SELECT hour, SUM(views) AS v FROM pv_daily WHERE day = ? GROUP BY hour ORDER BY hour').bind(today),
      env.DB.prepare("SELECT COALESCE(cat, 'portfolio') AS c, SUM(views) AS v FROM pv_daily WHERE day >= ? GROUP BY c ORDER BY v DESC").bind(dayCutoff),
    ]);
    const days = (byDay.results || []).map((row) => ({ day: row.day, views: Number(row.v) || 0 }));
    const todayViews = days.filter((row) => row.day === today)
      .reduce((sum, row) => sum + row.views, 0);
    return json({
      ok: true,
      generated: new Date().toISOString(),
      today: todayViews,
      total14: days.reduce((sum, row) => sum + row.views, 0),
      activeDays: days.length,
      days,
      todayByHour: (byHour.results || []).map((row) => ({ hour: Number(row.hour), views: Number(row.v) || 0 })),
      top: (byPath.results || []).map((row) => ({ path: row.path, views: Number(row.v) || 0 })),
      byCategory: (byCat.results || []).map((row) => ({ cat: row.c, views: Number(row.v) || 0 })),
    }, 200);
  } catch (_) {
    return json({ ok: false, error: 'stats_unavailable' }, 503);
  }
}

async function injectBeacon(response) {
  try {
    const type = response.headers.get('content-type') || '';
    if (response.status !== 200 || type.indexOf('text/html') !== 0) return response;
    const html = await response.text();
    if (html.indexOf('/api/pv.js') !== -1 || html.indexOf('</head>') === -1) return response;
    const headers = new Headers(response.headers);
    headers.delete('content-encoding');
    headers.delete('content-length');
    headers.delete('etag');
    headers.delete('content-md5');
    return new Response(
      html.replace('</head>', '<script src="/api/pv.js" defer></script></head>'),
      { status: response.status, statusText: response.statusText, headers },
    );
  } catch (_) {
    return response;
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === '/api/pv.js') {
      return new Response(PV_JS, {
        headers: {
          'content-type': 'application/javascript; charset=utf-8',
          'cache-control': 'public, max-age=300',
        },
      });
    }
    if (url.pathname === '/api/pv' && request.method === 'POST') return handleCount(request, env);
    if (url.pathname === '/api/pv' && request.method !== 'POST') return json({ ok: false }, 405);
    if (url.pathname === '/api/pv/stats') return handleStats(env);
    const response = await fetch(request);
    return injectBeacon(response);
  },
};
