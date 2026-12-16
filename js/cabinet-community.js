/* Cabinet: personal kanban (own tab) + comment moderation list.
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

  // Instant placeholder so the owner sees SOMETHING before async work.
  var initial = boardBox();
  if (initial && !initial.children.length) {
    initial.appendChild(el('p', { class: 'kanban-note' }, 'Загрузка доски…'));
  }

  // ---------------- kanban ----------------
  function renderBoard(cards) {
    var board = document.getElementById('kanbanBoard');
    if (!board) return;
    board.textContent = '';
    COLS.forEach(function (col) {
      var lane = el('div', { class: 'kanban-col', 'data-col': col.id });
      lane.style.background = col.tint;
      var items = cards.filter(function (c) { return c.col === col.id; })
        .sort(function (a, b) { return (a.position || 0) - (b.position || 0); });
      var head = el('h4', null, col.title + ' · ' + items.length);
      head.style.borderLeft = '4px solid ' + col.color;
      head.style.paddingLeft = '8px';
      lane.appendChild(head);
      if (!items.length) {
        lane.appendChild(el('p', { class: 'kanban-note' }, 'Пусто — добавьте карточку выше.'));
      }
      items.forEach(function (card) {
        var box = el('div', { class: 'kanban-card' });
        box.appendChild(el('strong', null, card.title || ''));
        if (card.note) box.appendChild(el('p', null, card.note));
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
        var del = el('button', { type: 'button', title: 'Удалить' }, '🗑');
        del.addEventListener('click', function () {
          store.kanban.remove(card.id).then(refreshKanban).catch(function () {
            setStatus('kanbanStatus', 'Не удалось удалить карточку.');
          });
        });
        bar.appendChild(del);
        box.appendChild(bar);
        lane.appendChild(box);
      });
      board.appendChild(lane);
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
      title = title.trim();
      if (!title) { setStatus('kanbanStatus', 'Введите название карточки.'); return; }
      store.kanban.add(title, note.trim(), 'backlog')
        .then(function () {
          var t = document.getElementById('kanbanTitle'); if (t) t.value = '';
          var n = document.getElementById('kanbanNote'); if (n) n.value = '';
          setStatus('kanbanStatus', '');
          return refreshKanban();
        })
        .catch(function (e) {
          setStatus('kanbanStatus', String(e.message || e).indexOf('auth') >= 0
            ? 'Сначала войдите в доску.' : 'Не удалось добавить карточку.');
        });
    });
    refreshKanban();
  }

  // ---------------- moderation ----------------
  function renderPending(items) {
    var list = document.getElementById('moderationList');
    if (!list) return;
    list.textContent = '';
    if (!items.length) {
      list.appendChild(el('p', null, 'Новых комментариев нет.'));
      return;
    }
    items.forEach(function (item) {
      var box = el('div', { class: 'moderation-item' });
      var head = el('div', { class: 'moderation-head' });
      head.appendChild(el('strong', null, (item.author || 'Аноним') + ' · ' + item.page));
      head.appendChild(el('time', null, String(item.created_at || '').slice(0, 16).replace('T', ' ')));
      box.appendChild(head);
      box.appendChild(el('p', null, item.body || ''));
      var bar = el('div', { class: 'moderation-actions' });
      var ok = el('button', { type: 'button' }, '✅ Одобрить');
      var no = el('button', { type: 'button', class: 'danger' }, '✖ Отклонить');
      var ans = el('button', { type: 'button' }, '💬 Ответ');
      ok.addEventListener('click', function () { decide(item.id, 'published'); });
      no.addEventListener('click', function () { decide(item.id, 'rejected'); });
      bar.appendChild(ok); bar.appendChild(no); bar.appendChild(ans);
      box.appendChild(bar);
      ans.addEventListener('click', function () {
        if (box.querySelector('.moderation-reply')) return;
        box.appendChild(buildReplyForm(item));
      });
      list.appendChild(box);
    });
  }

  function decide(id, status) {
    store.moderation.setStatus(id, status)
      .then(refreshPending)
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
        .then(refreshPending)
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

  function refreshPending() {
    if (!store.configured) { setStatus('moderationStatus', 'Supabase не настроен — модерация появится после подключения.'); return; }
    store.ensureAuth().then(function (ok) {
      if (!ok) { setStatus('moderationStatus', 'Войдите в Supabase на вкладке «Канбан», чтобы пройти модерацию.'); return; }
      return store.moderation.list('pending').then(function (items) {
        setStatus('moderationStatus', '');
        renderPending(items);
      }).catch(function () { setStatus('moderationStatus', 'Список недоступен.'); });
    });
  }

  function init() {
    try {
      wireKanban();
      refreshPending();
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
