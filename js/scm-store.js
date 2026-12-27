/* SCM storage adapter: Supabase (REST + Auth) when configured,
   localStorage fallback for the personal kanban demo.
   Public comments: anon read of published rows + anon insert (pending).
   Kanban and moderation: Supabase Auth (owner account only, RLS). */
(function () {
  'use strict';
  var cfg = window.SCM_SUPABASE || {};
  var url = String(cfg.url || '').replace(/\/+$/, '');
  var anon = String(cfg.anonKey || '');
  var configured = !!url && !!anon;
  var LS_KANBAN = 'scm_kanban_v1';
  var LS_SUBS = 'scm_subscribers_v1';
  var LS_LEADS = 'scm_leads_v1';

  var PRIORITIES = ['high', 'medium', 'low'];
  function normPriority(p) {
    return PRIORITIES.indexOf(p) >= 0 ? p : 'medium';
  }
  function normDue(d) {
    if (!d) return null;
    var s = String(d).slice(0, 10);
    return /^\d{4}-\d{2}-\d{2}$/.test(s) ? s : null;
  }
  var SESSION = 'scm_kanban_session_v1';
  var accessToken = null;

  function lsGet(key, fallback) {
    try {
      var raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (e) { return fallback; }
  }
  function lsSet(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* quota */ }
  }

  async function rest(method, path, body) {
    var headers = { 'content-type': 'application/json', apikey: anon, accept: 'application/json' };
    if (accessToken) headers.Authorization = 'Bearer ' + accessToken;
    var res = await fetch(url + path, {
      method: method, headers: headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!res.ok) throw new Error('store_http_' + res.status);
    // POST без заголовка Prefer отвечает 201 с пустым телом: не пытаемся парсить пустоту.
    var text = await res.text();
    return text ? JSON.parse(text) : null;
  }

  async function authSignIn(email, password) {
    if (!configured) throw new Error('store_not_configured');
    var res = await fetch(url + '/auth/v1/token?grant_type=password', {
      method: 'POST',
      headers: { 'content-type': 'application/json', apikey: anon },
      body: JSON.stringify({ email: email, password: password }),
    });
    if (!res.ok) throw new Error('store_auth_' + res.status);
    var data = await res.json();
    accessToken = data.access_token || null;
    try {
      sessionStorage.setItem(SESSION, JSON.stringify({ refresh: data.refresh_token || '' }));
    } catch (e) { /* private mode */ }
    return true;
  }

  async function signUp(email, password) {
    if (!configured) throw new Error('store_not_configured');
    var res = await fetch(url + '/auth/v1/signup', {
      method: 'POST',
      headers: { 'content-type': 'application/json', apikey: anon },
      body: JSON.stringify({ email: email, password: password }),
    });
    if (!res.ok) throw new Error('store_signup_' + res.status);
    var data = await res.json();
    if (data && data.access_token) {
      accessToken = data.access_token;
      try {
        sessionStorage.setItem(SESSION, JSON.stringify({ refresh: data.refresh_token || '' }));
      } catch (e) { /* private mode */ }
    }
    return true;
  }

  async function ensureAuth() {
    if (accessToken) return true;
    var saved = null;
    try { saved = JSON.parse(sessionStorage.getItem(SESSION) || 'null'); } catch (e) { saved = null; }
    if (!saved || !saved.refresh) return false;
    var res = await fetch(url + '/auth/v1/token?grant_type=refresh_token', {
      method: 'POST',
      headers: { 'content-type': 'application/json', apikey: anon },
      body: JSON.stringify({ refresh_token: saved.refresh }),
    });
    if (!res.ok) { try { sessionStorage.removeItem(SESSION); } catch (e) {} return false; }
    var data = await res.json();
    accessToken = data.access_token || null;
    return !!accessToken;
  }

  function signOut() {
    accessToken = null;
    try { sessionStorage.removeItem(SESSION); } catch (e) {}
  }

  // ---- public comments -------------------------------------------------
  async function listComments(page) {
    if (!configured) return [];
    var data = await rest('GET', '/rest/v1/comments?select=author,body,reply,created_at'
      + '&page=eq.' + encodeURIComponent(page)
      + '&status=eq.published&order=created_at.desc&limit=100');
    return Array.isArray(data) ? data : [];
  }

  async function addComment(page, author, body, honeypot) {
    if (!configured) throw new Error('store_not_configured');
    // status stays 'pending' (server CHECK), honeypot must be empty (RLS CHECK)
    await rest('POST', '/rest/v1/comments', {
      page: String(page).slice(0, 300),
      author: String(author).slice(0, 80),
      body: String(body).slice(0, 2000),
      website: String(honeypot || '').slice(0, 200),
    });
    return true;
  }

  // ---- reviews (stored as comments with page = /reviews.html) ----------
  var REVIEW_PAGE = '/reviews.html';
  async function addReview(r) {
    if (!configured) throw new Error('store_not_configured');
    var name = String(r.author || '').trim();
    var body = String(r.body || '').trim();
    var position = String(r.position || '').trim();
    var rating = Math.round(Number(r.rating));
    if (name.length < 2 || name.length > 80) throw new Error('review_author');
    if (position.length < 2 || position.length > 120) throw new Error('review_position');
    if (!(rating >= 1 && rating <= 5)) throw new Error('review_rating');
    if (body.length < 80 || body.length > 2000) throw new Error('review_body');
    var open = !!r.companyPublic;
    var company = open ? String(r.company || '').trim().slice(0, 200) : '';
    await rest('POST', '/rest/v1/comments', {
      page: REVIEW_PAGE,
      author: name,
      body: body,
      website: '',
      rating: rating,
      position: position,
      company: open && company ? company : null,
      company_public: open && !!company,
    });
    return true;
  }
  async function listPublishedReviews() {
    if (!configured) return [];
    var data = await rest('GET', '/rest/v1/comments?select=author,body,rating,position,company,reply,created_at'
      + '&page=eq.' + encodeURIComponent(REVIEW_PAGE)
      + '&status=eq.published&order=created_at.desc&limit=100');
    return Array.isArray(data) ? data : [];
  }

  // ---- owner: kanban (localStorage fallback when unconfigured) ---------
  function localKanban() {
    var cards = lsGet(LS_KANBAN, null);
    if (!Array.isArray(cards)) {
      cards = [
        { id: 'c1', title: 'Добро пожаловать', note: 'Личная доска. Supabase не настроен — карточки хранятся только в этом браузере.', col: 'backlog', position: 0, priority: 'medium', due: null },
      ];
      lsSet(LS_KANBAN, cards);
    }
    // Upgrade older local cards with the new fields.
    cards.forEach(function (c) {
      if (!c.priority) c.priority = 'medium';
      if (c.due === undefined) c.due = null;
    });
    return cards;
  }

  var kanban = {
    list: async function () {
      if (!configured) return localKanban();
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      var data = await rest('GET', '/rest/v1/kanban_cards?select=*&order=position.asc,created_at.asc');
      return Array.isArray(data) ? data : [];
    },
    add: async function (title, note, col, opts) {
      opts = opts || {};
      var priority = normPriority(opts.priority);
      var due = normDue(opts.due);
      if (!configured) {
        var cards = localKanban();
        var card = {
          id: 'c' + Date.now().toString(36),
          title: String(title).slice(0, 200),
          note: String(note || '').slice(0, 1000),
          col: col || 'backlog',
          position: cards.length,
          priority: priority,
          due: due,
          created_at: new Date().toISOString(),
        };
        cards.push(card); lsSet(LS_KANBAN, cards);
        return card;
      }
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      return rest('POST', '/rest/v1/kanban_cards', {
        title: String(title).slice(0, 200),
        note: String(note || '').slice(0, 1000),
        col: col || 'backlog',
        position: Date.now() % 100000,
        priority: priority,
        due: due,
      });
    },
    // Edit any card fields (title/note/priority/due) in place.
    update: async function (id, patch) {
      patch = patch || {};
      var clean = { updated_at: new Date().toISOString() };
      if (patch.title !== undefined) clean.title = String(patch.title).slice(0, 200);
      if (patch.note !== undefined) clean.note = String(patch.note || '').slice(0, 1000);
      if (patch.priority !== undefined) clean.priority = normPriority(patch.priority);
      if (patch.due !== undefined) clean.due = normDue(patch.due);
      if (!configured) {
        var cards = localKanban().map(function (c) {
          if (c.id === id) Object.keys(clean).forEach(function (k) { if (k !== 'updated_at') c[k] = clean[k]; });
          return c;
        });
        lsSet(LS_KANBAN, cards); return true;
      }
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      await rest('PATCH', '/rest/v1/kanban_cards?id=eq.' + encodeURIComponent(id), clean);
      return true;
    },
    move: async function (id, col, position) {
      if (!configured) {
        var cards = localKanban().map(function (c) {
          if (c.id === id) { c.col = col; if (typeof position === 'number') c.position = position; }
          return c;
        });
        lsSet(LS_KANBAN, cards); return true;
      }
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      var patch = { col: col, updated_at: new Date().toISOString() };
      if (typeof position === 'number') patch.position = position;
      await rest('PATCH', '/rest/v1/kanban_cards?id=eq.' + encodeURIComponent(id), patch);
      return true;
    },
    remove: async function (id) {
      if (!configured) {
        lsSet(LS_KANBAN, localKanban().filter(function (c) { return c.id !== id; }));
        return true;
      }
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      await rest('DELETE', '/rest/v1/kanban_cards?id=eq.' + encodeURIComponent(id));
      return true;
    },
  };

  // ---- owner: comment moderation ---------------------------------------
  var moderation = {
    list: async function (status) {
      if (!configured) throw new Error('store_not_configured');
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      var data = await rest('GET', '/rest/v1/comments?select=id,page,author,body,status,reply,created_at'
        + '&status=eq.' + encodeURIComponent(status || 'pending')
        + '&page=neq.' + encodeURIComponent(REVIEW_PAGE)
        + '&order=created_at.asc&limit=200');
      return Array.isArray(data) ? data : [];
    },
    setStatus: async function (id, status) {
      if (!configured) throw new Error('store_not_configured');
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      await rest('PATCH', '/rest/v1/comments?id=eq.' + encodeURIComponent(id), { status: status });
      return true;
    },
    // Auto-answer: publish the comment and attach the owner's reply in one step.
    replyWith: async function (id, reply) {
      if (!configured) throw new Error('store_not_configured');
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      await rest('PATCH', '/rest/v1/comments?id=eq.' + encodeURIComponent(id), {
        status: 'published',
        reply: String(reply || '').slice(0, 2000),
      });
      return true;
    },
    // Delete a comment entirely (spam cleanup).
    remove: async function (id) {
      if (!configured) throw new Error('store_not_configured');
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      await rest('DELETE', '/rest/v1/comments?id=eq.' + encodeURIComponent(id));
      return true;
    },
    // Bulk status change for a whole queue (approve-all / reject-all).
    bulk: async function (ids, status) {
      if (!configured) throw new Error('store_not_configured');
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      var done = 0;
      for (var i = 0; i < (ids || []).length; i++) {
        await rest('PATCH', '/rest/v1/comments?id=eq.' + encodeURIComponent(ids[i]), { status: status });
        done++;
      }
      return done;
    },
  };

  // ---- owner: reviews moderation (full CRUD on /reviews.html rows) -------
  var REVIEW_FIELDS = ['author', 'body', 'rating', 'position', 'company', 'company_public', 'status', 'reply'];
  var reviews = {
    // Owner adds a review by hand (e.g. collected from contacts).
    // Stored as pending first (RLS insert rule), then published if asked.
    create: async function (r) {
      if (!configured) throw new Error('store_not_configured');
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      var name = String(r.author || '').trim();
      var body = String(r.body || '').trim();
      var position = String(r.position || '').trim();
      var rating = Math.round(Number(r.rating));
      if (name.length < 1 || name.length > 80) throw new Error('review_author');
      if (body.length < 20 || body.length > 2000) throw new Error('review_body');
      if (position && (position.length < 2 || position.length > 120)) throw new Error('review_position');
      if (!(rating >= 1 && rating <= 5)) throw new Error('review_rating');
      var open = !!r.companyPublic;
      var company = open ? String(r.company || '').trim().slice(0, 200) : '';
      var id = (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : null;
      if (!id) throw new Error('store_no_uuid');
      await rest('POST', '/rest/v1/comments', {
        id: id,
        page: REVIEW_PAGE,
        author: name,
        body: body,
        website: '',
        rating: rating,
        position: position || null,
        company: company || null,
        company_public: !!company && open,
      });
      if (r.publish) {
        await rest('PATCH', '/rest/v1/comments?id=eq.' + encodeURIComponent(id), { status: 'published' });
      }
      return id;
    },
    list: async function (status) {
      if (!configured) throw new Error('store_not_configured');
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      var filter = status && status !== 'all' ? '&status=eq.' + encodeURIComponent(status) : '';
      var data = await rest('GET', '/rest/v1/comments?select=id,author,body,rating,position,company,company_public,status,reply,created_at'
        + '&page=eq.' + encodeURIComponent(REVIEW_PAGE) + filter
        + '&order=created_at.desc&limit=500');
      return Array.isArray(data) ? data : [];
    },
    // Partial update: only whitelisted fields; company is cleared when not public.
    update: async function (id, fields) {
      if (!configured) throw new Error('store_not_configured');
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      var patch = {};
      REVIEW_FIELDS.forEach(function (k) { if (k in fields) patch[k] = fields[k]; });
      if ('author' in patch) patch.author = String(patch.author || '').trim().slice(0, 80);
      // Empty optional fields must be NULL: the table rejects '' for position (2-120 chars or NULL)
      // and for company (company is allowed only when company_public is true).
      if ('position' in patch) patch.position = String(patch.position || '').trim().slice(0, 120) || null;
      if ('company' in patch) patch.company = String(patch.company || '').trim().slice(0, 200) || null;
      if ('company_public' in patch) patch.company_public = !!patch.company_public;
      if (!patch.company_public) patch.company = null;
      if ('status' in patch && ['pending', 'published', 'rejected'].indexOf(patch.status) < 0) throw new Error('review_status');
      await rest('PATCH', '/rest/v1/comments?id=eq.' + encodeURIComponent(id) + '&page=eq.' + encodeURIComponent(REVIEW_PAGE), patch);
      return true;
    },
    remove: async function (id) {
      if (!configured) throw new Error('store_not_configured');
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      await rest('DELETE', '/rest/v1/comments?id=eq.' + encodeURIComponent(id) + '&page=eq.' + encodeURIComponent(REVIEW_PAGE));
      return true;
    },
  };

  // ---- owner: email subscribers (Supabase cloud, localStorage fallback) --
  var subscribers = {
    list: async function () {
      if (!configured) return lsGet(LS_SUBS, []);
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      var data = await rest('GET', '/rest/v1/subscribers?select=*&order=created_at.desc&limit=1000');
      return Array.isArray(data) ? data : [];
    },
    add: async function (email, source) {
      email = String(email || '').trim().toLowerCase();
      if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) throw new Error('store_bad_email');
      if (!configured) {
        var rows = lsGet(LS_SUBS, []);
        if (rows.some(function (r) { return r.email === email; })) return { duplicate: true };
        var row = { id: 's' + Date.now().toString(36), email: email, source: source || 'cabinet', created_at: new Date().toISOString() };
        rows.unshift(row); lsSet(LS_SUBS, rows);
        return row;
      }
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      return rest('POST', '/rest/v1/subscribers', { email: email, source: source || 'cabinet' });
    },
    remove: async function (id) {
      if (!configured) { lsSet(LS_SUBS, lsGet(LS_SUBS, []).filter(function (r) { return r.id !== id; })); return true; }
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      await rest('DELETE', '/rest/v1/subscribers?id=eq.' + encodeURIComponent(id));
      return true;
    },
  };

  // ---- owner: collaboration/HR leads (Supabase cloud pipeline) -----------
  var leadsStore = {
    list: async function () {
      if (!configured) return lsGet(LS_LEADS, []);
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      var data = await rest('GET', '/rest/v1/leads?select=*&order=created_at.desc&limit=1000');
      return Array.isArray(data) ? data : [];
    },
    add: async function (fields) {
      fields = fields || {};
      var name = String(fields.name || '').trim().slice(0, 120);
      if (!name) throw new Error('store_bad_name');
      var payload = {
        name: name,
        contact: String(fields.contact || '').trim().slice(0, 200),
        kind: String(fields.kind || 'general').slice(0, 40),
        note: String(fields.note || '').slice(0, 2000),
      };
      if (!configured) {
        var rows = lsGet(LS_LEADS, []);
        var row = Object.assign({ id: 'l' + Date.now().toString(36), status: 'new', created_at: new Date().toISOString() }, payload);
        rows.unshift(row); lsSet(LS_LEADS, rows);
        return row;
      }
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      return rest('POST', '/rest/v1/leads', payload);
    },
    setStatus: async function (id, status) {
      if (['new', 'in_progress', 'done'].indexOf(status) < 0) throw new Error('store_bad_status');
      if (!configured) {
        lsSet(LS_LEADS, lsGet(LS_LEADS, []).map(function (r) { if (r.id === id) r.status = status; return r; }));
        return true;
      }
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      await rest('PATCH', '/rest/v1/leads?id=eq.' + encodeURIComponent(id), { status: status });
      return true;
    },
    remove: async function (id) {
      if (!configured) { lsSet(LS_LEADS, lsGet(LS_LEADS, []).filter(function (r) { return r.id !== id; })); return true; }
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      await rest('DELETE', '/rest/v1/leads?id=eq.' + encodeURIComponent(id));
      return true;
    },
  };

  window.SCMStore = {
    configured: configured,
    signIn: authSignIn,
    signUp: signUp,
    signOut: signOut,
    ensureAuth: ensureAuth,
    getAccessToken: async function () { return (await ensureAuth()) ? accessToken : null; },
    listComments: listComments,
    addComment: addComment,
    kanban: kanban,
    moderation: moderation,
    reviews: reviews,
    addReview: addReview,
    listPublishedReviews: listPublishedReviews,
    subscribers: subscribers,
    leads: leadsStore,
  };
})();
