/* Command palette (Ctrl+K / ⌘K): navigate the cabinet and run actions
   with fuzzy-ish filtering. Pure client-side, no network. */
(function () {
  'use strict';

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  var overlay, input, list;
  var active = 0;
  var filtered = [];

  var COMMANDS = [
    // Tabs
    { icon: '🏠', title: 'Главная — дашборд', hint: 'вкладка', run: () => go('home') },
    { icon: '🔍', title: 'SEO-аудит', hint: 'вкладка', run: () => go('seo') },
    { icon: '📧', title: 'Подписчики', hint: 'вкладка', run: () => go('subscribers') },
    { icon: '📋', title: 'Заявки', hint: 'вкладка', run: () => go('leads') },
    { icon: '📱', title: 'MAX (каналы)', hint: 'вкладка', run: () => go('max') },
    { icon: '📝', title: 'Ручные новости', hint: 'вкладка', run: () => go('manual-news') },
    { icon: '📦', title: 'Складская аналитика', hint: 'вкладка', run: () => go('warehouse-analytics') },
    { icon: '🚛', title: 'Транспортная аналитика', hint: 'вкладка', run: () => go('transport-analytics') },
    { icon: '🗂', title: 'Личный канбан', hint: 'вкладка', run: () => go('kanban') },
    { icon: '💬', title: 'Комментарии — модерация', hint: 'вкладка', run: () => go('moderation') },
    { icon: '💾', title: 'Импорт / Экспорт', hint: 'вкладка', run: () => go('import') },
    // Actions
    { icon: '🔄', title: 'Обновить дашборд', hint: 'действие', run: () => { go('home'); const b = document.getElementById('dashRefresh'); if (b) b.click(); } },
    { icon: '📊', title: 'Скачать статистику CSV', hint: 'действие', run: () => { if (window.CAB && window.CAB.downloadStatsCsv) window.CAB.downloadStatsCsv(); else toast('Откройте «Главная» и попробуйте ещё раз'); } },
    { icon: '⬇️', title: 'Облачный бэкап (JSON)', hint: 'действие', run: () => { go('import'); const b = document.getElementById('exportCloudBtn'); if (b) setTimeout(() => b.click(), 150); } },
    { icon: '✅', title: 'Одобрить все комментарии', hint: 'действие', run: () => { go('moderation'); const b = document.getElementById('modApproveAll'); if (b) setTimeout(() => b.click(), 150); } },
    // Links
    { icon: '🌐', title: 'Открыть сайт', hint: 'ссылка', run: () => window.open('https://scm-news.ru', '_blank') },
    { icon: '🗞', title: 'Дайджест', hint: 'ссылка', run: () => window.open('https://scm-news.ru/digest.html', '_blank') },
    { icon: '🏷', title: 'Теги', hint: 'ссылка', run: () => window.open('https://scm-news.ru/tags.html', '_blank') },
    { icon: '🗺', title: 'Карта сайта', hint: 'ссылка', run: () => window.open('https://scm-news.ru/sitemap.xml', '_blank') },
    { icon: '🤖', title: 'Тех-бот в Telegram', hint: 'ссылка', run: () => window.open('https://t.me/OtchetyPoSaytuBot', '_blank') },
    { icon: '📈', title: 'Статистика PV (API)', hint: 'ссылка', run: () => window.open('https://scm-news.ru/api/pv/stats', '_blank') },
  ];

  function go(tab) {
    var btn = document.querySelector('.tab-btn[data-tab="' + tab + '"]');
    if (btn) btn.click();
    close();
  }

  function toast(msg) {
    if (window.CAB && window.CAB.toast) window.CAB.toast(msg);
  }

  function score(cmd, q) {
    if (!q) return 1;
    var t = (cmd.title + ' ' + cmd.hint).toLowerCase();
    var i = t.indexOf(q);
    if (i < 0) return 0;
    return i === 0 ? 3 : 1;
  }

  function render() {
    var q = (input.value || '').trim().toLowerCase();
    filtered = COMMANDS
      .map(function (c) { return { c: c, s: score(c, q) }; })
      .filter(function (x) { return x.s > 0; })
      .sort(function (a, b) { return b.s - a.s; })
      .map(function (x) { return x.c; })
      .slice(0, 12);
    if (active >= filtered.length) active = 0;
    list.textContent = '';
    if (!filtered.length) {
      list.appendChild(el('div', 'palette-item', 'Ничего не найдено — попробуйте «канбан», «бэкап», «теги»…'));
      return;
    }
    filtered.forEach(function (c, i) {
      var item = el('div', 'palette-item' + (i === active ? ' active' : ''));
      item.appendChild(el('span', null, c.icon));
      item.appendChild(el('span', null, c.title));
      item.appendChild(el('span', 'pi-hint', c.hint));
      item.addEventListener('mouseenter', function () { active = i; render(); });
      item.addEventListener('click', function () { c.run(); });
      list.appendChild(item);
    });
  }

  function open() {
    if (!overlay) build();
    overlay.style.display = 'flex';
    input.value = '';
    active = 0;
    render();
    setTimeout(function () { input.focus(); }, 30);
  }

  function close() {
    if (overlay) overlay.style.display = 'none';
  }

  function build() {
    overlay = document.getElementById('paletteOverlay');
    input = document.getElementById('paletteInput');
    list = document.getElementById('paletteList');
    if (!overlay || !input || !list) return;
    input.addEventListener('input', function () { active = 0; render(); });
    overlay.addEventListener('click', function (e) { if (e.target === overlay) close(); });
    input.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown') { e.preventDefault(); active = Math.min(active + 1, filtered.length - 1); render(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); active = Math.max(active - 1, 0); render(); }
      else if (e.key === 'Enter') { e.preventDefault(); if (filtered[active]) filtered[active].run(); }
      else if (e.key === 'Escape') close();
    });
  }

  document.addEventListener('keydown', function (e) {
    if ((e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K' || e.code === 'KeyK')) {
      e.preventDefault();
      if (overlay && overlay.style.display === 'flex') close();
      else open();
    } else if (e.key === 'Escape') {
      close();
    }
  });

  document.addEventListener('DOMContentLoaded', function () {
    build();
    var btn = document.getElementById('paletteOpen');
    if (btn) btn.addEventListener('click', open);
  });
})();
