/* Public comment widget for #scm-comments mounts.
   Hidden until Supabase is configured; published rows only; new comments
   land as 'pending' until the owner approves them in the cabinet. */
(function () {
  'use strict';
  var mount = document.getElementById('scm-comments');
  if (!mount || !window.SCMStore || !SCMStore.configured) return;

  var page = location.pathname || '/';
  var THROTTLE_KEY = 'scm_comment_last';
  var THROTTLE_MS = 30000;

  function el(tag, attrs, text) {
    var node = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) { node.setAttribute(k, attrs[k]); });
    if (text != null) node.textContent = text;
    return node;
  }

  function renderList(items) {
    var list = mount.querySelector('.scm-comments-list');
    if (!list) return;
    list.textContent = '';
    if (!items.length) {
      list.appendChild(el('p', { class: 'scm-comments-empty' }, 'Комментариев пока нет — будьте первым.'));
      return;
    }
    items.forEach(function (item) {
      var box = el('article', { class: 'scm-comment' });
      var head = el('header');
      head.appendChild(el('strong', null, item.author || 'Аноним'));
      head.appendChild(el('time', null, String(item.created_at || '').slice(0, 10)));
      box.appendChild(head);
      box.appendChild(el('p', null, item.body || ''));
      if (item.reply) {
        var rep = el('div', { class: 'scm-comment-reply' });
        var who = el('strong', null, 'Дмитрий Герасимов');
        var pic = el('img', { src: 'images/profile-hero-480.webp', alt: '', width: '32', height: '32', loading: 'lazy', decoding: 'async' });
        pic.setAttribute('style', 'width:32px;height:32px;border-radius:50%;object-fit:cover;object-position:50% 25%;vertical-align:middle;margin-right:8px');
        who.insertBefore(pic, who.firstChild);
        rep.appendChild(who);
        rep.appendChild(el('p', null, item.reply));
        box.appendChild(rep);
      }
      list.appendChild(box);
    });
  }

  function renderForm() {
    var form = el('form', { class: 'scm-comments-form', novalidate: '' });
    var name = el('input', { type: 'text', name: 'author', required: '', maxlength: '80',
      placeholder: 'Ваше имя', 'aria-label': 'Ваше имя' });
    var body = el('textarea', { name: 'body', required: '', maxlength: '2000',
      rows: '4', placeholder: 'Комментарий', 'aria-label': 'Комментарий' });
    // honeypot: invisible to people, filled by bots → server rejects via RLS
    var hp = el('input', { type: 'text', name: 'website', tabindex: '-1',
      autocomplete: 'off', 'aria-hidden': 'true' });
    hp.style.cssText = 'position:absolute;left:-10000px;top:auto;width:1px;height:1px;opacity:0;';
    var consentLabel = el('label', { class: 'scm-comments-consent' });
    consentLabel.style.cssText = 'display:flex;gap:8px;align-items:flex-start;font-size:.85em;margin:6px 0;';
    var consent = el('input', { type: 'checkbox', id: 'scmCommentConsent' });
    consent.style.marginTop = '3px';
    consentLabel.appendChild(consent);
    consentLabel.appendChild(el('span', null, 'Согласен(на) на публикацию имени и текста комментария и на их обработку. Подробнее — в политике конфиденциальности (privacy.html).'));
    var submit = el('button', { type: 'submit' }, 'Отправить');
    var status = el('p', { class: 'scm-comments-status', role: 'status', 'aria-live': 'polite' });
    form.appendChild(name); form.appendChild(body); form.appendChild(hp);
    form.appendChild(consentLabel);
    form.appendChild(submit); form.appendChild(status);

    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var last = Number(localStorage.getItem(THROTTLE_KEY) || 0);
      if (Date.now() - last < THROTTLE_MS) {
        status.textContent = 'Слишком часто. Подождите немного и попробуйте снова.';
        return;
      }
      var author = name.value.trim();
      var text = body.value.trim();
      if (!author || !text) { status.textContent = 'Заполните имя и текст комментария.'; return; }
      if (!consent.checked) { status.textContent = 'Поставьте галочку согласия на обработку данных.'; return; }
      submit.disabled = true;
      SCMStore.addComment(page, author, text, hp.value)
        .then(function () {
          localStorage.setItem(THROTTLE_KEY, String(Date.now()));
          form.reset();
          status.textContent = 'Спасибо! Комментарий появится после проверки.';
        })
        .catch(function () {
          status.textContent = 'Не получилось отправить. Попробуйте позже.';
        })
        .then(function () { submit.disabled = false; });
    });
    return form;
  }

  var title = el('h2', { class: 'scm-comments-title' }, 'Комментарии');
  var list = el('div', { class: 'scm-comments-list' });
  mount.appendChild(title);
  mount.appendChild(list);
  mount.appendChild(renderForm());

  SCMStore.listComments(page).then(renderList).catch(function () {
    list.textContent = '';
    list.appendChild(el('p', { class: 'scm-comments-empty' }, 'Комментарии временно недоступны.'));
  });
})();
