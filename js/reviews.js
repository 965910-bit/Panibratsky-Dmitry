(() => {
  const form = document.getElementById('review-form');
  if (!form) return;
  const status = document.getElementById('status');
  const text = document.getElementById('review-text');
  const counter = document.getElementById('review-counter');
  const MIN = 80;
  const MAX = 3000;
  const EMAIL = 'dmitry.gerasimov.2026@yandex.ru';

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
    return { name, position, rating, body, message: lines.join('\n') };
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

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const data = compose();
    const error = validate(data);
    if (error) { setStatus(error, true); return; }
    const subject = 'Отзыв для SCM News — ' + data.position + ', ' + data.name;
    const href = 'mailto:' + EMAIL + '?subject=' + encodeURIComponent(subject) + '&body=' + encodeURIComponent(data.message);
    setStatus('Открывается почтовое приложение… Если письмо не открылось — нажмите «Скопировать текст» и отправьте его на ' + EMAIL + '.');
    window.location.href = href;
  });

  document.getElementById('review-copy').addEventListener('click', () => {
    const data = compose();
    const error = validate(data);
    if (error) { setStatus(error, true); return; }
    const done = () => setStatus('Текст отзыва скопирован. Вставьте его в письмо на ' + EMAIL + ' и отправьте — после модерации отзыв появится на странице.');
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(data.message).then(done, () => setStatus('Не удалось скопировать автоматически — выделите текст вручную.', true));
    } else {
      setStatus('Автоматическое копирование недоступно в этом браузере — скопируйте данные вручную.', true);
    }
  });
})();
