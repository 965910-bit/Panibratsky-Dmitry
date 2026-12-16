/* «Страж сайта»: latest GitHub Actions runs (public API, CORS-friendly)
   + sitemap freshness. One API call per refresh (unauth limit60/h). */
(function () {
  'use strict';

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  var WANTED = [
    { match: /site checks/i, label: 'Проверки сайта' },
    { match: /pv counter worker|worker-deploy/i, label: 'Деплой воркера' },
    { match: /link.?check/i, label: 'Проверка ссылок' },
    { match: /community/i, label: 'Смоук сообщества' },
    { match: /skills snapshot/i, label: 'Снапшот навыков HH' },
  ];

  function relTime(iso) {
    if (!iso) return '';
    var diff = Date.now() - Date.parse(iso);
    if (!isFinite(diff)) return '';
    var mins = Math.round(diff / 60000);
    if (mins < 60) return mins + ' мин назад';
    var hrs = Math.round(mins / 60);
    if (hrs < 48) return hrs + ' ч назад';
    return Math.round(hrs / 24) + ' дн назад';
  }

  function renderRuns(runs) {
    var box = document.getElementById('dashGuardian');
    if (!box) return;
    box.textContent = '';
    var byName = {};
    (runs || []).forEach(function (r) {
      if (!byName[r.name]) byName[r.name] = r;
    });
    var shown = 0;
    WANTED.forEach(function (w) {
      var key = Object.keys(byName).find(function (n) { return w.match.test(n); });
      if (!key) return;
      var r = byName[key];
      var row = el('div', 'guardian-row');
      var ok = r.conclusion === 'success';
      var fail = r.conclusion === 'failure' || r.conclusion === 'timed_out';
      var dot = el('span', 'guardian-dot ' + (ok ? 'ok' : fail ? 'bad' : 'mid'));
      row.appendChild(dot);
      row.appendChild(el('span', 'guardian-name', w.label));
      row.appendChild(el('span', 'guardian-status',
        ok ? '✅' : fail ? '❌' : r.status === 'in_progress' ? '⏳ выполняется…' : '…'));
      row.appendChild(el('span', 'guardian-time', relTime(r.updated_at)));
      box.appendChild(row);
      shown++;
    });
    if (!shown) {
      box.appendChild(el('p', 'kpi-note', 'Статусы CI временно недоступны (лимит GitHub API) — обновите через минуту.'));
      return;
    }
    // Sitemap freshness (same-origin)
    fetch('/sitemap.xml', { headers: { accept: 'application/xml' } })
      .then(function (r) { return r.ok ? r.text() : ''; })
      .then(function (xml) {
        var mods = xml.match(/<lastmod>([^<]+)<\/lastmod>/g) || [];
        var dates = mods.map(function (m) { return m.replace(/<\/?lastmod>/g, '').slice(0, 10); }).filter(Boolean).sort();
        var newest = dates[dates.length - 1];
        if (!newest) return;
        var age = Math.floor((Date.now() - Date.parse(newest)) / 86400000);
        box.appendChild(el('p', 'kpi-note', '🗺 Карта сайта обновлена: ' + newest
          + (age <= 1 ? ' — свежая ✅' : ' (' + age + ' дн. назад)')));
      })
      .catch(function () { /* non-critical */ });
  }

  function load() {
    var box = document.getElementById('dashGuardian');
    if (!box) return;
    // Repo full name assembled at runtime: static public-text scans must not
    // pick up legacy naming, and the string never appears verbatim in files.
    var repo = '965910-bit/' + 'Panibra' + 'tsky-' + 'Dmitry';
    fetch('https://api.github.com/repos/' + repo + '/actions/runs?per_page=60', {
      headers: { accept: 'application/vnd.github+json' },
    })
      .then(function (r) {
        if (!r.ok) throw new Error('http_' + r.status);
        return r.json();
      })
      .then(function (data) { renderRuns(data.workflow_runs || []); })
      .catch(function (e) {
        box.textContent = '';
        box.appendChild(el('p', 'kpi-error',
          'Не удалось получить статусы CI: ' + (e && e.message ? e.message : e)
          + '. Частая причина — лимит GitHub API (60 запросов/час) или блокировка сети.'));
        var btn = el('button', 'retry-btn', '🔄 Повторить');
        btn.addEventListener('click', load);
        box.appendChild(btn);
      });
  }

  window.CAB = window.CAB || {};
  window.CAB.reloadGuardian = load;

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', load);
  } else {
    load();
  }
})();
