/* First-party pageview counter for scm-news.ru.
 *
 * One Cloudflare Worker in front of GitHub Pages does three jobs:
 *   GET  /api/pv.js      - serve the cookieless beacon;
 *   POST /api/pv         - count one pageview into D1 (bot-filtered, DNT-aware);
 *   GET  /api/pv/stats   - aggregate JSON for the owner's cabinet (Bearer token);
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
/* Cabinet pages (and the demo) are owner-only, so they are excluded from
   counting and from every stats query. */
function isPrivatePath(path) {
  return path.indexOf('/cabinet') === 0 || path.indexOf('/kabinet') === 0;
}
const PUBLIC_ONLY = "path NOT LIKE '/cabinet%' AND path NOT LIKE '/kabinet%'";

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
      // Stats need a bearer token; the cabinet is same-origin, so no CORS.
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
  /* Owner's cabinet is not visitor traffic: never store it. */
  if (isPrivatePath(path)) return new Response(null, { status: 204, headers: { 'cache-control': 'no-store' } });
  const day = dayFormat.format(new Date());
  const parsed = Number(hourFormat.format(new Date()));
  const hour = Number.isInteger(parsed) && parsed >= 0 && parsed <= 23 ? parsed : 0;
  /* Optional first-party click goal: fixed enum id only (visitor-events.js
     sends constants), same privacy model as views - day/path/goal. */
  const ev = payload && typeof payload.e === 'string' && /^[a-z][a-z0-9_]{0,63}$/.test(payload.e)
    ? payload.e : '';
  if (ev) {
    try {
      await env.DB.prepare(
        'INSERT INTO pv_events (day, path, ev, clicks) VALUES (?, ?, ?, 1) '
        + 'ON CONFLICT (day, path, ev) DO UPDATE SET clicks = clicks + 1',
      ).bind(day, path, ev).run();
      return new Response(null, { status: 204, headers: { 'cache-control': 'no-store' } });
    } catch (_) {
      return new Response(null, { status: 204, headers: { 'cache-control': 'no-store' } });
    }
  }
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

/* Stats are private: only a signed-in Supabase user (the owner, sign-ups
   are disabled) may read them. The token is checked server-side against
   Supabase Auth, so nothing in the browser or the repo grants access. */
async function isOwnerSession(request, env) {
  const m = /^Bearer\s+([A-Za-z0-9._-]{20,4096})$/i.exec(request.headers.get('authorization') || '');
  if (!m || !env.SUPABASE_URL || !env.SUPABASE_ANON_KEY) return false;
  try {
    const res = await fetch(String(env.SUPABASE_URL).replace(/\/+$/, '') + '/auth/v1/user', {
      headers: { apikey: env.SUPABASE_ANON_KEY, authorization: 'Bearer ' + m[1] },
    });
    return res.status === 200;
  } catch (_) {
    return false;
  }
}

async function handleStats(request, env) {
  if (!(await isOwnerSession(request, env))) {
    return json({ ok: false, error: 'unauthorized' }, 401, { 'www-authenticate': 'Bearer' });
  }
  try {
    const dayCutoff = dayFormat.format(new Date(Date.now() - 13 * 86400000));
    const today = dayFormat.format(new Date());
    const [byDay, byPath, byHour, byCat] = await env.DB.batch([
      env.DB.prepare('SELECT day, SUM(views) AS v FROM pv_daily WHERE day >= ? AND ' + PUBLIC_ONLY + ' GROUP BY day ORDER BY day').bind(dayCutoff),
      env.DB.prepare('SELECT path, SUM(views) AS v FROM pv_daily WHERE day >= ? AND ' + PUBLIC_ONLY + ' GROUP BY path ORDER BY v DESC LIMIT 10').bind(dayCutoff),
      env.DB.prepare('SELECT hour, SUM(views) AS v FROM pv_daily WHERE day = ? AND ' + PUBLIC_ONLY + ' GROUP BY hour ORDER BY hour').bind(today),
      env.DB.prepare("SELECT COALESCE(cat, 'portfolio') AS c, SUM(views) AS v FROM pv_daily WHERE day >= ? AND " + PUBLIC_ONLY + " GROUP BY c ORDER BY v DESC").bind(dayCutoff),
    ]);
    /* Click goals live in pv_events; if provisioning has not created it
       yet, views must keep working - degrade to empty click stats. */
    let clicks = [];
    let clicksByPath = [];
    try {
      const [byEv, byPathEv] = await env.DB.batch([
        env.DB.prepare('SELECT ev, SUM(clicks) AS c FROM pv_events WHERE day >= ? AND ' + PUBLIC_ONLY + ' GROUP BY ev ORDER BY c DESC LIMIT 20').bind(dayCutoff),
        env.DB.prepare('SELECT path, ev, SUM(clicks) AS c FROM pv_events WHERE day >= ? AND ' + PUBLIC_ONLY + ' GROUP BY path, ev ORDER BY c DESC LIMIT 30').bind(dayCutoff),
      ]);
      clicks = (byEv.results || []).map((row) => ({ ev: row.ev, clicks: Number(row.c) || 0 }));
      clicksByPath = (byPathEv.results || []).map((row) => ({ path: row.path, ev: row.ev, clicks: Number(row.c) || 0 }));
    } catch (_) {
      clicks = [];
      clicksByPath = [];
    }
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
      /* Clickability: fixed first-party goal ids aggregated over14 days. */
      clicks,
      clicksByPath,
    }, 200);
  } catch (_) {
    return json({ ok: false, error: 'stats_unavailable' }, 503);
  }
}

/* RSS digest on demand (idea: агрегация RSS). Fetches the feed list from
   /config/rss-feeds.json on this origin, pulls each feed server-side,
   caches the merged result for5 minutes. No repo commits involved. */
function decodeEntities(text) {
  return String(text)
    .replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, '$1')
    .replace(/&lt;/g, '<').replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"').replace(/&#39;/g, "'")
    .replace(/&#(\d+);/g, function (_, n) { return String.fromCharCode(Number(n)); })
    .replace(/&amp;/g, '&').replace(/&nbsp;/g, ' ');
}

function pickTag(block, tag) {
  var m = block.match(new RegExp('<' + tag + '[^>]*>([\\s\\S]*?)</' + tag + '>', 'i'));
  if (!m) return '';
  return decodeEntities(m[1].replace(/<[^>]+>/g, '')).trim();
}

async function handleRss() {
  const cacheKey = new Request('https://scm-news.ru/api/rss');
  try {
    const hit = await caches.default.match(cacheKey);
    if (hit) return hit;
  } catch (_) {}
  let cfg = { feeds: [] };
  try {
    const cfgRes = await fetch('https://scm-news.ru/config/rss-feeds.json',
      { headers: { accept: 'application/json' } });
    if (cfgRes.ok) cfg = await cfgRes.json();
  } catch (_) {}
  const items = [];
  const ok = [];
  const bad = [];
  for (const feed of (cfg.feeds || [])) {
    try {
      const res = await fetch(feed.url, {
        headers: {
          'user-agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36',
          accept: 'application/rss+xml,application/xml,text/xml,*/*',
        },
      });
      if (!res.ok) { bad.push(feed.title + ':' + res.status); continue; }
      const xml = await res.text();
      const blocks = xml.match(/<item[\s>][\s\S]*?<\/item>/gi) || [];
      let n = 0;
      for (const block of blocks.slice(0, 25)) {
        const title = pickTag(block, 'title');
        let link = pickTag(block, 'link');
        if (!link) {
          const hm = block.match(/<link[^>]*href=["']([^"']+)["']/i);
          if (hm) link = decodeEntities(hm[1]);
        }
        if (!title || !link) continue;
        /* Feed content is untrusted: only http(s) links ever leave this
           endpoint (a javascript: URL would execute in the cabinet). */
        if (!/^https?:\/\//i.test(link)) continue;
        items.push({
          t: title.slice(0, 300), l: link.slice(0, 500),
          d: pickTag(block, 'pubDate') || pickTag(block, 'date'),
          s: feed.title || feed.url,
        });
        n += 1;
      }
      ok.push(feed.title + ':' + n);
    } catch (_) {
      bad.push(feed.title + ':error');
    }
  }
  const seen = new Set();
  const merged = [];
  for (const rec of items) {
    if (seen.has(rec.l)) continue;
    seen.add(rec.l);
    merged.push(rec);
    if (merged.length >= 15) break;
  }
  const payload = {
    generated: new Date().toISOString(),
    feeds_ok: ok, feeds_bad: bad, items: merged,
  };
  const response = json(payload, 200, { 'cache-control': 'public, max-age=300' });
  try { caches.default.put(cacheKey, response.clone()); } catch (_) {}
  return response;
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

const STATIC_EXT = /\.(?:css|js|map|jpe?g|png|webp|gif|svg|ico|woff2?|ttf|otf|pdf|mp4|webm|mp3)$/i;

/* Origin resilience: static assets live at the edge for an hour (survives
   origin blips and shortens the path for RU visitors), HTML gets a60-second
   edge copy so a flaky origin cannot make the site open "every other time".
   One transparent retry covers transient origin errors. No cookies are
   involved anywhere on this origin, so shared caching is safe. */
async function proxyOrigin(request, url) {
  const isGet = request.method === 'GET';
  if (isGet && STATIC_EXT.test(url.pathname)) {
    try {
      const hit = await caches.default.match(request);
      if (hit) return hit;
    } catch (_) {}
    try {
      const res = await fetch(request, { cf: { cacheEverything: true, cacheTtl: 3600 } });
      if (res && res.status === 200) {
        try { caches.default.put(request, res.clone()); } catch (_) {}
      }
      return res;
    } catch (_) {
      return new Response('asset_unavailable', { status: 502 });
    }
  }
  /* HTML and everything else: plain fetch with one retry. Never rewrap the
     body into a hand-built Response — copying origin's content-length /
     content-encoding onto a decoded body blanked pages in real browsers
     (regression of 2026-12-16; urllib probes without gzip missed it). */
  try {
    return await fetch(request);
  } catch (_) {
    try {
      return await fetch(request);
    } catch (_) {
      return new Response('origin_unavailable', { status: 502 });
    }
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
    if (url.pathname === '/api/pv/stats') return handleStats(request, env);
    if (url.pathname === '/api/rss') return handleRss();
    const response = await proxyOrigin(request, url);
    return injectBeacon(response);
  },
};
