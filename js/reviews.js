(() => {
  const form = document.getElementById('review-form');
  if (!form) return;
  const status = document.getElementById('status');
  const text = document.getElementById('review-text');
  const counter = document.getElementById('review-counter');
  const MIN = 80;
  const MAX = 3000;
  const EMAIL = 'dmitry.gerasimov.2026@yandex.ru';
  const storeReady = () => Boolean(window.SCMStore && SCMStore.configured);

  function setStatus(message, isError) {
    status.textContent = message || '';
    status.classList.toggle('is-error', Boolean(isError));
  }

  function updateCounter() {
    const len = text.value.length;
    counter.textContent = len + ' / ' + MIN;
    counter.classList.toggle('is-ok', len >= MIN && len <= MAX);
    counter.classList.toggle('is-bad', len > 0 && len < MIN);
  }
  text.addEventListener('input', updateCounter);
  updateCounter();

  function companyLine() {
    const name = document.getElementById('review-company').value.trim();
    const open = document.getElementById('review-company-open').checked;
    if (!name) return 'Компания: не указана (скрывается)';
    return open ? 'Компания: ' + name : 'Компания: «' + '*'.repeat(7) + '» (название скрыто автором)';
  }

  function ratingValue() {
    const checked = form.querySelector('input[name="rating"]:checked');
    return checked ? checked.value : '';
  }

  function compose() {
    const name = document.getElementById('review-name').value.trim();
    const position = document.getElementById('review-position').value.trim();
    const company = document.getElementById('review-company').value.trim();
    const companyOpen = document.getElementById('review-company-open').checked;
    const rating = ratingValue();
    const body = text.value.trim();
    const lines = [
      'Отзыв для публикации на scm-news.ru/reviews.html',
      '',
      'Имя: ' + name,
      'Должность: ' + position,
      companyLine(),
      'Оценка: ' + rating + ' из 5',
      '',
      'Текст отзыва:',
      body,
      '',
      'Страница: https://scm-news.ru/reviews.html'
    ];
    return { name, position, company, companyOpen, rating, body, message: lines.join('\n') };
  }

  function validate(data) {
    if (data.name.length < 2) return 'Укажите имя или псевдоним (от 2 символов).';
    if (data.position.length < 2) return 'Укажите должность (от 2 символов).';
    if (!data.rating) return 'Поставьте оценку от 1 до 5 звёзд.';
    if (data.body.length < MIN) return 'Текст отзыва — минимум ' + MIN + ' символов (сейчас ' + data.body.length + ').';
    if (data.body.length > MAX) return 'Текст отзыва — не больше ' + MAX + ' символов.';
    if (!document.getElementById('review-consent').checked) return 'Отметьте согласие на публикацию после модерации.';
    return '';
  }

  // Main path: the review is stored and goes to moderation (no e-mail needed).
  async function sendToStore(data) {
    setStatus('Отправляю отзыв…', false);
    await SCMStore.addReview({
      author: data.name,
      position: data.position,
      rating: Number(data.rating),
      body: data.body,
      company: data.company,
      companyPublic: data.companyOpen,
    });
    form.reset();
    updateCounter();
    setStatus('Спасибо! Отзыв получен и появится на сайте после модерации.', false);
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const data = compose();
    const error = validate(data);
    if (error) { setStatus(error, true); return; }
    if (storeReady()) {
      try {
        await sendToStore(data);
      } catch (e) {
        setStatus('Не удалось отправить отзыв. Попробуйте ещё раз или нажмите «Скопировать текст» и отправьте письмо на ' + EMAIL + '.', true);
      }
      return;
    }
    const subject = 'Отзыв для SCM News — ' + data.position + ', ' + data.name;
    const href = 'mailto:' + EMAIL + '?subject=' + encodeURIComponent(subject) + '&body=' + encodeURIComponent(data.message);
    setStatus('Открывается почтовое приложение… Если письмо не открылось — нажмите «Скопировать текст» и отправьте его на ' + EMAIL + '.', false);
    window.location.href = href;
  });

  document.getElementById('review-copy').addEventListener('click', () => {
    const data = compose();
    const error = validate(data);
    if (error) { setStatus(error, true); return; }
    const done = () => setStatus('Текст отзыва скопирован. Вставьте его в письмо на ' + EMAIL + ' и отправьте — после модерации отзыв появится на сайте.', false);
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(data.message).then(done, () => setStatus('Не удалось скопировать автоматически — выделите текст вручную.', true));
    } else {
      setStatus('Автоматическое копирование недоступно в этом браузере — скопируйте данные вручную.', true);
    }
  });

  // Published reviews from the store, shown under the static cards.
  function stars(n) {
    const v = Math.max(0, Math.min(5, Number(n) || 0));
    return '★'.repeat(v) + '☆'.repeat(5 - v);
  }
  function card(item) {
    const article = document.createElement('article');
    article.className = 'review-card';
    const st = document.createElement('p');
    st.className = 'review-stars';
    st.setAttribute('aria-label', 'Оценка ' + (Number(item.rating) || 0) + ' из 5');
    st.textContent = stars(item.rating);
    const meta = document.createElement('p');
    meta.className = 'review-meta';
    const who = document.createElement('strong');
    who.textContent = item.author || 'Аноним';
    meta.appendChild(who);
    meta.appendChild(document.createTextNode(' · ' + (item.position || '')));
    if (item.company) meta.appendChild(document.createTextNode(' · ' + item.company));
    const body = document.createElement('p');
    body.className = 'review-text';
    body.textContent = item.body || '';
    article.append(st, meta, body);
    if (item.reply) {
      const wrap = document.createElement('div');
      wrap.className = 'review-reply';
      const label = document.createElement('p');
      label.className = 'review-reply-label';
      const pic = document.createElement('img');
      pic.src = 'images/profile-hero-480.webp';
      pic.alt = '';
      pic.width = 32;
      pic.height = 32;
      pic.loading = 'lazy';
      pic.decoding = 'async';
      pic.setAttribute('style', 'width:32px;height:32px;border-radius:50%;object-fit:cover;object-position:50% 25%;vertical-align:middle;margin-right:8px');
      label.appendChild(pic);
      label.appendChild(document.createTextNode('Ответ Дмитрия Герасимова'));
      const reply = document.createElement('p');
      reply.className = 'review-reply-text';
      reply.textContent = item.reply;
      wrap.append(label, reply);
      article.appendChild(wrap);
    }
    return article;
  }

  async function loadPublished() {
    const grid = document.getElementById('reviews-live');
    const empty = document.getElementById('reviews-empty');
    const count = document.getElementById('reviews-count');
    if (!grid || !empty) return;
    if (!storeReady()) {
      empty.textContent = 'Отзывы временно недоступны. Попробуйте позже.';
      empty.hidden = false;
      return;
    }
    try {
      const items = await SCMStore.listPublishedReviews();
      grid.textContent = '';
      items.forEach((item) => grid.appendChild(card(item)));
      if (count) count.textContent = 'ОПУБЛИКОВАНО: ' + items.length + ' · КОМПАНИИ СКРЫТЫ';
      empty.hidden = items.length > 0;
    } catch (e) {
      empty.textContent = 'Не удалось загрузить отзывы. Обновите страницу.';
      empty.hidden = false;
    }
  }
  loadPublished();
})();
