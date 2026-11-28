/* Local catalog search and deep links. The full catalog remains usable without JS. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory;
  else factory(root.document, root);
})(typeof window !== 'undefined' ? window : globalThis, function (document, window) {
  'use strict';
  const control = document.getElementById('catalog-search-control');
  const input = document.getElementById('catalog-search-input');
  const status = document.getElementById('catalog-search-status');
  const empty = document.getElementById('catalog-search-empty');
  const sections = Array.from(document.querySelectorAll('#catalog details'));
  const entries = Array.from(document.querySelectorAll('#catalog .reading-catalog > li'));
  if (!control || !input || !status || !empty || !sections.length || !entries.length) return;
  const normalize = value => value.normalize('NFKC').toLocaleLowerCase('ru-RU').replace(/ё/g, 'е').trim();
  let previousOpen = null;
  function update() {
    const terms = normalize(input.value).split(/\s+/).filter(Boolean);
    if (terms.length && !previousOpen) previousOpen = sections.map(section => section.open);
    let count = 0;
    for (const entry of entries) {
      const number = entry.id.replace(/^book-/, '');
      const text = normalize(number + ' ' + number.padStart(2, '0') + ' ' + entry.textContent);
      const match = terms.every(term => text.includes(term));
      entry.hidden = !match;
      if (match) count++;
    }
    sections.forEach((section, index) => {
      if (terms.length) {
        const hasMatch = Array.from(section.querySelectorAll('.reading-catalog > li')).some(entry => !entry.hidden);
        section.hidden = !hasMatch;
        if (hasMatch) section.open = true;
      } else {
        section.hidden = false;
        if (previousOpen) section.open = previousOpen[index];
      }
    });
    if (!terms.length) previousOpen = null;
    status.textContent = 'Показано записей: ' + count + ' из ' + entries.length + '.';
    empty.hidden = count !== 0;
  }
  function revealFragment() {
    const match = /^#book-(\d+)$/.exec(window.location.hash);
    if (!match) return;
    const entry = document.getElementById('book-' + match[1]);
    if (!entry || !entries.includes(entry)) return;
    if (entry.hidden) { input.value = ''; update(); }
    const section = entry.closest('details');
    if (!section) return;
    const wasClosed = !section.open;
    section.hidden = false;
    section.open = true;
    if (wasClosed && typeof entry.scrollIntoView === 'function') entry.scrollIntoView();
  }
  input.addEventListener('input', update);
  window.addEventListener('hashchange', revealFragment);
  update();
  control.hidden = false;
  revealFragment();
});
