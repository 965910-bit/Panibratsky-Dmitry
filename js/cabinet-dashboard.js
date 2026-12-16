/* Cabinet dashboard: live KPI from /api/pv/stats + /api/rss + cloud counts.
   Everything is defensive: any failed fetch renders a friendly dash, never
   a blank box (lesson from the kanban incident). */
(function () {
  'use strict';

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function fmt(n) {
    return typeof n === 'number' ? n.toLocaleString('ru-RU') : '—';
  }

  function set(id, node) {
    var box = document.getElementById(id);
    if (box) { box.textContent = ''; box.appendChild(node); }
  }

  // Network here must never hang forever: VPN/adblock can stall requests,
  // and an eternal «Загрузка…» is worse than an honest error + retry.
  function fetchJson(url, ms) {
    var ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    var timer = ctrl ? setTimeout(function () { ctrl.abort(); }, ms || 10000) : null;
    return fetch(url, {
      headers: { accept: 'application/json' },
      signal: ctrl ? ctrl.signal : undefined,
    }).then(function (res) {
      if (timer) clearTimeout(timer);
      if (!res.ok) throw new Error('http_' + res.status);
      return res.json();
    }, function (err) {
      if (timer) clearTimeout(timer);
      throw err;
    });
  }

  function failBox(id, message, retry) {
    var box = document.getElementById(id);
    if (!box) return;
    box.textContent = '';
    box.appendChild(el('p', 'kpi-error', message));
    if (retry) {
      var btn = el('button', 'retry-btn', '🔄 Повторить');
      btn.addEventListener('click', retry);
      box.appendChild(btn);
    }
  }

  function netMessage(err) {
    var aborted = err && (err.name === 'AbortError' || String(err).indexOf('abort') >= 0);
    return aborted
      ? 'Сеть не отвечает дольше10 секунд — возможно, VPN или блокировка расширением. Проверьте соединение и нажмите «Повторить».'
      : 'Данные временно недоступны (ошибка загрузки). Нажмите «Повторить» или обновите страницу.';
  }

  // ---- KPI: page views ------------------------------------------------
  async function renderViews() {
    var box = document.getElementById('dashViews');
    if (!box) return;
    try {
      var data = await fetchJson('/api/pv/stats');
      if (!data.ok) throw new Error('stats');
      box.textContent = '';
      var grid = el('div', 'kpi-grid');
      var cards = [
        { label: '👁 Сегодня', value: fmt(data.today) },
        { label: '👁 За14 дней', value: fmt(data.total14) },
        { label: '📅 Активных дней', value: fmt(data.activeDays) },
      ];
      cards.forEach(function (c) {
        var k = el('div', 'kpi-card');
        k.appendChild(el('div', 'kpi-value', c.value));
        k.appendChild(el('div', 'kpi-label', c.label));
        grid.appendChild(k);
      });
      box.appendChild(grid);

      // mini bar chart of the last14 days
      var chart = el('div', 'kpi-bars');
      var max = Math.max.apply(null, (data.days || []).map(function (d) { return d.views; }).concat([1]));
      (data.days || []).forEach(function (d) {
        var col = el('div', 'kpi-bar-col');
        var bar = el('div', 'kpi-bar');
        bar.style.height = Math.max(4, Math.round((d.views / max) * 70)) + 'px';
        bar.title = d.day + ': ' + d.views;
        col.appendChild(bar);
        col.appendChild(el('div', 'kpi-bar-day', String(d.day).slice(5)));
        chart.appendChild(col);
      });
      box.appendChild(chart);

      if (data.top && data.top.length) {
        var top = el('div', 'kpi-top');
        top.appendChild(el('div', 'kpi-label', 'Топ страниц за14 дней:'));
        var ol = el('ol', 'kpi-toplist');
        data.top.slice(0, 5).forEach(function (t) {
          ol.appendChild(el('li', null, t.path + ' — ' + fmt(t.views)));
        });
        top.appendChild(ol);
        box.appendChild(top);
      }
      renderClicks(data);
    } catch (e) {
      failBox('dashViews', netMessage(e), renderViews);
      set('dashClicks', el('p', 'kpi-note', 'Кликабельность появится после доступности статистики.'));
    }
  }

  // ---- Clickability: first-party goal events (pv_events) ----------------
  function renderClicks(data) {
    var box = document.getElementById('dashClicks');
    if (!box) return;
    box.textContent = '';
    var clicks = data.clicks || [];
    if (!clicks.length) {
      box.appendChild(el('p', 'kpi-note',
        'Пока нет данных о кликах: цели копятся со следующего обновления воркера (просмотры выше уже живые).'));
      return;
    }
    var total = clicks.reduce(function (s, c) { return s + c.clicks; }, 0);
    var grid = el('div', 'kpi-grid');
    [
      { label: '🖱 Кликов за14 дней', value: fmt(total) },
      { label: '🎯 Целей срабатывало', value: String(clicks.length) },
    ].forEach(function (c) {
      var k = el('div', 'kpi-card');
      k.appendChild(el('div', 'kpi-value', c.value));
      k.appendChild(el('div', 'kpi-label', c.label));
      grid.appendChild(k);
    });
    box.appendChild(grid);

    var list = el('div', 'kpi-top');
    list.appendChild(el('div', 'kpi-label', 'Топ целей (клики):'));
    var ol = el('ol', 'kpi-toplist');
    clicks.slice(0, 8).forEach(function (c) {
      ol.appendChild(el('li', null, c.ev + ' — ' + fmt(c.clicks)));
    });
    list.appendChild(ol);
    box.appendChild(list);

    var byPath = (data.clicksByPath || []).slice(0, 6);
    if (byPath.length) {
      var pl = el('div', 'kpi-top');
      pl.appendChild(el('div', 'kpi-label', 'Где кликали (страница → цель):'));
      var pol = el('ol', 'kpi-toplist');
      byPath.forEach(function (c) {
        pol.appendChild(el('li', null, c.path + ' → ' + c.ev + ' — ' + fmt(c.clicks)));
      });
      pl.appendChild(pol);
      box.appendChild(pl);
    }
  }

  // ---- Fresh publications from /api/rss --------------------------------
  async function renderRss() {
    var box = document.getElementById('dashRss');
    if (!box) return;
    try {
      var data = await fetchJson('/api/rss');
      var items = (data.items || []).slice(0, 6);
      if (!items.length) throw new Error('empty');
      box.textContent = '';
      var ul = el('ul', 'kpi-rss');
      items.forEach(function (it) {
        var li = el('li');
        var a = el('a', null, it.t || it.title || 'Без названия');
        a.href = it.l || it.link || '#';
        a.target = '_blank';
        a.rel = 'noopener';
        li.appendChild(a);
        var meta = [it.s || it.source, (it.d || it.date || '').toString().slice(0, 10)]
          .filter(Boolean).join(' · ');
        if (meta) li.appendChild(el('span', 'kpi-rss-meta', ' — ' + meta));
        ul.appendChild(li);
      });
      box.appendChild(ul);
      var feeds = (data.feeds_ok || []).length;
      box.appendChild(el('p', 'kpi-note', 'Источников в порядке: ' + feeds
        + (data.feeds_bad && data.feeds_bad.length ? ', с ошибкой: ' + data.feeds_bad.length : '')));
    } catch (e) {
      failBox('dashRss', netMessage(e), renderRss);
    }
  }

  // ---- Cloud counts (kanban + comments) — only after owner login -------
  async function renderCloud() {
    var box = document.getElementById('dashCloud');
    if (!box) return;
    var store = window.SCMStore;
    if (!store || !store.configured) {
      set('dashCloud', el('p', 'kpi-note', 'Supabase не настроен.'));
      return;
    }
    try {
      var authed = await store.ensureAuth();
      if (!authed) {
        set('dashCloud', el('p', 'kpi-note', 'Войдите на вкладке «🗂 Канбан» — здесь появятся счётчики доски и очереди модерации.'));
        return;
      }
      var cards = await store.kanban.list();
      var pending = await store.moderation.list('pending');
      var box2 = document.getElementById('dashCloud');
      box2.textContent = '';
      var grid = el('div', 'kpi-grid');
      var cols = { backlog: 0, doing: 0, done: 0 };
      cards.forEach(function (c) { if (cols[c.col] !== undefined) cols[c.col]++; });
      [
        { label: '🗂 Бэклог', value: String(cols.backlog) },
        { label: '🔧 В работе', value: String(cols.doing) },
        { label: '✅ Готово', value: String(cols.done) },
        { label: '💬 На модерации', value: String(pending.length) },
      ].forEach(function (c) {
        var k = el('div', 'kpi-card');
        k.appendChild(el('div', 'kpi-value', c.value));
        k.appendChild(el('div', 'kpi-label', c.label));
        grid.appendChild(k);
      });
      box2.appendChild(grid);
      var pct = cards.length ? Math.round((cols.done / cards.length) * 100) : 0;
      box2.appendChild(el('p', 'kpi-note', 'Прогресс доски: ' + pct + '% (' + cols.done + ' из ' + cards.length + ')'));
    } catch (e) {
      set('dashCloud', el('p', 'kpi-note', 'Счётчики облака недоступны: ' + (e && e.message ? e.message : e)));
    }
  }

  function renderStatus() {
    var store = window.SCMStore;
    var hasCfg = !!window.SCM_SUPABASE;
    var ok = !!(store && store.configured);
    var p = el('p', 'kpi-note');
    if (!hasCfg) {
      p.textContent = '⚠ Файл конфигурации Supabase не загрузился (блокировка VPN/расширением?) — обновите страницу: Ctrl+F5.';
      p.className = 'kpi-error';
    } else if (!ok) {
      p.textContent = 'Supabase: конфигурация пуста — обновите страницу (Ctrl+F5).';
      p.className = 'kpi-error';
    } else {
      p.textContent = 'Supabase: настроен ✅ · Кабинет MAX · ' + new Date().toLocaleString('ru-RU');
    }
    set('dashStatus', p);
  }

  function init() {
    renderStatus();
    renderViews();
    renderRss();
    renderCloud();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
