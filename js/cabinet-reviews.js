/* Cabinet: reviews (/reviews.html) moderation.
   Full cycle for the owner: filter by queue, search, edit text / rating /
   position / company, reply, publish, hide, return to moderation, delete.
   Data: SCMStore.reviews (Supabase comments rows with page = /reviews.html).
   Access is enforced by Supabase Auth + RLS; this file only renders. */
(function () {
  'use strict';

  var STATUS_LABEL = { pending: 'На модерации', published: 'Опубликован', rejected: 'Скрыт' };
  var state = { queue: 'pending', items: [], query: '' };

  function $(id) { return document.getElementById(id); }
  function setStatus(msg, isErr) {
    var n = $('revStatus');
    if (!n) return;
    n.textContent = msg || '';
    n.style.color = isErr ? '#dc2626' : '';
  }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function stars(n) {
    var v = Math.max(0, Math.min(5, Number(n) || 0));
    return '★'.repeat(v) + '☆'.repeat(5 - v);
  }
  function fmtDate(iso) {
    var d = new Date(iso);
    return isNaN(d) ? '' : d.toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' });
  }
  function errText(e) {
    var m = String(e && e.message || '');
    if (m === 'store_auth_required') return 'Войдите в кабинет, чтобы работать с отзывами.';
    if (m === 'store_not_configured') return 'Хранилище не подключено.';
    if (/review_/.test(m) || /check|constraint/i.test(m)) return 'Проверьте поля: имя, текст от 20 символов, оценка 1–5.';
    if (m === 'store_http_400') return 'Сервер не принял правки. Проверьте должность (от 2 символов или пусто) и компанию (при показе она обязательна).';
    return 'Не удалось выполнить действие. Попробуйте ещё раз.';
  }

  function counters(all) {
    var by = { pending: 0, published: 0, rejected: 0 };
    all.forEach(function (r) { if (by[r.status] != null) by[r.status]++; });
    var q = document.querySelectorAll('.rev-queue');
    q.forEach(function (b) {
      var key = b.getAttribute('data-rq');
      var label = { pending: 'Ожидают', published: 'Опубликованы', rejected: 'Скрыты', all: 'Все' }[key];
      var count = key === 'all' ? all.length : by[key];
      b.textContent = label + ' · ' + count;
    });
    var rated = all.filter(function (r) { return r.status === 'published' && r.rating; });
    var avg = rated.length ? (rated.reduce(function (s, r) { return s + Number(r.rating); }, 0) / rated.length).toFixed(1) : '—';
    var sum = $('revSummary');
    if (sum) sum.textContent = 'Опубликовано: ' + by.published + ' · средняя оценка: ' + avg + ' из 5 · на модерации: ' + by.pending;
    var tab = document.querySelector('.tab-btn[data-tab="reviews"]');
    if (tab) tab.textContent = by.pending ? '⭐ Отзывы · ' + by.pending : '⭐ Отзывы';
  }

  function matches(r, q) {
    if (!q) return true;
    var hay = [r.author, r.position, r.company, r.body, r.reply].filter(Boolean).join(' ').toLowerCase();
    return hay.indexOf(q) >= 0;
  }

  function render() {
    var list = $('revList');
    if (!list) return;
    list.textContent = '';
    var q = state.query.trim().toLowerCase();
    var shown = state.items.filter(function (r) {
      return (state.queue === 'all' || r.status === state.queue) && matches(r, q);
    });
    if (!shown.length) {
      list.appendChild(el('p', 'cloud-note', 'Здесь пока пусто.'));
      return;
    }
    shown.forEach(function (r) { list.appendChild(card(r)); });
  }

  function field(labelText, node) {
    var wrap = el('label', 'rev-field');
    wrap.appendChild(el('span', null, labelText));
    wrap.appendChild(node);
    return wrap;
  }

  function card(r) {
    var box = el('div', 'moderation-item status-' + r.status);
    box.setAttribute('data-id', r.id);

    var head = el('div', 'moderation-head');
    var who = el('strong', null, r.author || 'Аноним');
    var meta = el('span', 'moderation-src', (STATUS_LABEL[r.status] || r.status) + ' · ' + fmtDate(r.created_at));
    head.append(who, meta);
    box.appendChild(head);

    var nameInput = el('input');
    nameInput.type = 'text';
    nameInput.value = r.author || '';
    nameInput.maxLength = 80;
    nameInput.setAttribute('aria-label', 'Имя автора');
    box.appendChild(field('Имя автора (как подписан отзыв)', nameInput));

    var body = el('textarea');
    body.value = r.body || '';
    body.rows = 5;
    body.setAttribute('aria-label', 'Текст отзыва');
    body.style.width = '100%';
    box.appendChild(field('Текст отзыва (80–2000 символов)', body));

    var rating = el('select');
    [5, 4, 3, 2, 1].forEach(function (n) {
      var o = el('option', null, n + ' из 5');
      o.value = String(n);
      if (Number(r.rating) === n) o.selected = true;
      rating.appendChild(o);
    });
    var position = el('input');
    position.type = 'text';
    position.value = r.position || '';
    position.maxLength = 120;
    var company = el('input');
    company.type = 'text';
    company.value = r.company || '';
    company.maxLength = 200;
    var showCompany = el('input');
    showCompany.type = 'checkbox';
    showCompany.checked = !!r.company_public;
    var companyLabel = el('label', 'rev-check');
    companyLabel.append(showCompany, document.createTextNode(' показывать компанию на сайте'));

    var row = el('div', 'rev-row');
    row.style.cssText = 'display:flex;gap:10px;flex-wrap:wrap;margin:8px 0;';
    row.append(field('Оценка', rating), field('Должность', position), field('Компания', company), companyLabel);
    box.appendChild(row);

    var reply = el('textarea');
    reply.value = r.reply || '';
    reply.rows = 3;
    reply.maxLength = 2000;
    reply.setAttribute('aria-label', 'Ответ владельца');
    reply.style.width = '100%';
    box.appendChild(field('Ответ владельца (необязательно, показывается под отзывом)', reply));

    var actions = el('div', 'moderation-actions');
    function btn(label, cls, handler) {
      var b = el('button', cls || null, label);
      b.type = 'button';
      b.addEventListener('click', function () { handler(b); });
      actions.appendChild(b);
    }

    function collect() {
      return {
        author: nameInput.value.trim(),
        body: body.value.trim(),
        rating: Number(rating.value),
        position: position.value.trim() || null,
        company: company.value.trim() || null,
        company_public: showCompany.checked,
        reply: reply.value.trim() || null,
      };
    }
    function validateFields(f) {
      if (!f.author || f.author.length > 80) return 'Укажите имя автора (до 80 символов).';
      if (f.body.length < 20 || f.body.length > 2000) return 'Текст отзыва: от 20 до 2000 символов.';
      if (f.position && (f.position.length < 2 || f.position.length > 120)) return 'Должность: от 2 до 120 символов или оставьте пустой.';
      if (!(f.rating >= 1 && f.rating <= 5)) return 'Оценка: от 1 до 5.';
      if (f.company_public && !f.company) return 'Чтобы показать компанию, укажите её название.';
      return '';
    }
    async function save(extra, okMsg, b) {
      var f = collect();
      var err = validateFields(f);
      if (err) { setStatus(err, true); return; }
      b.disabled = true;
      try {
        var patch = Object.assign(f, extra || {});
        await SCMStore.reviews.update(r.id, patch);
        Object.assign(r, patch);
        setStatus(okMsg, false);
        await reload(true);
      } catch (e) {
        setStatus(errText(e), true);
        b.disabled = false;
      }
    }

    if (r.status !== 'published') {
      btn('✅ Опубликовать с ответом', null, function (b) { save({ status: 'published' }, 'Отзыв опубликован.', b); });
    }
    if (r.status !== 'rejected') {
      btn('🚫 Скрыть', 'danger', function (b) { save({ status: 'rejected' }, 'Отзыв скрыт.', b); });
    }
    if (r.status !== 'pending') {
      btn('↩ На модерацию', 'secondary', function (b) { save({ status: 'pending' }, 'Отзыв возвращён на модерацию.', b); });
    }
    btn('💾 Сохранить правки', 'secondary', function (b) { save({}, 'Правки сохранены.', b); });
    btn('🗑 Удалить', 'danger', async function (b) {
      if (!window.confirm('Удалить отзыв от «' + (r.author || '') + '» навсегда?')) return;
      b.disabled = true;
      try {
        await SCMStore.reviews.remove(r.id);
        setStatus('Отзыв удалён.', false);
        await reload(true);
      } catch (e) {
        setStatus(errText(e), true);
        b.disabled = false;
      }
    });
    box.appendChild(actions);
    return box;
  }

  async function reload(silent) {
    if (!window.SCMStore || !SCMStore.configured) {
      setStatus('Хранилище не подключено.', true);
      return;
    }
    if (!silent) setStatus('Загружаю отзывы…', false);
    try {
      state.items = await SCMStore.reviews.list('all');
      counters(state.items);
      render();
      if (!silent) setStatus('', false);
    } catch (e) {
      setStatus(errText(e), true);
    }
  }

  async function addManual(publish) {
    var st = $('revNewStatus');
    function say(msg, bad) { if (st) { st.textContent = msg; st.style.color = bad ? '#dc2626' : ''; } }
    var v = function (id) { var n = $(id); return n ? (n.type === 'checkbox' ? n.checked : n.value.trim()) : ''; };
    var data = {
      author: v('revNewName'),
      position: v('revNewPosition'),
      company: v('revNewCompany'),
      companyPublic: v('revNewCompanyOpen'),
      rating: Number(v('revNewRating')),
      body: v('revNewBody'),
      publish: !!publish,
    };
    if (!data.author) { say('Укажите имя автора.', true); return; }
    if (data.body.length < 20) { say('Текст отзыва — от 20 символов.', true); return; }
    if (data.position && (data.position.length < 2)) { say('Должность — от 2 символов или оставьте пустой.', true); return; }
    if (data.companyPublic && !data.company) { say('Чтобы показать компанию, укажите её название.', true); return; }
    say('Сохраняю…', false);
    try {
      await SCMStore.reviews.create(data);
      ['revNewName', 'revNewPosition', 'revNewCompany', 'revNewBody'].forEach(function (id) { var n = $(id); if (n) n.value = ''; });
      $('revNewCompanyOpen').checked = false;
      say(publish ? 'Отзыв сохранён и опубликован.' : 'Отзыв сохранён на модерации.', false);
      await reload(true);
    } catch (e) {
      say(errText(e), true);
    }
  }

  function wire() {
    var saveNew = $('revNewSave'); if (saveNew) saveNew.addEventListener('click', function () { addManual(false); });
    var pubNew = $('revNewPublish'); if (pubNew) pubNew.addEventListener('click', function () { addManual(true); });
    document.querySelectorAll('.rev-queue').forEach(function (b) {
      b.addEventListener('click', function () {
        state.queue = b.getAttribute('data-rq');
        document.querySelectorAll('.rev-queue').forEach(function (x) { x.classList.toggle('active', x === b); });
        render();
      });
    });
    var search = $('revSearch');
    if (search) search.addEventListener('input', function () { state.query = search.value; render(); });
    var refresh = $('revRefresh');
    if (refresh) refresh.addEventListener('click', function () { reload(false); });
    var tab = document.querySelector('.tab-btn[data-tab="reviews"]');
    if (tab) tab.addEventListener('click', function () { reload(false); });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wire);
  else wire();

  window.CABREV = { reload: reload };
})();
