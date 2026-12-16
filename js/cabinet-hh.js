/* Cabinet HH dashboard: industry comparison (warehouse vs transport),
   history trend (hh_history.json) and key skills from the vacancy-card
   snapshot (research/hh_skills_snapshot.json). Every fetch is optional:
   a missing file renders a friendly note, never a blank box. */
(function () {
  'use strict';

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function set(id, node) {
    var box = document.getElementById(id);
    if (!box) return;
    box.textContent = '';
    if (node) box.appendChild(node);
  }

  function fmtSalary(v) {
    return typeof v === 'number' && v > 0 ? Math.round(v / 1000) + ' тыс. ₽' : '—';
  }

  // Timeout is mandatory: a stalled VPN request must not leave an eternal
  // «Загрузка…» — the owner sees an honest error with a retry button.
  async function getJson(url) {
    var ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    var timer = ctrl ? setTimeout(function () { ctrl.abort(); }, 10000) : null;
    try {
      var res = await fetch(url, { headers: { accept: 'application/json' }, signal: ctrl ? ctrl.signal : undefined });
      if (!res.ok) throw new Error(String(res.status));
      return await res.json();
    } finally {
      if (timer) clearTimeout(timer);
    }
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

  // ---- Industry comparison (warehouse vs transport) ---------------------
  async function renderIndustries() {
    var box = document.getElementById('dashHhIndustries');
    if (!box) return;
    try {
      var wh = await getJson('data/hh_warehouse.json?_=' + Date.now());
      var tr = await getJson('data/hh_transport.json?_=' + Date.now());
      if (wh.source !== 'hh.ru API' || tr.source !== 'hh.ru API') throw new Error('source');
      box.textContent = '';
      var table = el('table', 'cloud-table');
      var thead = el('thead');
      var hr = el('tr');
      ['Показатель', '📦 Складская', '🚛 Транспортная'].forEach(function (h) { hr.appendChild(el('th', null, h)); });
      thead.appendChild(hr); table.appendChild(thead);
      var tbody = el('tbody');
      function row(label, a, b) {
        var tr2 = el('tr');
        tr2.appendChild(el('td', { 'data-label': 'Показатель' }, label));
        tr2.appendChild(el('td', { 'data-label': 'Складская' }, a));
        tr2.appendChild(el('td', { 'data-label': 'Транспортная' }, b));
        tbody.appendChild(tr2);
      }
      row('Вакансий в выборке', String(wh.total_vacancies ?? '—'), String(tr.total_vacancies ?? '—'));
      row('Средняя нижняя зарплата', fmtSalary(wh.salary_stats && wh.salary_stats.avg), fmtSalary(tr.salary_stats && tr.salary_stats.avg));
      row('Диапазон зарплат (min–max)',
        fmtSalary(wh.salary_stats && wh.salary_stats.min) + ' – ' + fmtSalary(wh.salary_stats && wh.salary_stats.max),
        fmtSalary(tr.salary_stats && tr.salary_stats.min) + ' – ' + fmtSalary(tr.salary_stats && tr.salary_stats.max));
      row('Регионов в разбивке', String(Object.keys(wh.avg_salary_by_region || {}).length), String(Object.keys(tr.avg_salary_by_region || {}).length));
      table.appendChild(tbody);
      box.appendChild(table);
      var upd = [wh.updated_at, tr.updated_at].filter(Boolean).sort().pop();
      if (upd) {
        box.appendChild(el('p', 'kpi-note', 'Обновлено: ' + new Date(upd).toLocaleString('ru-RU')
          + ' · выборка HH, не весь рынок.'));
      }
    } catch (e) {
      failBox('dashHhIndustries', netMessage(e), renderIndustries);
    }
  }

  // ---- History trend: total vacancies over time per industry ------------
  async function renderHistory() {
    var box = document.getElementById('dashHhHistory');
    if (!box) return;
    try {
      var hist = await getJson('data/hh_history.json?_=' + Date.now());
      var series = hist.series || {};
      var wh = Array.isArray(series.warehouse) ? series.warehouse : [];
      var tr = Array.isArray(series.transport) ? series.transport : [];
      if (!wh.length && !tr.length) throw new Error('empty');
      box.textContent = '';
      if (typeof window.Chart !== 'function') {
        box.appendChild(el('p', 'kpi-note', 'График динамики недоступен (chart.js не загрузился).'));
        return;
      }
      var dates = [];
      wh.concat(tr).forEach(function (p) {
        var d = p.date_from || (p.updated_at || '').slice(0, 10);
        if (d && dates.indexOf(d) < 0) dates.push(d);
      });
      dates.sort();
      function pick(rows) {
        var byDate = {};
        rows.forEach(function (p) {
          var d = p.date_from || (p.updated_at || '').slice(0, 10);
          byDate[d] = p.total_vacancies;
        });
        return dates.map(function (d) { return byDate[d] != null ? byDate[d] : null; });
      }
      var canvas = el('canvas');
      canvas.setAttribute('aria-label', 'Динамика вакансий по отраслям');
      box.appendChild(canvas);
      new Chart(canvas.getContext('2d'), {
        type: 'line',
        data: {
          labels: dates.map(function (d) { return d.slice(5); }),
          datasets: [
            { label: '📦 Склад', data: pick(wh), borderColor: '#d97706', backgroundColor: 'rgba(217,119,6,.15)', tension: .3, spanGaps: true },
            { label: '🚛 Транспорт', data: pick(tr), borderColor: '#2563eb', backgroundColor: 'rgba(37,99,235,.15)', tension: .3, spanGaps: true },
          ],
        },
        options: {
          responsive: true,
          plugins: { legend: { labels: { color: getComputedStyle(document.body).color } } },
          scales: {
            x: { ticks: { color: getComputedStyle(document.body).color, maxRotation: 45 } },
            y: { beginAtZero: true, ticks: { color: getComputedStyle(document.body).color } },
          },
        },
      });
    } catch (e) {
      failBox('dashHhHistory', netMessage(e), renderHistory);
    }
  }

  // ---- Key skills from vacancy cards (the real key_skills source) -------
  async function renderSkills() {
    var box = document.getElementById('dashHhSkills');
    if (!box) return;
    try {
      // data/ is served by Pages (research/ is not deployed) — the
      // hh-skills-snapshot workflow refreshes both copies.
      var snap = await getJson('data/hh_skills_snapshot.json?_=' + Date.now());
      var groups = snap.groups || {};
      var merged = {};
      Object.keys(groups).forEach(function (g) {
        (groups[g].top_key_skills || []).forEach(function (pair) {
          var skill = Array.isArray(pair) ? pair[0] : pair.skill;
          var count = Array.isArray(pair) ? pair[1] : pair.count;
          merged[skill] = (merged[skill] || 0) + (Number(count) || 0);
        });
      });
      var top = Object.keys(merged).map(function (k) { return { skill: k, count: merged[k] }; })
        .sort(function (a, b) { return b.count - a.count; }).slice(0, 12);
      box.textContent = '';
      var cards = el('div', 'kpi-grid');
      [
        { label: '🗂 Вакансий-карточек', value: fmt(snap.eligible_found) },
        { label: '🎯 Регионов', value: String((snap.regions || []).length) },
        { label: '🧩 Навыков в топе', value: String(top.length) },
      ].forEach(function (c) {
        var k = el('div', 'kpi-card');
        k.appendChild(el('div', 'kpi-value', c.value));
        k.appendChild(el('div', 'kpi-label', c.label));
        cards.appendChild(k);
      });
      box.appendChild(cards);

      if (top.length) {
        var max = top[0].count || 1;
        var list = el('div', 'kpi-top');
        list.appendChild(el('div', 'kpi-label', 'Топ ключевых навыков (упоминаний в карточках за30 дней):'));
        top.forEach(function (s) {
          var row = el('div', 'skill-row');
          row.appendChild(el('span', 'skill-name', s.skill));
          var barWrap = el('div', 'skill-bar');
          var bar = el('div', 'skill-bar-fill');
          bar.style.width = Math.max(6, Math.round((s.count / max) * 100)) + '%';
          barWrap.appendChild(bar);
          row.appendChild(barWrap);
          row.appendChild(el('span', 'skill-count', String(s.count)));
          list.appendChild(row);
        });
        box.appendChild(list);
      }
      var upd = snap.generated_at ? new Date(snap.generated_at).toLocaleString('ru-RU') : '';
      box.appendChild(el('p', 'kpi-note', 'Источник: карточки вакансий HH (не поисковая выдача)'
        + (upd ? ' · снапшот ' + upd : '') + '.'));
    } catch (e) {
      failBox('dashHhSkills', netMessage(e), renderSkills);
    }
  }

  function fmt(n) {
    return typeof n === 'number' ? n.toLocaleString('ru-RU') : '—';
  }

  function init() {
    renderIndustries();
    renderHistory();
    renderSkills();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
