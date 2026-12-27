/* Cabinet dashboard MAX «НЕОН»:
   - live pulse: auto-refresh every60s while the tab is visible, last-good
     data is kept on failure (banner + retry, never silent zeros);
   - KPI with count-up, period deltas (today vs yesterday,7 vs prev7) and
     a linear-regression forecast for the next7 days;
   - charts: category doughnut, hourly pulse, click-goal bars;
   - auto-insights: rule-based textual takeaways (peak hour, share leaders,
     weekly growth, RSS freshness, SEO heuristics);
   - attention strip: overdue kanban cards + pending comments (collapses
     to "all clear" when there is nothing to do);
   - CSV export of the raw stats. */
(function () {
  'use strict';

  var lastStats = null;
  var charts = {};
  var liveTimer = null;

  // Accepts either a class string (el('div','card')) or an attrs object
  // (el('div',{class:'card'})) — both styles are used across cabinet modules.
  function el(tag, attrs, text) {
    var node = document.createElement(tag);
    if (typeof attrs === 'string') node.className = attrs;
    else if (attrs) Object.keys(attrs).forEach(function (k) { node.setAttribute(k, attrs[k]); });
    if (text != null) node.textContent = text;
    return node;
  }

  // Only http(s) links from untrusted feeds — a javascript: URL would run
  // in the cabinet origin (session tokens live in sessionStorage).
  function safeHttpUrl(u) {
    try {
      var x = new URL(String(u), location.href);
      return (x.protocol === 'https:' || x.protocol === 'http:') ? x.href : null;
    } catch (e) { return null; }
  }

  function fmt(n) {
    return typeof n === 'number' ? n.toLocaleString('ru-RU') : '—';
  }

  function set(id, node) {
    var box = document.getElementById(id);
    if (box) { box.textContent = ''; box.appendChild(node); }
  }

  function toast(msg, kind) {
    if (window.CAB && window.CAB.toast) window.CAB.toast(msg, kind);
  }

  function fetchJson(url, ms, extraHeaders) {
    var ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    var timer = ctrl ? setTimeout(function () { ctrl.abort(); }, ms || 10000) : null;
    var headers = { accept: 'application/json' };
    if (extraHeaders) Object.keys(extraHeaders).forEach(function (k) { headers[k] = extraHeaders[k]; });
    return fetch(url, {
      headers: headers,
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
      ? 'Сеть не отвечает дольше10 секунд — возможно, VPN или блокировка расширением. Нажмите «Повторить».'
      : 'Данные временно недоступны. Нажмите «Повторить» или обновите страницу.';
  }

  // Rolling number animation (best practice: numbers roll up).
  function countUp(node, target) {
    if (typeof target !== 'number' || !isFinite(target)) { node.textContent = fmt(target); return; }
    var start = performance.now();
    var dur = 700;
    function tick(now) {
      var p = Math.min(1, (now - start) / dur);
      var eased = 1 - Math.pow(1 - p, 3);
      node.textContent = fmt(Math.round(target * eased));
      if (p < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  }

  function deltaBadge(prev, curr) {
    var span = el('span', 'kpi-delta');
    if (!prev || !curr) { span.textContent = '—'; span.className = 'kpi-delta flat'; return span; }
    var diff = curr - prev;
    var pct = prev ? Math.round((diff / prev) * 100) : 0;
    if (diff > 0) { span.textContent = '▲ +' + pct + '%'; span.className = 'kpi-delta up'; }
    else if (diff < 0) { span.textContent = '▼ ' + pct + '%'; span.className = 'kpi-delta down'; }
    else { span.textContent = '= без изменений'; span.className = 'kpi-delta flat'; }
    return span;
  }

  // Least-squares slope over the14-day series → next-7-days forecast.
  function forecastNext7(days) {
    var pts = (days || []).map(function (d, i) { return [i, d.views]; })
      .filter(function (p) { return typeof p[1] === 'number'; });
    if (pts.length < 4) return null;
    var n = pts.length;
    var sx = 0, sy = 0, sxy = 0, sxx = 0;
    pts.forEach(function (p) { sx += p[0]; sy += p[1]; sxy += p[0] * p[1]; sxx += p[0] * p[0]; });
    var denom = n * sxx - sx * sx;
    if (!denom) return null;
    var slope = (n * sxy - sx * sy) / denom;
    var intercept = (sy - slope * sx) / n;
    var last = pts[n - 1][0];
    var perDay = Math.max(0, Math.round(intercept + slope * (last + 1)));
    var total7 = Math.max(0, Math.round(perDay * 7 + slope * 21)); // sum of next7 points
    var avg = Math.round(pts.reduce(function (s, p) { return s + p[1]; }, 0) / n);
    return { perDay: perDay, total7: total7, avg: avg, trend: slope };
  }

  // ---------------- KPI + deltas + forecast ----------------
  function renderViews(data) {
    var box = document.getElementById('dashViews');
    if (!box) return;
    box.textContent = '';

    var days = data.days || [];
    var byDay = {};
    days.forEach(function (d) { byDay[d.day] = d.views; });
    var todayStr = days.length ? days[days.length - 1].day : '';
    var yesterdayStr = days.length > 1 ? days[days.length - 2].day : '';
    var today = typeof data.today === 'number' ? data.today : (byDay[todayStr] || 0);
    var yesterday = byDay[yesterdayStr] || 0;
    var last7 = days.slice(-7).reduce(function (s, d) { return s + d.views; }, 0);
    var prev7 = days.slice(-14, -7).reduce(function (s, d) { return s + d.views; }, 0);

    var grid = el('div', 'kpi-grid');
    function kpi(value, label, deltaNode) {
      var k = el('div', 'kpi-card');
      var v = el('div', 'kpi-value', '0');
      countUp(v, value);
      k.appendChild(v);
      k.appendChild(el('div', 'kpi-label', label));
      if (deltaNode) k.appendChild(deltaNode);
      grid.appendChild(k);
      return k;
    }
    kpi(today, '👁 Сегодня (' + String(todayStr).slice(5) + ')', deltaBadge(yesterday, today));
    kpi(last7, '👁 За7 дней', deltaBadge(prev7, last7));
    kpi(data.total14, '👁 За14 дней');
    kpi(data.activeDays, '📅 Активных дней');
    box.appendChild(grid);

    var fc = forecastNext7(days);
    if (fc) {
      var f = el('div', 'kpi-forecast');
      f.textContent = '🔮 Прогноз на7 дней: ~' + fmt(fc.total7) + ' просмотров (~'
        + fmt(fc.perDay) + '/день, среднее ' + fmt(fc.avg) + '/день). Тренд: '
        + (fc.trend > 0.5 ? '▲ растёт' : fc.trend < -0.5 ? '▼ снижается' : '→ стабильно') + '.';
      box.appendChild(f);
    }

    // Mini bar chart of the last14 days
    var chart = el('div', 'kpi-bars');
    var max = Math.max.apply(null, days.map(function (d) { return d.views; }).concat([1]));
    days.forEach(function (d) {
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
  }

  // ---------------- Charts ----------------
  function destroyChart(key) {
    if (charts[key]) { try { charts[key].destroy(); } catch (_) {} charts[key] = null; }
  }

  function renderCharts(data) {
    if (typeof window.Chart !== 'function') return;
    var body = getComputedStyle(document.body);

    // Doughnut: traffic composition
    var catCanvas = document.getElementById('dashCatChart');
    if (catCanvas && data.byCategory && data.byCategory.length) {
      destroyChart('cat');
      charts.cat = new Chart(catCanvas.getContext('2d'), {
        type: 'doughnut',
        data: {
          labels: data.byCategory.map(function (c) { return c.cat; }),
          datasets: [{
            data: data.byCategory.map(function (c) { return c.views; }),
            backgroundColor: ['#4f8cff', '#9b6bff', '#16a34a', '#d97706', '#dc2626', '#06b6d4'],
            borderWidth: 0,
          }],
        },
        options: {
          responsive: true,
          plugins: { legend: { position: 'bottom', labels: { color: body.color, font: { size: 11 } } } },
          animation: { animateRotate: true, duration: 900 },
        },
      });
    }

    // Hourly pulse today
    var hourCanvas = document.getElementById('dashHourChart');
    if (hourCanvas) {
      destroyChart('hour');
      var hours = new Array(24).fill(0);
      (data.todayByHour || []).forEach(function (h) {
        if (h.hour >= 0 && h.hour < 24) hours[h.hour] = h.views;
      });
      charts.hour = new Chart(hourCanvas.getContext('2d'), {
        type: 'bar',
        data: {
          labels: hours.map(function (_, i) { return i + ':00'; }),
          datasets: [{
            label: 'Просмотры',
            data: hours,
            backgroundColor: hours.map(function (v) { return v > 0 ? 'rgba(79,140,255,.85)' : 'rgba(127,127,127,.15)'; }),
            borderRadius: 4,
          }],
        },
        options: {
          responsive: true,
          plugins: { legend: { display: false } },
          scales: {
            x: { ticks: { color: body.color, maxRotation: 0, autoSkip: true, maxTicksLimit: 12 }, grid: { display: false } },
            y: { beginAtZero: true, ticks: { color: body.color, precision: 0 }, grid: { color: 'rgba(127,127,127,.15)' } },
          },
          animation: { duration: 800 },
        },
      });
    }

    // Click-goal bars (divs, animated via CSS)
    var barsBox = document.getElementById('dashClickBars');
    if (barsBox) {
      barsBox.textContent = '';
      var clicks = (data.clicks || []).slice(0, 8);
      if (!clicks.length) {
        barsBox.appendChild(el('p', 'kpi-note', 'Цели ещё не накопились — клики появятся, когда посетители нажмут отслеживаемые кнопки.'));
      } else {
        var maxC = clicks[0].clicks || 1;
        clicks.forEach(function (c) {
          var row = el('div', 'click-bar-row');
          row.appendChild(el('span', 'click-bar-name', c.ev));
          var track = el('div', 'click-bar-track');
          var fill = el('div', 'click-bar-fill');
          fill.style.width = Math.max(6, Math.round((c.clicks / maxC) * 100)) + '%';
          track.appendChild(fill);
          row.appendChild(track);
          row.appendChild(el('span', 'click-bar-num', String(c.clicks)));
          barsBox.appendChild(row);
        });
      }
    }
  }

  // ---------------- Auto-insights ----------------
  function insight(title, text) {
    var box = document.getElementById('dashInsights');
    if (!box) return;
    var card = el('div', 'insight');
    card.appendChild(el('b', null, title));
    card.appendChild(document.createTextNode(text));
    box.appendChild(card);
  }

  function renderInsights(data, rssData) {
    var box = document.getElementById('dashInsights');
    if (!box) return;
    box.textContent = '';

    // Peak hour
    var hours = (data.todayByHour || []).slice().sort(function (a, b) { return b.views - a.views; });
    if (hours.length && hours[0].views > 0) {
      insight('🕐 Пиковый час', 'Сегодня самый активный час — ' + hours[0].hour + ':00 (' + fmt(hours[0].views) + ' просмотров).');
    }

    // Category leader
    var cats = data.byCategory || [];
    if (cats.length && data.total14) {
      var share = Math.round((cats[0].views / data.total14) * 100);
      insight('🍩 Лидер трафика', 'Категория «' + cats[0].cat + '» даёт ' + share + '% просмотров за14 дней (' + fmt(cats[0].views) + ').');
    }

    // Weekly dynamics
    var days = data.days || [];
    if (days.length >= 14) {
      var last7 = days.slice(-7).reduce(function (s, d) { return s + d.views; }, 0);
      var prev7 = days.slice(-14, -7).reduce(function (s, d) { return s + d.views; }, 0);
      if (prev7 > 0) {
        var pct = Math.round(((last7 - prev7) / prev7) * 100);
        insight('📊 Неделя к неделе', pct > 0
          ? 'Рост: +' + pct + '% к прошлой неделе (' + fmt(last7) + ' против ' + fmt(prev7) + '). Продолжайте в том же духе.'
          : pct < 0
            ? 'Спад: ' + pct + '% к прошлой неделе (' + fmt(last7) + ' против ' + fmt(prev7) + '). Посмотрите топ-страницы ниже.'
            : 'Неделя стабильна: ' + fmt(last7) + ' просмотров, как и неделю назад.');
      }
    }

    // Best click goal
    var clicks = data.clicks || [];
    if (clicks.length) {
      insight('🖱 Самая кликабельная цель', '«' + clicks[0].ev + '» — ' + fmt(clicks[0].clicks) + ' кликов за14 дней. Всего целей срабатывало: ' + clicks.length + '.');
    }

    // RSS freshness
    if (rssData && rssData.items && rssData.items.length) {
      // RSS dates are RFC 822 strings ("Sun, 27 Dec 2026 ...") or ISO: parse the whole value.
      var times = rssData.items.map(function (i) { return Date.parse(i.d || i.date || ''); })
        .filter(function (t) { return !isNaN(t); });
      if (times.length) {
        var newestMs = Math.max.apply(null, times);
        var newest = new Date(newestMs).toISOString().slice(0, 10);
        var ageDays = Math.max(0, Math.floor((Date.now() - newestMs) / 86400000));
        insight('📰 Свежесть ленты', 'Новейшая публикация: ' + newest + (ageDays <= 1 ? ' — лента свежая ✅' : ' — ' + ageDays + ' дн. назад.'));
      }
    }

    // SEO heuristics over saved pages (local, honest heuristics)
    try {
      var pages = JSON.parse(localStorage.getItem('promo_seoPages') || '[]');
      if (Array.isArray(pages) && pages.length) {
        var bad = pages.filter(function (p) {
          var t = (p.title || '').length, d = (p.description || '').length;
          return t < 20 || t > 70 || d < 50 || d > 170;
        });
        insight('🔍 Быстрый SEO-аудит', bad.length
          ? 'У ' + bad.length + ' из ' + pages.length + ' сохранённых страниц title/description вне рекомендуемых длин (title20–70, description50–170). Вкладка «SEO-аудит» покажет детали.'
          : 'Все ' + pages.length + ' сохранённых страниц имеют title/description в рекомендуемых границах ✅');
      }
    } catch (_) {}
  }

  // ---------------- Clickability (details) ----------------
  function renderClicks(data) {
    var box = document.getElementById('dashClicks');
    if (!box) return;
    box.textContent = '';
    var clicks = data.clicks || [];
    if (!clicks.length) {
      box.appendChild(el('p', 'kpi-note', 'Пока нет данных о кликах: цели копятся после деплоя воркера.'));
      return;
    }
    var total = clicks.reduce(function (s, c) { return s + c.clicks; }, 0);
    var grid = el('div', 'kpi-grid');
    [{ label: '🖱 Кликов за14 дней', value: fmt(total) },
     { label: '🎯 Целей срабатывало', value: String(clicks.length) }].forEach(function (c) {
      var k = el('div', 'kpi-card');
      var v = el('div', 'kpi-value', '0');
      countUp(v, typeof c.value === 'string' && /[\d\s]/.test(c.value) ? Number(c.value.replace(/\s/g, '')) || 0 : 0);
      if (c.label.indexOf('Целей') >= 0) v.textContent = c.value;
      k.appendChild(v);
      k.appendChild(el('div', 'kpi-label', c.label));
      grid.appendChild(k);
    });
    box.appendChild(grid);

    var list = el('div', 'kpi-top');
    list.appendChild(el('div', 'kpi-label', 'Топ целей (клики):'));
    var ol = el('ol', 'kpi-toplist');
    clicks.slice(0, 8).forEach(function (c) { ol.appendChild(el('li', null, c.ev + ' — ' + fmt(c.clicks))); });
    list.appendChild(ol);
    box.appendChild(list);

    var byPath = (data.clicksByPath || []).slice(0, 6);
    if (byPath.length) {
      var pl = el('div', 'kpi-top');
      pl.appendChild(el('div', 'kpi-label', 'Где кликали (страница → цель):'));
      var pol = el('ol', 'kpi-toplist');
      byPath.forEach(function (c) { pol.appendChild(el('li', null, c.path + ' → ' + c.ev + ' — ' + fmt(c.clicks))); });
      pl.appendChild(pol);
      box.appendChild(pl);
    }
  }

  // ---------------- RSS ----------------
  var lastRss = null;
  async function renderRss() {
    var box = document.getElementById('dashRss');
    if (!box) return;
    try {
      var data = await fetchJson('/api/rss');
      var items = (data.items || []).slice(0, 6);
      if (!items.length) throw new Error('empty');
      lastRss = data;
      box.textContent = '';
      var ul = el('ul', 'kpi-rss');
      items.forEach(function (it) {
        var li = el('li');
        var a = el('a', null, it.t || it.title || 'Без названия');
        a.href = safeHttpUrl(it.l || it.link) || '#';
        a.target = '_blank';
        a.rel = 'noopener';
        li.appendChild(a);
        var meta = [it.s || it.source, (it.d || it.date || '').toString().slice(0, 10)].filter(Boolean).join(' · ');
        if (meta) li.appendChild(el('span', 'kpi-rss-meta', ' — ' + meta));
        ul.appendChild(li);
      });
      box.appendChild(ul);
      var feeds = (data.feeds_ok || []).length;
      box.appendChild(el('p', 'kpi-note', 'Источников в порядке: ' + feeds
        + (data.feeds_bad && data.feeds_bad.length ? ', с ошибкой: ' + data.feeds_bad.length : '')));
      if (lastStats) renderInsights(lastStats, lastRss);
    } catch (e) {
      failBox('dashRss', netMessage(e), renderRss);
    }
  }

  // ---------------- Cloud counts ----------------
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
        set('dashAttention', el('span'));
        var att = document.getElementById('dashAttention');
        if (att) att.style.display = 'none';
        return;
      }
      var cards = await store.kanban.list();
      var pending = await store.moderation.list('pending');
      box.textContent = '';
      var grid = el('div', 'kpi-grid');
      var cols = { backlog: 0, doing: 0, done: 0 };
      cards.forEach(function (c) { if (cols[c.col] !== undefined) cols[c.col]++; });
      [{ label: '🗂 Бэклог', value: cols.backlog }, { label: '🔧 В работе', value: cols.doing },
       { label: '✅ Готово', value: cols.done }, { label: '💬 На модерации', value: pending.length }]
        .forEach(function (c) {
          var k = el('div', 'kpi-card');
          var v = el('div', 'kpi-value', '0');
          countUp(v, c.value);
          k.appendChild(v);
          k.appendChild(el('div', 'kpi-label', c.label));
          grid.appendChild(k);
        });
      box.appendChild(grid);
      var pct = cards.length ? Math.round((cols.done / cards.length) * 100) : 0;
      box.appendChild(el('p', 'kpi-note', 'Прогресс доски: ' + pct + '% (' + cols.done + ' из ' + cards.length + ')'));
      renderAttention(cards, pending);
    } catch (e) {
      set('dashCloud', el('p', 'kpi-note', 'Счётчики облака недоступны: ' + (e && e.message ? e.message : e)));
    }
  }

  // "Needs attention" strip: collapses to all-clear when nothing is pending.
  function renderAttention(cards, pending) {
    var att = document.getElementById('dashAttention');
    if (!att) return;
    var today = new Date().toISOString().slice(0, 10);
    var overdue = (cards || []).filter(function (c) { return c.due && String(c.due).slice(0, 10) < today; });
    var items = [];
    if (pending && pending.length) items.push('💬 ' + pending.length + ' комментари(ев) ждут модерации');
    if (overdue.length) items.push('⏰ ' + overdue.length + ' просроченных карточек канбана');
    att.textContent = '';
    if (items.length) {
      att.className = 'dash-attention';
      var b = el('b', null, '⚠ Требует внимания: ');
      att.appendChild(b);
      att.appendChild(document.createTextNode(items.join(' · ')));
      att.style.display = '';
    } else {
      att.className = 'dash-attention ok';
      att.textContent = '✅ Всё под контролем: модерация пуста, просрочек нет.';
      att.style.display = '';
    }
  }

  // ---------------- Status ----------------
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
      p.textContent = 'Supabase: настроен ✅ · Кабинет НЕОН · ' + new Date().toLocaleString('ru-RU');
    }
    set('dashStatus', p);
  }

  function markUpdated() {
    var node = document.getElementById('dashUpdated');
    if (node) node.textContent = 'Обновлено: ' + new Date().toLocaleTimeString('ru-RU');
  }

  // ---------------- CSV export ----------------
  function downloadStatsCsv(data) {
    var rows = [['day', 'views']];
    (data.days || []).forEach(function (d) { rows.push([d.day, d.views]); });
    rows.push([]);
    rows.push(['path', 'views14d']);
    (data.top || []).forEach(function (t) { rows.push([t.path, t.views]); });
    rows.push([]);
    rows.push(['goal', 'clicks14d']);
    (data.clicks || []).forEach(function (c) { rows.push([c.ev, c.clicks]); });
    var csv = rows.map(function (r) { return r.join(';'); }).join('\r\n');
    var a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8' }));
    a.download = 'cabinet_stats_' + Date.now() + '.csv';
    a.click();
    URL.revokeObjectURL(a.href);
    toast('Файл статистики сохранён', 'ok');
  }

  // ---------------- Load + LIVE pulse ----------------
  async function loadStats(isManual) {
    try {
      // Private: the Worker accepts only the owner's Supabase session token.
      var token = window.SCMStore && SCMStore.getAccessToken ? await SCMStore.getAccessToken() : null;
      if (!token) throw new Error('http_401');
      var data = await fetchJson('/api/pv/stats', 10000, { authorization: 'Bearer ' + token });
      if (!data.ok) throw new Error('stats');
      lastStats = data;
      renderViews(data);
      renderCharts(data);
      renderInsights(data, lastRss);
      markUpdated();
      if (isManual) toast('Статистика обновлена', 'ok');
    } catch (e) {
      if (lastStats) {
        // Keep last-good numbers, just tell the user (best practice).
        var node = document.getElementById('dashUpdated');
        if (node) node.textContent = 'Обновление не удалось — показаны прошлые данные';
        if (isManual) toast('Не удалось обновить: ' + netMessage(e), 'err');
      } else {
        failBox('dashViews', netMessage(e), function () { loadStats(true); });
      }
    }
  }

  function startLive() {
    if (liveTimer) clearInterval(liveTimer);
    liveTimer = setInterval(function () {
      if (document.visibilityState === 'visible') loadStats(false);
    }, 60000);
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible') loadStats(false);
    });
  }

  // ---------------- Content-factory ideas (loop П3) ----------------
  // Derives article ideas from the HH market series (data/hh_history.json):
  // direction + salary shift → ready-to-write topics. Pure client read of a
  // public JSON file, no personal data.
  async function renderIdeas() {
    var box = document.getElementById('dashIdeas');
    if (!box) return;
    box.textContent = '';
    function idea(title, text) {
      var card = el('div', 'insight');
      card.appendChild(el('b', null, title));
      card.appendChild(document.createTextNode(text));
      box.appendChild(card);
    }
    try {
      var res = await fetch('data/hh_history.json', { cache: 'no-store' });
      if (!res.ok) throw new Error('http_' + res.status);
      var data = await res.json();
      var names = { warehouse: 'складских', transport: 'транспортных' };
      var pages = { warehouse: 'Складская аналитика', transport: 'Транспортная аналитика' };
      Object.keys(names).forEach(function (key) {
        var s = (data.series || {})[key] || [];
        if (s.length < 2) return;
        var first = s[0], last = s[s.length - 1];
        var diff = last.total_vacancies - first.total_vacancies;
        var pct = first.total_vacancies ? Math.round((diff / first.total_vacancies) * 100) : 0;
        var salDiff = last.salary_avg - first.salary_avg;
        var salPct = first.salary_avg ? Math.round((salDiff / first.salary_avg) * 100) : 0;
        var dir = diff > 0 ? 'рост' : diff < 0 ? 'спад' : 'стабильность';
        idea('📰 Рынок труда: ' + dir,
          'Вакансий «' + (first.queries || [])[0] + '» ' + (diff >= 0 ? '+' : '') + diff
          + ' (' + (pct >= 0 ? '+' : '') + pct + '%) с ' + first.date_from + ' по ' + last.date_from
          + ', зарплата ' + (salPct >= 0 ? '+' : '') + salPct + '%. Идея: «Какой специалист нужен '
          + (key === 'warehouse' ? 'складу' : 'транспорту') + ' сейчас» — раздел «'
          + pages[key] + '».');
      });
      if (lastStats && lastStats.clicks && lastStats.clicks.length) {
        idea('🎯 Из данных посещений',
          'Самая кликабельная цель — «' + lastStats.clicks[0].ev + '» ('
          + fmt(lastStats.clicks[0].clicks) + ' кликов). Идея: разбор «что действительно просят посетители» в блог.');
      }
      if (!box.children.length) {
        box.appendChild(el('p', 'kpi-note', 'Идеи появятся, когда накопится статистика рынка труда.'));
      }
    } catch (e) {
      box.appendChild(el('p', 'kpi-note', 'Идеи временно недоступны: не удалось прочитать data/hh_history.json.'));
    }
  }

  // ---------------- Executive vitrine (loop П4) ----------------
  // Weekly GA4 aggregate snapshot (data/executive_snapshot.json) shown next
  // to the first-party numbers. Aggregates only; degrades to a friendly note.
  async function renderVitrine() {
    var box = document.getElementById('dashVitrine');
    if (!box) return;
    box.textContent = '';
    function note(text) { box.appendChild(el('p', 'kpi-note', text)); }
    try {
      var res = await fetch('data/executive_snapshot.json', { cache: 'no-store' });
      if (!res.ok) throw new Error('http_' + res.status);
      var snap = await res.json();
      var ga4 = snap.ga4 || {};
      var cur = ga4.current || {};
      var prev = ga4.previous || {};
      var grid = el('div', 'kpi-grid');
      [{ label: '👥 Активные пользователи', v: cur.active_users, p: prev.active_users },
       { label: ' Sessions (сессии)', v: cur.sessions, p: prev.sessions },
       { label: '👁 Просмотры (GA4)', v: cur.page_views, p: prev.page_views }]
        .forEach(function (c) {
          var k = el('div', 'kpi-card');
          var v = el('div', 'kpi-value', '0');
          countUp(v, typeof c.v === 'number' ? c.v : 0);
          k.appendChild(v);
          k.appendChild(el('div', 'kpi-label', c.label));
          if (typeof c.v === 'number' && typeof c.p === 'number' && c.p > 0) {
            k.appendChild(deltaBadge(c.p, c.v));
          }
          grid.appendChild(k);
        });
      box.appendChild(grid);

      var chans = ga4.channels || [];
      if (chans.length) {
        var maxC = chans[0].sessions || 1;
        box.appendChild(el('div', 'kpi-label', 'Каналы трафика (28 дней):'));
        chans.forEach(function (c) {
          var row = el('div', 'click-bar-row');
          row.appendChild(el('span', 'click-bar-name', c.channel));
          var track = el('div', 'click-bar-track');
          var fill = el('div', 'click-bar-fill');
          fill.style.width = Math.max(6, Math.round((c.sessions / maxC) * 100)) + '%';
          track.appendChild(fill);
          row.appendChild(track);
          row.appendChild(el('span', 'click-bar-num', String(c.sessions)));
          box.appendChild(row);
        });
      }

      var goalsMap = ga4.goals || {};
      var goalKeys = Object.keys(goalsMap);
      if (goalKeys.length) {
        var gl = el('div', 'kpi-top');
        gl.appendChild(el('div', 'kpi-label', 'Цели GA4 (28 дней):'));
        var ol = el('ol', 'kpi-toplist');
        goalKeys.slice(0, 6).forEach(function (g) {
          ol.appendChild(el('li', null, g + ' — ' + fmt(goalsMap[g])));
        });
        gl.appendChild(ol);
        box.appendChild(gl);
      }

      var gen = snap.generated ? String(snap.generated).slice(0, 16).replace('T', ' ') : '';
      box.appendChild(el('p', 'kpi-note', 'Снимок обновляется еженедельно (среда)'
        + (gen ? ' · последний: ' + gen + ' UTC' : '')
        + '. Рядом — ваши first-party данные за14 дней сверху.'));
    } catch (e) {
      note('Снапшот GA4 пока не собран — он появится после еженедельного сбора (среда). First-party статистика выше работает всегда.');
    }
  }

  function init() {
    renderStatus();
    loadStats(false);
    renderRss();
    renderCloud();
    renderIdeas();
    renderVitrine();
    startLive();
    var refresh = document.getElementById('dashRefresh');
    if (refresh) refresh.addEventListener('click', function () {
      loadStats(true);
      renderRss();
      renderCloud();
      if (window.CAB && window.CAB.reloadGuardian) window.CAB.reloadGuardian();
      toast('Дашборд обновлён', 'ok');
    });
    // Quick actions from links (data-palette)
    document.querySelectorAll('[data-palette]').forEach(function (a) {
      a.addEventListener('click', function (ev) {
        ev.preventDefault();
        var act = a.getAttribute('data-palette');
        if (act === 'stats' && lastStats) downloadStatsCsv(lastStats);
        else if (act === 'backup') {
          var btn = document.getElementById('exportCloudBtn');
          if (btn) { document.querySelector('.tab-btn[data-tab="import"]').click(); btn.click(); }
        } else if (act === 'kanban') {
          document.querySelector('.tab-btn[data-tab="kanban"]').click();
        }
      });
    });
  }

  // Shared helpers for other cabinet modules.
  window.CAB = window.CAB || {};
  window.CAB.toast = window.CAB.toast || function (msg, kind) {
    var box = document.getElementById('toastBox');
    if (!box) return;
    var t = el('div', 'toast ' + (kind || ''), msg);
    box.appendChild(t);
    setTimeout(function () { t.remove(); }, 4200);
  };
  window.CAB.downloadStatsCsv = function () { if (lastStats) downloadStatsCsv(lastStats); };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
