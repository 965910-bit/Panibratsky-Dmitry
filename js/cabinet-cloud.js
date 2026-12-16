/* Cabinet MAX: cloud subscribers & leads (Supabase with localStorage
   fallback) + full cloud backup export. Wired into the existing panes via
   dedicated "cloud" sections — the legacy local lists keep working. */
(function () {
  'use strict';

  // Accepts a class string or an attrs object (both styles are used here).
  function el(tag, attrs, text) {
    var node = document.createElement(tag);
    if (typeof attrs === 'string') node.className = attrs;
    else if (attrs) Object.keys(attrs).forEach(function (k) { node.setAttribute(k, attrs[k]); });
    if (text != null) node.textContent = text;
    return node;
  }

  function set(id, node) {
    var box = document.getElementById(id);
    if (!box) return;
    box.textContent = '';
    if (node) box.appendChild(node);
  }

  function note(id, text, isErr) {
    set(id, el('p', isErr ? 'cloud-error' : 'cloud-note', text));
  }

  var store = window.SCMStore;
  if (!store) {
    note('subsCloudStatus', 'Компоненты кабинета не загрузились — обновите страницу (Ctrl+F5).', true);
    return;
  }

  function download(filename, content, type) {
    var a = document.createElement('a');
    var blob = new Blob([content], { type: type || 'application/json' });
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  function csvCell(v) {
    return '"' + String(v == null ? '' : v).replace(/"/g, '""') + '"';
  }

  // ---------------- subscribers (cloud) ----------------
  var subsQuery = '';

  function renderSubsCloud(rows) {
    var box = document.getElementById('subsCloudList');
    if (!box) return;
    box.textContent = '';
    var found = rows.filter(function (r) {
      return !subsQuery || String(r.email || '').toLowerCase().indexOf(subsQuery.toLowerCase()) >= 0;
    });
    var stat = document.getElementById('subsCloudStats');
    if (stat) stat.textContent = 'В облаке: ' + rows.length + (subsQuery ? ' · найдено: ' + found.length : '');
    if (!found.length) {
      box.appendChild(el('p', 'cloud-note', rows.length ? 'Ничего не найдено.' : 'Пока никого — добавьте email выше.'));
      return;
    }
    var table = el('table', 'cloud-table');
    var thead = el('thead');
    var trh = el('tr');
    ['Email', 'Источник', 'Добавлен', ''].forEach(function (h) { trh.appendChild(el('th', null, h)); });
    thead.appendChild(trh); table.appendChild(thead);
    var tbody = el('tbody');
    found.forEach(function (r) {
      var tr = el('tr');
      tr.appendChild(el('td', { 'data-label': 'Email' }, r.email || ''));
      tr.appendChild(el('td', { 'data-label': 'Источник' }, r.source || ''));
      tr.appendChild(el('td', { 'data-label': 'Добавлен' }, String(r.created_at || '').slice(0, 10)));
      var td = el('td', { 'data-label': 'Действие' });
      var del = el('button', { type: 'button', class: 'danger small' }, '🗑');
      del.addEventListener('click', function () {
        del.disabled = true;
        store.subscribers.remove(r.id).then(refreshSubsCloud).catch(function () {
          note('subsCloudStatus', 'Не удалось удалить.', true);
        });
      });
      td.appendChild(del);
      tr.appendChild(td);
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    box.appendChild(table);
  }

  function refreshSubsCloud() {
    if (!store.configured) { note('subsCloudStatus', 'Supabase не настроен.', true); return; }
    store.subscribers.list().then(renderSubsCloud).catch(function (e) {
      note('subsCloudStatus', String(e.message || e).indexOf('auth') >= 0
        ? 'Войдите на вкладке «🗂 Канбан» — облако доступно владельцу.' : 'Список недоступен.', true);
    });
  }

  function wireSubsCloud() {
    var add = document.getElementById('subsCloudAdd');
    if (add) add.addEventListener('click', function () {
      var input = document.getElementById('subsCloudEmail');
      var email = input ? input.value.trim() : '';
      if (!email) { note('subsCloudStatus', 'Введите email.', true); return; }
      add.disabled = true;
      store.subscribers.add(email, 'cabinet').then(function (res) {
        if (input) input.value = '';
        note('subsCloudStatus', res && res.duplicate ? 'Такой email уже есть.' : 'Подписчик добавлен ✅');
        return refreshSubsCloud();
      }).catch(function (e) {
        note('subsCloudStatus', String(e.message || e) === 'store_bad_email'
          ? 'Проверьте формат email.' : 'Не удалось добавить (возможно, войдите в кабинет).', true);
      }).then(function () { add.disabled = false; });
    });
    var search = document.getElementById('subsCloudSearch');
    if (search) search.addEventListener('input', function (e) {
      subsQuery = e.target.value.trim();
      refreshSubsCloud();
    });
    var exp = document.getElementById('subsCloudExport');
    if (exp) exp.addEventListener('click', function () {
      store.subscribers.list().then(function (rows) {
        var csv = 'email;source;created_at\r\n' + rows.map(function (r) {
          return [r.email, r.source, r.created_at].map(csvCell).join(';');
        }).join('\r\n');
        download('subscribers_' + Date.now() + '.csv', csv, 'text/csv');
      }).catch(function () { note('subsCloudStatus', 'Не удалось выгрузить.', true); });
    });
    var ref = document.getElementById('subsCloudRefresh');
    if (ref) ref.addEventListener('click', refreshSubsCloud);
    refreshSubsCloud();
  }

  // ---------------- leads (cloud pipeline) ----------------
  var LEAD_STATUS = { new: '🆕 Новая', in_progress: '⚙ В работе', done: '✅ Закрыта' };

  function renderLeadsCloud(rows) {
    var box = document.getElementById('leadsCloudList');
    if (!box) return;
    box.textContent = '';
    var stat = document.getElementById('leadsCloudStats');
    if (stat) {
      var counts = { new: 0, in_progress: 0, done: 0 };
      rows.forEach(function (r) { if (counts[r.status] !== undefined) counts[r.status]++; });
      stat.textContent = 'Заявок: ' + rows.length + ' · новых: ' + counts.new + ' · в работе: ' + counts.in_progress + ' · закрыто: ' + counts.done;
    }
    if (!rows.length) {
      box.appendChild(el('p', 'cloud-note', 'Заявок пока нет — добавьте первую выше.'));
      return;
    }
    rows.forEach(function (r) {
      var card = el('div', 'lead-card status-' + (r.status || 'new'));
      var head = el('div', 'lead-head');
      head.appendChild(el('strong', null, r.name || ''));
      head.appendChild(el('span', 'lead-kind', r.kind || 'general'));
      head.appendChild(el('time', null, String(r.created_at || '').slice(0, 16).replace('T', ' ')));
      card.appendChild(head);
      if (r.contact) card.appendChild(el('p', null, '📞 ' + r.contact));
      if (r.note) card.appendChild(el('p', null, r.note));
      var bar = el('div', 'lead-actions');
      var sel = el('select', { 'aria-label': 'Статус заявки' });
      Object.keys(LEAD_STATUS).forEach(function (s) {
        var o = el('option', { value: s }, LEAD_STATUS[s]);
        if ((r.status || 'new') === s) o.selected = true;
        sel.appendChild(o);
      });
      sel.addEventListener('change', function () {
        sel.disabled = true;
        store.leads.setStatus(r.id, sel.value).then(refreshLeadsCloud).catch(function () {
          sel.disabled = false;
          note('leadsCloudStatus', 'Не удалось сменить статус.', true);
        });
      });
      bar.appendChild(sel);
      var del = el('button', { type: 'button', class: 'danger small' }, '🗑');
      del.addEventListener('click', function () {
        del.disabled = true;
        store.leads.remove(r.id).then(refreshLeadsCloud).catch(function () {
          note('leadsCloudStatus', 'Не удалось удалить.', true);
        });
      });
      bar.appendChild(del);
      card.appendChild(bar);
      box.appendChild(card);
    });
  }

  function refreshLeadsCloud() {
    if (!store.configured) { note('leadsCloudStatus', 'Supabase не настроен.', true); return; }
    store.leads.list().then(renderLeadsCloud).catch(function (e) {
      note('leadsCloudStatus', String(e.message || e).indexOf('auth') >= 0
        ? 'Войдите на вкладке «🗂 Канбан» — облако доступно владельцу.' : 'Список недоступен.', true);
    });
  }

  function wireLeadsCloud() {
    var add = document.getElementById('leadsCloudAdd');
    if (add) add.addEventListener('click', function () {
      var g = function (id) { return (document.getElementById(id) || {}).value || ''; };
      var fields = {
        name: g('leadsCloudName').trim(),
        contact: g('leadsCloudContact').trim(),
        kind: g('leadsCloudKind') || 'general',
        note: g('leadsCloudNote').trim(),
      };
      if (!fields.name) { note('leadsCloudStatus', 'Введите имя заявки.', true); return; }
      add.disabled = true;
      store.leads.add(fields).then(function () {
        ['leadsCloudName', 'leadsCloudContact', 'leadsCloudNote'].forEach(function (id) {
          var n = document.getElementById(id); if (n) n.value = '';
        });
        note('leadsCloudStatus', 'Заявка добавлена ✅');
        return refreshLeadsCloud();
      }).catch(function (e) {
        note('leadsCloudStatus', String(e.message || e) === 'store_bad_name'
          ? 'Укажите имя.' : 'Не удалось добавить (возможно, войдите в кабинет).', true);
      }).then(function () { add.disabled = false; });
    });
    var ref = document.getElementById('leadsCloudRefresh');
    if (ref) ref.addEventListener('click', refreshLeadsCloud);
    refreshLeadsCloud();
  }

  // ---------------- full cloud backup ----------------
  function wireBackup() {
    var exp = document.getElementById('exportCloudBtn');
    if (!exp) return;
    exp.addEventListener('click', function () {
      if (!store.configured) { note('backupStatus', 'Supabase не настроен.', true); return; }
      exp.disabled = true;
      note('backupStatus', 'Собираем облако…');
      store.ensureAuth().then(function (ok) {
        if (!ok) throw new Error('auth');
        return Promise.all([
          store.kanban.list().catch(function () { return []; }),
          store.moderation.list('pending').catch(function () { return []; }),
          store.moderation.list('published').catch(function () { return []; }),
          store.moderation.list('rejected').catch(function () { return []; }),
          store.subscribers.list().catch(function () { return []; }),
          store.leads.list().catch(function () { return []; }),
        ]);
      }).then(function (parts) {
        var dump = {
          generated: new Date().toISOString(),
          kind: 'scm-cabinet-cloud-backup',
          kanban: parts[0],
          comments: { pending: parts[1], published: parts[2], rejected: parts[3] },
          subscribers: parts[4],
          leads: parts[5],
        };
        download('cabinet_cloud_' + Date.now() + '.json', JSON.stringify(dump, null, 2));
        note('backupStatus', 'Облачный бэкап скачан: канбан ' + parts[0].length
          + ', комментарии ' + (parts[1].length + parts[2].length + parts[3].length)
          + ', подписчики ' + parts[4].length + ', заявки ' + parts[5].length + '.');
      }).catch(function () {
        note('backupStatus', 'Не удалось собрать бэкап — войдите в кабинет (вкладка «🗂 Канбан»).', true);
      }).then(function () { exp.disabled = false; });
    });
  }

  function init() {
    wireSubsCloud();
    wireLeadsCloud();
    wireBackup();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
