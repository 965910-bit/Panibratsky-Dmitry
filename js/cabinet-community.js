/* Cabinet MAX: personal kanban (DnD, priorities, due dates, filters) +
   comment moderation (queues, search, bulk) + tab badges.
   Uses window.SCMStore — Supabase when configured, localStorage otherwise.
   The cabinet login gate is UI-only; Supabase Auth protects the data. */
(function () {
  'use strict';

  function el(tag, attrs, text) {
    var node = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) { node.setAttribute(k, attrs[k]); });
    if (text != null) node.textContent = text;
    return node;
  }

  function setStatus(id, message) {
    var box = document.getElementById(id);
    if (box) box.textContent = message;
  }

  function boardBox() {
    return document.getElementById('kanbanBoard');
  }

  // The board must NEVER be silently empty: any load failure shows a
  // visible, actionable message instead of a blank box.
  function showBoardMessage(text, cls) {
    var board = boardBox();
    if (!board) return;
    board.textContent = '';
    board.appendChild(el('p', { class: cls || 'kanban-note' }, text));
  }

  var store = window.SCMStore;
  if (!store) {
    showBoardMessage('Компоненты кабинета не загрузились. Обновите страницу: Ctrl+F5 (или очистите кэш браузера).', 'kanban-error');
    return;
  }

  var COLS = [
    { id: 'backlog', title: 'Бэклог', color: '#d97706', tint: 'rgba(217,119,6,.12)' },
    { id: 'doing', title: 'В работе', color: '#2563eb', tint: 'rgba(37,99,235,.12)' },
    { id: 'done', title: 'Готово', color: '#16a34a', tint: 'rgba(22,163,74,.12)' },
  ];

  var PRI_LABELS = { high: '🔴 Высокий', medium: '🟡 Средний', low: '🟢 Низкий' };

  // Board state: filters + last loaded cards (for DnD reorder and badges).
  var boardFilter = { q: '', pri: 'all', overdue: false };
  var lastCards = [];

  // Instant placeholder so the owner sees SOMETHING before async work.
  var initial = boardBox();
  if (initial && !initial.children.length) {
    initial.appendChild(el('p', { class: 'kanban-note' }, 'Загрузка доски…'));
  }

  // ---------------- kanban: helpers ----------------
  function isOverdue(card) {
    if (!card.due) return false;
    var today = new Date().toISOString().slice(0, 10);
    return String(card.due).slice(0, 10) < today;
  }

  function cardVisible(card) {
    if (boardFilter.pri !== 'all' && (card.priority || 'medium') !== boardFilter.pri) return false;
    if (boardFilter.overdue && !isOverdue(card)) return false;
    if (boardFilter.q) {
      var hay = ((card.title || '') + ' ' + (card.note || '')).toLowerCase();
      if (hay.indexOf(boardFilter.q.toLowerCase()) < 0) return false;
    }
    return true;
  }

  function updateProgress(cards) {
    var bar = document.getElementById('kanbanProgress');
    if (!bar) return;
    var total = cards.length;
    var done = cards.filter(function (c) { return c.col === 'done'; }).length;
    var pct = total ? Math.round((done / total) * 100) : 0;
    bar.style.width = pct + '%';
    var label = document.getElementById('kanbanProgressLabel');
    if (label) label.textContent = done + '/' + total + ' готово · ' + pct + '%';
  }

  // Tab badges: 💬 Комментарии · N / 🗂 Канбан · N
  function setTabBadge(tab, n) {
    var btn = document.querySelector('.tab-btn[data-tab="' + tab + '"]');
    if (!btn) return;
    var base = btn.getAttribute('data-base-label') || btn.textContent.replace(/\s*·\s*\d+$/, '');
    btn.setAttribute('data-base-label', base);
    btn.textContent = n > 0 ? base + ' · ' + n : base;
    btn.classList.toggle('has-badge', n > 0);
  }

  // ---------------- kanban: render ----------------
  function renderBoard(cards) {
    lastCards = Array.isArray(cards) ? cards : [];
    updateProgress(lastCards);
    var board = document.getElementById('kanbanBoard');
    if (!board) return;
    board.textContent = '';
    var visibleTotal = lastCards.filter(cardVisible).length;
    if (visibleTotal < lastCards.length) {
      board.appendChild(el('p', { class: 'kanban-note' },
        'Показано ' + visibleTotal + ' из ' + lastCards.length + ' карточек (фильтр активен).'));
    }
    COLS.forEach(function (col) {
      var lane = el('div', { class: 'kanban-col', 'data-col': col.id });
      lane.style.background = col.tint;
      var items = lastCards.filter(function (c) { return c.col === col.id && cardVisible(c); })
        .sort(function (a, b) { return (a.position || 0) - (b.position || 0); });
      var countAll = lastCards.filter(function (c) { return c.col === col.id; }).length;
      var head = el('h4', null, col.title + ' · ' + countAll);
      head.style.borderLeft = '4px solid ' + col.color;
      head.style.paddingLeft = '8px';
      lane.appendChild(head);
      if (!items.length) {
        lane.appendChild(el('p', { class: 'kanban-note' },
          countAll ? 'Под фильтр не попали.' : 'Пусто — добавьте карточку выше.'));
      }
      items.forEach(function (card) {
        lane.appendChild(renderCard(card, col));
      });
      board.appendChild(lane);
    });
    wireDnD(board);
    setTabBadge('kanban', lastCards.length);
  }

  function renderCard(card, col) {
    var box = el('div', { class: 'kanban-card' + (isOverdue(card) ? ' overdue' : ''), draggable: 'true' });
    box.setAttribute('data-id', card.id);
    var pri = card.priority || 'medium';
    box.style.borderLeft = '4px solid ' + (pri === 'high' ? '#dc2626' : pri === 'low' ? '#16a34a' : '#d97706');

    var top = el('div', { class: 'kanban-card-top' });
    top.appendChild(el('strong', null, card.title || ''));
    if (pri !== 'medium') top.appendChild(el('span', 'kanban-pri', PRI_LABELS[pri] || ''));
    box.appendChild(top);
    if (card.note) box.appendChild(el('p', null, card.note));

    var meta = el('div', { class: 'kanban-card-meta' });
    if (card.due) {
      meta.appendChild(el('span', 'kanban-due' + (isOverdue(card) ? ' overdue' : ''),
        (isOverdue(card) ? '⏰ просрочено: ' : '📅 до ') + String(card.due).slice(0, 10)));
    }
    if (card.created_at) {
      meta.appendChild(el('span', 'kanban-created', 'создано ' + String(card.created_at).slice(0, 10)));
    }
    if (meta.children.length) box.appendChild(meta);

    var bar = el('div', { class: 'kanban-card-actions' });
    var idx = COLS.findIndex(function (c) { return c.id === card.col; });
    if (idx > 0) {
      var left = el('button', { type: 'button', title: 'Назад' }, '◀');
      left.addEventListener('click', function () { moveCard(card, COLS[idx - 1].id); });
      bar.appendChild(left);
    }
    if (idx < COLS.length - 1) {
      var right = el('button', { type: 'button', title: 'Вперёд' }, '▶');
      right.addEventListener('click', function () { moveCard(card, COLS[idx + 1].id); });
      bar.appendChild(right);
    }
    var edit = el('button', { type: 'button', title: 'Редактировать' }, '✏');
    edit.addEventListener('click', function () { openCardEditor(box, card); });
    bar.appendChild(edit);
    var del = el('button', { type: 'button', title: 'Удалить' }, '🗑');
    del.addEventListener('click', function () {
      store.kanban.remove(card.id).then(refreshKanban).catch(function () {
        setStatus('kanbanStatus', 'Не удалось удалить карточку.');
      });
    });
    bar.appendChild(del);
    box.appendChild(bar);
    return box;
  }

  // Inline editor: title, note, priority, due — no dialogs, no data loss.
  function openCardEditor(box, card) {
    if (box.querySelector('.kanban-editor')) return;
    var form = el('form', { class: 'kanban-editor' });
    var title = el('input', { type: 'text', maxlength: '200', value: card.title || '', 'aria-label': 'Название' });
    var note = el('input', { type: 'text', maxlength: '1000', value: card.note || '', placeholder: 'Заметка', 'aria-label': 'Заметка' });
    var pri = el('select', { 'aria-label': 'Приоритет' });
    ['high', 'medium', 'low'].forEach(function (p) {
      var o = el('option', { value: p }, PRI_LABELS[p]);
      if ((card.priority || 'medium') === p) o.selected = true;
      pri.appendChild(o);
    });
    var due = el('input', { type: 'date', 'aria-label': 'Срок' });
    due.value = card.due ? String(card.due).slice(0, 10) : '';
    var save = el('button', { type: 'submit' }, '💾 Сохранить');
    var cancel = el('button', { type: 'button', class: 'link' }, 'Отмена');
    [title, note, pri, due, save, cancel].forEach(function (n) { form.appendChild(n); });
    form.addEventListener('submit', function (ev) {
      ev.preventDefault();
      save.disabled = true;
      store.kanban.update(card.id, { title: title.value.trim(), note: note.value, priority: pri.value, due: due.value })
        .then(refreshKanban)
        .catch(function () {
          save.disabled = false;
          setStatus('kanbanStatus', 'Не удалось сохранить карточку.');
        });
    });
    cancel.addEventListener('click', function () { form.remove(); });
    box.appendChild(form);
  }

  // ---------------- kanban: DnD ----------------
  function wireDnD(board) {
    if (board.__dndWired) return; // listeners persist across re-renders
    board.__dndWired = true;
    var dragId = null;
    board.addEventListener('dragstart', function (e) {
      var card = e.target.closest ? e.target.closest('.kanban-card') : null;
      if (!card) return;
      dragId = card.getAttribute('data-id');
      card.classList.add('dragging');
      try { e.dataTransfer.setData('text/plain', dragId); e.dataTransfer.effectAllowed = 'move'; } catch (_) {}
    });
    board.addEventListener('dragend', function (e) {
      var card = e.target.closest ? e.target.closest('.kanban-card') : null;
      if (card) card.classList.remove('dragging');
      dragId = null;
      board.querySelectorAll('.kanban-col').forEach(function (l) { l.classList.remove('drop-target'); });
    });
    board.addEventListener('dragover', function (e) {
      var lane = e.target.closest ? e.target.closest('.kanban-col') : null;
      if (!lane) return;
      e.preventDefault();
      try { e.dataTransfer.dropEffect = 'move'; } catch (_) {}
      board.querySelectorAll('.kanban-col').forEach(function (l) { l.classList.toggle('drop-target', l === lane); });
    });
    board.addEventListener('drop', function (e) {
      var lane = e.target.closest ? e.target.closest('.kanban-col') : null;
      if (!lane) return;
      e.preventDefault();
      var id = dragId;
      try { id = e.dataTransfer.getData('text/plain') || dragId; } catch (_) {}
      var col = lane.getAttribute('data-col');
      if (!id || !col) return;
      var card = lastCards.filter(function (c) { return c.id === id; })[0];
      if (!card || card.col === col) return;
      store.kanban.move(id, col).then(refreshKanban).catch(function () {
        setStatus('kanbanStatus', 'Не удалось переместить карточку.');
      });
    });
  }

  function moveCard(card, col) {
    store.kanban.move(card.id, col).then(refreshKanban).catch(function () {
      setStatus('kanbanStatus', 'Не удалось переместить карточку.');
    });
  }

  function refreshKanban() {
    try {
      if (!store.configured) {
        store.kanban.list().then(renderBoard).catch(function () {
          showBoardMessage('Не удалось прочитать локальную доску. Обновите страницу.', 'kanban-error');
        });
        return;
      }
      store.ensureAuth().then(function (ok) {
        if (!ok) { renderKanbanLogin(); return; }
        setStatus('kanbanStatus', '');
        return store.kanban.list().then(renderBoard).catch(function (e) {
          setStatus('kanbanStatus', String(e.message || e).indexOf('auth') >= 0
            ? 'Нужен вход в Supabase.' : 'Доска недоступна.');
        });
      }).catch(function () {
        // Auth service unreachable — still show the login form, never a blank box.
        renderKanbanLogin();
      });
    } catch (e) {
      showBoardMessage('Ошибка доски: ' + (e && e.message ? e.message : e) + '. Обновите страницу (Ctrl+F5).', 'kanban-error');
    }
  }

  function renderKanbanLogin() {
    var board = document.getElementById('kanbanBoard');
    if (!board) return;
    board.textContent = '';
    setTabBadge('kanban', 0);
    var mode = 'signin'; // 'signin' | 'signup'
    var form = el('form', { class: 'kanban-login' });
    var email = el('input', { type: 'email', required: '', placeholder: 'Email', 'aria-label': 'Email' });
    var pass = el('input', { type: 'password', required: '', minlength: '6', placeholder: 'Пароль (не менее6 символов)', 'aria-label': 'Пароль' });
    var btn = el('button', { type: 'submit' }, 'Войти в доску');
    var toggle = el('button', { type: 'button', class: 'link' }, 'Создать доступ');
    var status = el('p', { role: 'status' });
    form.appendChild(email); form.appendChild(pass); form.appendChild(btn);
    form.appendChild(toggle); form.appendChild(status);

    toggle.addEventListener('click', function () {
      mode = mode === 'signin' ? 'signup' : 'signin';
      btn.textContent = mode === 'signin' ? 'Войти в доску' : 'Создать доступ и войти';
      toggle.textContent = mode === 'signin' ? 'Создать доступ' : 'Уже есть доступ — войти';
      status.textContent = '';
    });

    form.addEventListener('submit', function (event) {
      event.preventDefault();
      btn.disabled = true;
      var action = mode === 'signin'
        ? store.signIn(email.value.trim(), pass.value)
        : store.signUp(email.value.trim(), pass.value);
      action
        .then(function () {
          status.textContent = mode === 'signup' ? 'Доступ создан.' : '';
          return refreshKanban();
        })
        .catch(function () {
          status.textContent = mode === 'signin'
            ? 'Проверьте email и пароль.'
            : 'Не удалось создать доступ (возможно, он уже есть — попробуйте войти).';
        })
        .then(function () { btn.disabled = false; });
    });
    board.appendChild(form);
  }

  function wireKanban() {
    var addBtn = document.getElementById('kanbanAddBtn');
    if (!addBtn) {
      refreshKanban(); // even without the add-button, still show login/board
      return;
    }
    addBtn.addEventListener('click', function () {
      var title = (document.getElementById('kanbanTitle') || {}).value || '';
      var note = (document.getElementById('kanbanNote') || {}).value || '';
      var pri = (document.getElementById('kanbanPriority') || {}).value || 'medium';
      var due = (document.getElementById('kanbanDue') || {}).value || '';
      title = title.trim();
      if (!title) { setStatus('kanbanStatus', 'Введите название карточки.'); return; }
      store.kanban.add(title, note.trim(), 'backlog', { priority: pri, due: due })
        .then(function () {
          var t = document.getElementById('kanbanTitle'); if (t) t.value = '';
          var n = document.getElementById('kanbanNote'); if (n) n.value = '';
          var p = document.getElementById('kanbanPriority'); if (p) p.value = 'medium';
          var d = document.getElementById('kanbanDue'); if (d) d.value = '';
          setStatus('kanbanStatus', 'Карточка добавлена в Бэклог.');
          return refreshKanban();
        })
        .catch(function (e) {
          setStatus('kanbanStatus', String(e.message || e).indexOf('auth') >= 0
            ? 'Сначала войдите в доску.' : 'Не удалось добавить карточку.');
        });
    });

    // Filters: search, priority, overdue-only, reset.
    function bindFilter(id, ev, fn) {
      var node = document.getElementById(id);
      if (node) node.addEventListener(ev, fn);
    }
    bindFilter('kanbanSearch', 'input', function (e) { boardFilter.q = e.target.value.trim(); refreshKanban(); });
    bindFilter('kanbanPriFilter', 'change', function (e) { boardFilter.pri = e.target.value; refreshKanban(); });
    bindFilter('kanbanOverdue', 'change', function (e) { boardFilter.overdue = !!e.target.checked; refreshKanban(); });
    bindFilter('kanbanReset', 'click', function () {
      boardFilter = { q: '', pri: 'all', overdue: false };
      var s = document.getElementById('kanbanSearch'); if (s) s.value = '';
      var p = document.getElementById('kanbanPriFilter'); if (p) p.value = 'all';
      var o = document.getElementById('kanbanOverdue'); if (o) o.checked = false;
      refreshKanban();
    });

    refreshKanban();
  }

  // ---------------- moderation: queues ----------------
  var modQueue = 'pending';
  var modQuery = '';
  var modCounts = { pending: 0, published: 0, rejected: 0 };

  function itemMatchesQuery(item) {
    if (!modQuery) return true;
    var hay = ((item.author || '') + ' ' + (item.body || '') + ' ' + (item.page || '') + ' ' + (item.reply || '')).toLowerCase();
    return hay.indexOf(modQuery.toLowerCase()) >= 0;
  }

  function renderQueue(items) {
    var list = document.getElementById('moderationList');
    if (!list) return;
    list.textContent = '';
    var found = items.filter(itemMatchesQuery);
    if (modQuery && !found.length) {
      list.appendChild(el('p', null, 'По запросу «' + modQuery + '» ничего не найдено.'));
      return;
    }
    if (!found.length) {
      list.appendChild(el('p', null, modQueue === 'pending' ? 'Новых комментариев нет.'
        : modQueue === 'published' ? 'Опубликованных комментариев нет.' : 'Отклонённых комментариев нет.'));
      return;
    }
    found.forEach(function (item) {
      list.appendChild(renderModItem(item));
    });
  }

  function renderModItem(item) {
    var box = el('div', { class: 'moderation-item status-' + item.status });
    var head = el('div', { class: 'moderation-head' });
    var left = el('div');
    left.appendChild(el('strong', null, (item.author || 'Аноним')));
    var src = el('a', { class: 'moderation-src', href: item.page || '/', target: '_blank', rel: 'noopener' }, item.page || '/');
    left.appendChild(src);
    head.appendChild(left);
    head.appendChild(el('time', null, String(item.created_at || '').slice(0, 16).replace('T', ' ')));
    box.appendChild(head);
    box.appendChild(el('p', null, item.body || ''));
    if (item.reply) {
      var rep = el('div', { class: 'moderation-reply-view' });
      rep.appendChild(el('strong', null, '💬 Редакция: '));
      rep.appendChild(document.createTextNode(item.reply));
      box.appendChild(rep);
    }
    var bar = el('div', { class: 'moderation-actions' });
    if (item.status !== 'published') {
      var ok = el('button', { type: 'button' }, '✅ Одобрить');
      ok.addEventListener('click', function () { decide(item.id, 'published'); });
      bar.appendChild(ok);
    }
    if (item.status !== 'rejected') {
      var no = el('button', { type: 'button', class: 'danger' }, '✖ Отклонить');
      no.addEventListener('click', function () { decide(item.id, 'rejected'); });
      bar.appendChild(no);
    }
    if (item.status === 'pending') {
      var ans = el('button', { type: 'button' }, '💬 Ответ');
      ans.addEventListener('click', function () {
        if (box.querySelector('.moderation-reply')) return;
        box.appendChild(buildReplyForm(item));
      });
      bar.appendChild(ans);
    }
    if (item.status !== 'pending') {
      var back = el('button', { type: 'button', class: 'secondary' }, '↩ В очередь');
      back.addEventListener('click', function () { decide(item.id, 'pending'); });
      bar.appendChild(back);
    }
    var del = el('button', { type: 'button', class: 'danger' }, '🗑');
    del.addEventListener('click', function () {
      if (!window.confirm('Удалить комментарий навсегда?')) return;
      store.moderation.remove(item.id).then(refreshModeration).catch(function () {
        setStatus('moderationStatus', 'Не удалось удалить комментарий.');
      });
    });
    bar.appendChild(del);
    box.appendChild(bar);
    return box;
  }

  function decide(id, status) {
    store.moderation.setStatus(id, status)
      .then(refreshModeration)
      .catch(function () { setStatus('moderationStatus', 'Не удалось обновить статус.'); });
  }

  // Auto-answer templates: one click publishes the comment with a canned reply.
  var REPLY_TEMPLATES = [
    'Спасибо за отзыв! Комментарий опубликован.',
    'Спасибо! Вопрос принят — отвечу лично по указанным контактам.',
    'Спасибо за наблюдение, комментарий опубликован с учётом замечания.',
  ];

  function buildReplyForm(item) {
    var wrap = el('div', { class: 'moderation-reply' });
    var chips = el('div', { class: 'reply-templates' });
    var area = el('textarea', { rows: '3', 'aria-label': 'Ответ редакции', placeholder: 'Ответ редакции (до2000 символов)' });
    REPLY_TEMPLATES.forEach(function (text) {
      var chip = el('button', { type: 'button' }, text.slice(0, 48) + (text.length > 48 ? '…' : ''));
      chip.addEventListener('click', function () { area.value = text; });
      chips.appendChild(chip);
    });
    var send = el('button', { type: 'button' }, 'Одобрить с ответом');
    var cancel = el('button', { type: 'button', class: 'link' }, 'Отмена');
    send.addEventListener('click', function () {
      var text = area.value.trim();
      if (!text) { setStatus('moderationStatus', 'Введите или выберите шаблон ответа.'); return; }
      send.disabled = true;
      store.moderation.replyWith(item.id, text)
        .then(refreshModeration)
        .catch(function () {
          send.disabled = false;
          setStatus('moderationStatus', 'Не удалось отправить ответ.');
        });
    });
    cancel.addEventListener('click', function () { wrap.remove(); });
    wrap.appendChild(chips); wrap.appendChild(area);
    var row = el('div', { class: 'moderation-actions' });
    row.appendChild(send); row.appendChild(cancel);
    wrap.appendChild(row);
    return wrap;
  }

  // Load all three queues to keep badges accurate; render the active one.
  function refreshModeration() {
    if (!store.configured) {
      setStatus('moderationStatus', 'Supabase не настроен — модерация появится после подключения.');
      return;
    }
    store.ensureAuth().then(function (ok) {
      if (!ok) {
        setStatus('moderationStatus', 'Войдите в Supabase на вкладке «Канбан», чтобы пройти модерацию.');
        setTabBadge('moderation', 0);
        return;
      }
      return Promise.all([
        store.moderation.list('pending'),
        store.moderation.list('published'),
        store.moderation.list('rejected'),
      ]).then(function (queues) {
        modCounts.pending = queues[0].length;
        modCounts.published = queues[1].length;
        modCounts.rejected = queues[2].length;
        setTabBadge('moderation', modCounts.pending);
        setStatus('moderationStatus', '');
        var active = queues[['pending', 'published', 'rejected'].indexOf(modQueue)];
        renderQueue(active);
        updateQueueTabs();
      }).catch(function () { setStatus('moderationStatus', 'Список недоступен.'); });
    }).catch(function () { setStatus('moderationStatus', 'Сервис авторизации недоступен — обновите страницу.'); });
  }

  function updateQueueTabs() {
    ['pending', 'published', 'rejected'].forEach(function (q) {
      var btn = document.querySelector('.queue-btn[data-queue="' + q + '"]');
      if (!btn) return;
      btn.classList.toggle('active', modQueue === q);
      var names = { pending: 'Ожидают', published: 'Опубликованы', rejected: 'Отклонены' };
      btn.textContent = names[q] + ' · ' + modCounts[q];
    });
  }

  function wireModeration() {
    document.querySelectorAll('.queue-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        modQueue = btn.getAttribute('data-queue') || 'pending';
        refreshModeration();
      });
    });
    var search = document.getElementById('modSearch');
    if (search) search.addEventListener('input', function (e) {
      modQuery = e.target.value.trim();
      refreshModeration();
    });
    var approveAll = document.getElementById('modApproveAll');
    if (approveAll) approveAll.addEventListener('click', function () {
      if (!modCounts.pending) { setStatus('moderationStatus', 'Очередь пуста.'); return; }
      if (!window.confirm('Одобрить все ожидающие комментарии (' + modCounts.pending + ')?')) return;
      approveAll.disabled = true;
      store.moderation.list('pending').then(function (items) {
        return store.moderation.bulk(items.map(function (i) { return i.id; }), 'published');
      }).then(function (n) {
        setStatus('moderationStatus', 'Опубликовано разом: ' + n + '.');
        return refreshModeration();
      }).catch(function () {
        setStatus('moderationStatus', 'Не удалось выполнить массовое действие.');
      }).then(function () { approveAll.disabled = false; });
    });
    var refresh = document.getElementById('modRefresh');
    if (refresh) refresh.addEventListener('click', refreshModeration);
  }

  function init() {
    try {
      wireKanban();
      wireModeration();
      refreshModeration();
    } catch (e) {
      showBoardMessage('Ошибка инициализации кабинета: ' + (e && e.message ? e.message : e) + '. Обновите страницу (Ctrl+F5).', 'kanban-error');
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
