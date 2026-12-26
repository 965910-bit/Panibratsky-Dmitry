/* Public lead form «Получить разбор» (ecosystem loop П1).
 * Inserts a lead row into Supabase (anon + RLS insert policy) and shows an
 * honest result: success only after the API confirms, otherwise a fallback
 * to the contact page. No PII is stored on the client, no cookies.
 *
 * Usage: <script src="js/lead-form.js" data-lead-kind="calculator:safety" defer></script>
 */
(function () {
  'use strict';

  // Publishable config (anon key is safe to ship; RLS grants INSERT only).
  var CFG = window.SCM_SUPABASE || {
    url: 'https://wutccqywflfwqmjnjssi.supabase.co',
    anonKey: 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Ind1dGNjcXl3Zmxmd3Ftam5qc3NpIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTczNjEwMDEsImV4cCI6MjExMjkzNzAwMX0.gfbL63TRv6U7jLOJ4x8Y-TjUe6AsmLkE9YepW9D3HYA',
  };

  function kind() {
    var s = document.currentScript && document.currentScript.getAttribute('data-lead-kind');
    return s || 'general';
  }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function buildStyles() {
    if (document.getElementById('lead-form-css')) return;
    var css = document.createElement('style');
    css.id = 'lead-form-css';
    css.textContent = [
      '.lead-fab{position:fixed;right:18px;bottom:18px;z-index:900;background:#1e40af;color:#fff;',
      'border:0;border-radius:28px;padding:12px 18px;font:inherit;font-weight:700;font-size:.92em;',
      'cursor:pointer;box-shadow:0 8px 24px rgba(30,64,175,.35);transition:transform .15s,background .2s;}',
      '.lead-fab:hover{background:#1d4ed8;transform:translateY(-2px)}',
      '.lead-overlay{position:fixed;inset:0;background:rgba(15,23,42,.6);z-index:1001;',
      'display:flex;align-items:center;justify-content:center;padding:16px;}',
      '.lead-modal{background:#fff;color:#0f172a;border-radius:14px;width:min(440px,100%);',
      'padding:22px 24px;box-shadow:0 24px 70px rgba(0,0,0,.4);font:inherit;}',
      '.lead-modal h3{margin:0 0 6px;font-size:1.15em}',
      '.lead-modal p.lead-sub{margin:0 0 14px;font-size:.88em;opacity:.75}',
      '.lead-modal label{display:block;font-size:.85em;font-weight:700;margin:10px 0 4px}',
      '.lead-modal input,.lead-modal textarea{width:100%;box-sizing:border-box;padding:9px 11px;',
      'border:1px solid #cbd5e1;border-radius:8px;font:inherit;font-size:.95em;background:#f8fafc}',
      '.lead-modal input:focus,.lead-modal textarea:focus{outline:2px solid #93c5fd;border-color:#93c5fd}',
      '.lead-modal .lead-actions{display:flex;gap:10px;margin-top:16px}',
      '.lead-modal button[type=submit]{flex:1;background:#1e40af;color:#fff;border:0;border-radius:8px;',
      'padding:11px;font:inherit;font-weight:700;cursor:pointer}',
      '.lead-modal button[type=submit]:disabled{opacity:.6;cursor:wait}',
      '.lead-modal .lead-cancel{background:#e2e8f0;color:#0f172a;border:0;border-radius:8px;',
      'padding:11px 14px;font:inherit;cursor:pointer}',
      '.lead-msg{margin-top:12px;font-size:.9em;border-radius:8px;padding:9px 12px;display:none}',
      '.lead-msg.ok{display:block;background:#dcfce7;color:#166534}',
      '.lead-msg.err{display:block;background:#fee2e2;color:#991b1b}',
      '.lead-hp{position:absolute;left:-9999px;width:1px;height:1px;opacity:0}',
      '@media(max-width:480px){.lead-fab{right:12px;bottom:12px;padding:10px 14px;font-size:.85em}}',
    ].join('\n');
    document.head.appendChild(css);
  }

  function openModal() {
    if (document.getElementById('leadOverlay')) {
      document.getElementById('leadOverlay').style.display = 'flex';
      return;
    }
    buildStyles();
    var ov = el('div', 'lead-overlay');
    ov.id = 'leadOverlay';
    var m = el('div', 'lead-modal');
    m.setAttribute('role', 'dialog');
    m.setAttribute('aria-label', 'Заявка на разбор');
    m.appendChild(el('h3', null, '📋 Получить подробный разбор'));
    m.appendChild(el('p', 'lead-sub', 'Опишите задачу — ответим в течение рабочего дня. Расчёт на странице остаётся в вашем браузере.'));

    m.appendChild(el('label', null, 'Как к вам обращаться *'));
    var name = el('input'); name.type = 'text'; name.required = true; name.maxLength = 120;
    name.placeholder = 'Имя или компания'; name.autocomplete = 'name'; name.id = 'leadName';
    m.appendChild(name);

    m.appendChild(el('label', null, 'Контакт для ответа *'));
    var contact = el('input'); contact.type = 'text'; contact.required = true; contact.maxLength = 200;
    contact.placeholder = 'Email, Telegram или телефон'; contact.id = 'leadContact';
    m.appendChild(contact);

    m.appendChild(el('label', null, 'Задача (необязательно)'));
    var note = el('textarea'); note.rows = 3; note.maxLength = 2000;
    note.placeholder = 'Например: посчитать страховой запас для 30 SKU'; note.id = 'leadNote';
    m.appendChild(note);

    // Consent (152-FZ): required before sending; text links to the draft privacy policy.
    var consentWrap = el('label', 'lead-consent');
    consentWrap.style.cssText = 'display:flex;gap:8px;align-items:flex-start;margin-top:12px;font-size:.85em;font-weight:400;';
    var consent = el('input'); consent.type = 'checkbox'; consent.id = 'leadConsent'; consent.style.marginTop = '3px';
    var consentText = el('span', null, 'Согласен(на) на обработку имени и контакта для ответа на заявку. Подробнее — в политике конфиденциальности (privacy.html).');
    consentWrap.appendChild(consent); consentWrap.appendChild(consentText);
    m.appendChild(consentWrap);

    // Honeypot: real users never focus it.
    var hp = el('input', 'lead-hp'); hp.type = 'text'; hp.tabIndex = -1; hp.autocomplete = 'off';
    hp.setAttribute('aria-hidden', 'true'); hp.id = 'leadHoneypot';
    m.appendChild(hp);

    var msg = el('div', 'lead-msg'); msg.id = 'leadMsg'; msg.setAttribute('role', 'status');
    m.appendChild(msg);

    var actions = el('div', 'lead-actions');
    var submit = el('button', null, 'Отправить заявку');
    submit.type = 'submit';
    var cancel = el('button', 'lead-cancel', 'Отмена');
    cancel.type = 'button';
    actions.appendChild(submit);
    actions.appendChild(cancel);
    m.appendChild(actions);
    ov.appendChild(m);
    document.body.appendChild(ov);

    ov.addEventListener('click', function (e) { if (e.target === ov) ov.style.display = 'none'; });
    cancel.addEventListener('click', function () { ov.style.display = 'none'; });
    submit.addEventListener('click', function () { send(submit, msg); });
    contact.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); send(submit, msg); } });
    setTimeout(function () { name.focus(); }, 50);
  }

  function fail(msgEl, text) {
    msgEl.className = 'lead-msg err';
    msgEl.textContent = text + ' ';
    // Immediate working channel (no DB needed): the technical Telegram bot.
    var tg = el('a', null, '📝 В Telegram-бота →');
    tg.href = 'https://t.me/OtchetyPoSaytuBot';
    tg.target = '_blank';
    tg.rel = 'noopener';
    tg.style.color = 'inherit';
    tg.style.textDecoration = 'underline';
    tg.style.marginRight = '10px';
    msgEl.appendChild(tg);
    var a = el('a', null, 'или страница контактов →');
    a.href = 'contact.html';
    a.style.color = 'inherit';
    a.style.textDecoration = 'underline';
    msgEl.appendChild(a);
  }

  async function send(submit, msgEl) {
    var name = document.getElementById('leadName');
    var contact = document.getElementById('leadContact');
    var note = document.getElementById('leadNote');
    var hp = document.getElementById('leadHoneypot');
    if (hp && hp.value) { msgEl.className = 'lead-msg ok'; msgEl.textContent = '✅ Заявка принята!'; return; }
    if (!name.value.trim() || !contact.value.trim()) {
      msgEl.className = 'lead-msg err';
      msgEl.textContent = 'Заполните имя и контакт, пожалуйста.';
      return;
    }
    var consentEl = document.getElementById('leadConsent');
    if (!consentEl || !consentEl.checked) {
      msgEl.className = 'lead-msg err';
      msgEl.textContent = 'Поставьте галочку согласия на обработку данных.';
      return;
    }
    submit.disabled = true;
    submit.textContent = 'Отправляем…';
    var payload = {
      name: name.value.trim().slice(0, 120),
      contact: contact.value.trim().slice(0, 200),
      kind: kind().slice(0, 40),
      note: ('Страница: ' + location.pathname + ' | Согласие на обработку: да' + (note.value ? '\n' + note.value : '')).slice(0, 2000),
    };
    try {
      var res = await fetch(CFG.url + '/rest/v1/leads', {
        method: 'POST',
        headers: {
          'content-type': 'application/json',
          'apikey': CFG.anonKey,
          'authorization': 'Bearer ' + CFG.anonKey,
          'prefer': 'return=minimal',
        },
        body: JSON.stringify(payload),
      });
      if (!res.ok && res.status !== 201) throw new Error('http_' + res.status);
      msgEl.className = 'lead-msg ok';
      msgEl.textContent = '✅ Заявка принята! Ответим в течение рабочего дня.';
      name.value = ''; contact.value = ''; note.value = '';
      setTimeout(function () { document.getElementById('leadOverlay').style.display = 'none'; }, 1800);
    } catch (e) {
      // Honest failure: never claim success without server confirmation.
      fail(msgEl, 'Не отправилось (сеть или правила доступа).');
    } finally {
      submit.disabled = false;
      submit.textContent = 'Отправить заявку';
    }
  }

  function init() {
    if (!document.body) return;
    buildStyles();
    var fab = el('button', 'lead-fab', '📋 Получить разбор');
    fab.type = 'button';
    fab.setAttribute('aria-label', 'Оставить заявку на разбор');
    fab.addEventListener('click', openModal);
    document.body.appendChild(fab);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
