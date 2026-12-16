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
    if (res.status === 204) return null;
    return res.json();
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

  // ---- owner: kanban (localStorage fallback when unconfigured) ---------
  function localKanban() {
    var cards = lsGet(LS_KANBAN, null);
    if (!Array.isArray(cards)) {
      cards = [
        { id: 'c1', title: 'Добро пожаловать', note: 'Личная доска. Supabase не настроен — карточки хранятся только в этом браузере.', col: 'backlog', position: 0 },
      ];
      lsSet(LS_KANBAN, cards);
    }
    return cards;
  }

  var kanban = {
    list: async function () {
      if (!configured) return localKanban();
      if (!(await ensureAuth())) throw new Error('store_auth_required');
      var data = await rest('GET', '/rest/v1/kanban_cards?select=*&order=position.asc,created_at.asc');
      return Array.isArray(data) ? data : [];
    },
    add: async function (title, note, col) {
      if (!configured) {
        var cards = localKanban();
        var card = {
          id: 'c' + Date.now().toString(36),
          title: String(title).slice(0, 200),
          note: String(note || '').slice(0, 1000),
          col: col || 'backlog',
          position: cards.length,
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
      });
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
  };

  window.SCMStore = {
    configured: configured,
    signIn: authSignIn,
    signUp: signUp,
    signOut: signOut,
    ensureAuth: ensureAuth,
    listComments: listComments,
    addComment: addComment,
    kanban: kanban,
    moderation: moderation,
  };
})();
