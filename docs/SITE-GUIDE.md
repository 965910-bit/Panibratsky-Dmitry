# Руководство по сайту scm-news.ru

Этот документ описывает, что где лежит, как устроены основные части сайта и что делать, когда нужно что-то поменять.
Секреты, пароли и токены здесь не указаны и не должны попадать в репозиторий.

- Сайт: https://scm-news.ru
- Репозиторий: https://github.com/965910-bit/Panibratsky-Dmitry
- Основная ветка: `main` (сайт собирается из неё)

---

## 1. Карта репозитория

| Что | Где | Комментарий |
|---|---|---|
| Страницы сайта | `*.html` в корне | Всё публичное; служебные описаны в разделе 9 |
| Главное меню | блок `<nav>` в каждой странице, скрипт [`scripts/build_menu.py`](../scripts/build_menu.py) | Раздел 3 |
| Общие стили | [`css/executive.css`](../css/executive.css) и [`css/executive-pages.css`](../css/executive-pages.css) | `executive.css` дублируется внутри `index.html` (блок `HOME_STYLES`), тест требует совпадения |
| Скрипты меню и темы | [`js/executive-pages.js`](../js/executive-pages.js), [`js/executive-theme.js`](../js/executive-theme.js) | Мобильное меню и светлая/тёмная тема |
| Отзывы (публичная страница) | [`reviews.html`](../reviews.html), [`js/reviews.js`](../js/reviews.js) | Отзывы берутся из базы |
| Работа с базой | [`js/scm-store.js`](../js/scm-store.js), [`js/scm-supabase-config.js`](../js/scm-supabase-config.js) | Общий слой для отзывов, комментариев, статистики |
| Кабинет владельца | [`cabinet.html`](../cabinet.html), [`js/cabinet-dashboard.js`](../js/cabinet-dashboard.js), [`js/cabinet-reviews.js`](../js/cabinet-reviews.js) | Вход через Supabase Auth |
| Визитка | вкладка «📇 Визитка» в [`cabinet.html`](../cabinet.html), [`css/cabinet-vizitka.css`](../css/cabinet-vizitka.css) | Публичного файла `vizitka.html` больше нет |
| Блог | [`blog.html`](../blog.html) | Комментарии через базу |
| Новости | [`trends.html`](../trends.html), [`trends-logistics.html`](../trends-logistics.html), [`digest.html`](../digest.html) | Раздел меню «Новости и блог» |
| Карта сайта | [`sitemap.xml`](../sitemap.xml), [`robots.txt`](../robots.txt) | |
| Service worker | [`sw.js`](../sw.js) | Самоуничтожающийся: ничего не кэширует |
| Тесты | [`tests/`](../tests) | Раздел 8 |
| Автоматизация | [`.github/workflows/`](../.github/workflows) | 99 файлов, раздел 7 |

---

## 2. Страницы сайта

Все адреса даны относительно https://scm-news.ru/.

**Обо мне:** [Опыт](../experience.html), [Карьера](../career.html), [Отзывы](../reviews.html), [О проекте (концепция платформы)](../business-plan.html), [Политика конфиденциальности](../privacy.html), [Условия Search Console](../scm-search-console-terms.html), [Конфиденциальность Search Console](../scm-search-console-privacy.html).

**Экспертиза:** [Экспертиза (страница)](../expertise.html), [Проекты](../projects.html), [Сертификаты](../certificates.html), кейсы: [SCM кейсы](../scm-case-studies.html), [Лаборатория кейсов](../scm-case-lab.html), [Отраслевые кейсы](../scm-sector-cases.html), [Доп. разборы](../scm-advanced-practice.html), [Архитектор цепи](../scm-architect.html); практика: [Стратегия](../scm-flow-practice.html), [Закупки](../scm-procurement-practice.html), [Улучшение процессов](../scm-improvement-practice.html), [Проектирование сетей](../scm-network-operations.html), [Проблемы логистики](../scm-problems.html); развитие: [Академия](../scm-academy.html), [Внутренняя академия](../scm-internal-academy.html), [Карта лидера](../scm-leader-map.html), [AI и прогнозирование](../scm-future-practice.html), [Данные и BI](../scm-data-practice.html), [Устойчивая цепь](../scm-sustainable-practice.html).

**База знаний:**
- Новости и блог: [Тренды логистики](../trends-logistics.html), [Новости логистики](../trends.html), [Дайджест](../digest.html), [Блог](../blog.html), [Контур 360°](../kontur-360.html).
- Инструменты: [Инструменты](../tools.html), [Справочник](../scm-toolkit-guide.html), [Чек-лист](../checklist.html), [Аудитор](../auditor.html), [Самопроверка запасов](../scm-diagnostic.html), [Диагностика цепи](../scm-review-questions.html), [Промпты](../prompts.html), [KPI-центр](../kpi-center.html), [Формулы KPI](../scm-metrics.html), [Рабочий лист](../scm-book-worksheet.html), [Методика запасов](../inventory-methodology.html), [Рынок вакансий](../analytics.html), [SCM Search Console](../scm-search-console.html).
- Калькуляторы: [Все калькуляторы](../calculators.html), [Точка заказа](../reorder-point-calculator.html), [Страховой запас](../safety-stock-calculator.html), [ROP](../rop-calculator.html), [Оборачиваемость](../inventory-turnover-calculator.html), [Простой транспорта](../demurrage-calculator.html).
- Энциклопедия: [База знаний](../wiki.html), [SCM Wiki](../scm-encyclopedia.html), [Карта SCM](../scm-knowledge.html), [Структура знаний](../scm-navigator.html), [Каталог тем](../scm-topic-catalog.html), [Теги](../tags.html), [Библиотека](../library.html), [Книги и практика](../scm-reading-practice.html), [Руководства](../scm-practical-guides.html), [Складская техника](../scm-warehouse-equipment.html).

**Главная:** [index.html](../index.html) (адрес `/`).

**Контакты:** [contact.html](../contact.html) (кнопка «Связаться» в меню).

**Не в меню, намеренно:** [Кабинет продвижения](../promotion.html) (закрыт входом, `noindex`).

**Служебные (не для посетителей):** `cabinet.html`, `admin.html`, `login.html`, `kabinet-demo.html`, `404.html`, `offline.html`, `avariya.html`, `hh-oauth-callback.html`, файлы проверки поисковиков (`google…html`, `yandex…html`, `zen…html`).

---

## 3. Меню

### Структура
- **Главная** → `/`
- **Обо мне** → Опыт, Карьера, Отзывы; раздел «О проекте»: Концепция платформы, Политика конфиденциальности, Условия и Конфиденциальность Search Console.
- **Экспертиза** → раздел «Работы»: Результаты (`/#cases`), Проекты, Сертификаты; «Кейсы», «Практика», «Развитие» (список в разделе 2).
- **База знаний** → «Новости и блог», «Инструменты», «Калькуляторы», «Энциклопедия» (список в разделе 2).
- **Связаться** → [contact.html](../contact.html)

Полная схема задана в списке `MENU` в [`scripts/build_menu.py`](../scripts/build_menu.py).

### Как изменить меню
1. Отредактируйте список `MENU` в `scripts/build_menu.py`.
2. Выполните из корня репозитория: `python3 scripts/build_menu.py .`
   Скрипт заменяет блок `executive-nav` на всех страницах, где он есть.
3. Главная (`index.html`) использует отдельный блок `site-nav`. Скрипт его не меняет: обновите его вручную по той же структуре (функция `build_home_nav` в скрипте выдаёт готовый HTML).
4. Шесть страниц с собственной вёрсткой (`auditor.html`, `checklist.html`, `demurrage-calculator.html`, `rop-calculator.html`, `kontur-360.html`, `scm-search-console.html`) получили меню вручную. Ссылки «на главную» там ведут на `index.html`, а не на `/`. Если запустить скрипт, эти ссылки вернутся к `/`, поэтому после запуска проверьте эти шесть страниц.
5. Запустите тесты (раздел 8).

### Версия стилей
Файлы `css/executive-pages.css` подключены с параметром `?v=20261228e`. После изменения CSS обновите параметр на всех страницах, где он указан, иначе браузеры могут показать старую версию:
`grep -l 'executive-pages.css?v=' *.html`

---

## 4. Отзывы

- **Где хранятся:** в таблице `comments` базы Supabase, страница `page = /reviews.html`.
- **Публичная страница:** [reviews.html](../reviews.html) загружает опубликованные отзывы через [`js/reviews.js`](../js/reviews.js).
- **Управление:** кабинет, вкладка «⭐ Отзывы» ([cabinet.html](../cabinet.html)): модерация, ручное добавление, ответ владельца, удаление.
- **Правила полей:**
  - `rating`: от 1 до 5;
  - `position`: пусто или от 2 до 120 символов;
  - `company`: показывается только если `company_public` включён;
  - `body`: не короче 20 символов для ручных отзывов, не короче 80 для публичной формы.
- **Исторический факт:** 10 статичных карточек перенесены в базу, все опубликованы, средняя оценка 4,70.
- **Исправленная ошибка:** сохранение отзыва с пустыми должностью и компанией падало (PR #793). Сейчас пустые поля сохраняются корректно.
- **Защита от CSP:** `reviews.html` работает с ограничениями Content-Security-Policy (PR #792, тест [`tests/test_reviews_csp.py`](../tests/test_reviews_csp.py)).

---

## 5. Кабинет владельца

- **Адрес:** [cabinet.html](../cabinet.html) (ссылка из меню не выводится, это внутренняя страница).
- **Вход:** Supabase Auth (PR #780). Локальная метка входа больше не используется.
- **Вкладки:** статистика и дашборд, отзывы, визитка, импорт, проверки сайта («Страж сайта»).
- **Статистика посещений:** `/api/pv/stats` отдаёт данные только владельцу с входом (PR #782). Кабинет передаёт токен владельца; рассылка в Telegram токена не имеет.
- **Визитка:** публичный `vizitka.html` удалён, визитка доступна только в кабинете (PR #791).

---

## 6. Новости и блог

- **Новости логистики** — [trends.html](../trends.html). Раздел «Новости и блог» в меню.
- **Тренды логистики** — [trends-logistics.html](../trends-logistics.html).
- **Дайджест** — [digest.html](../digest.html): агрегирует отраслевые RSS-источники через `/api/rss`.
- **Автоматические публикации новостей** — бот создаёт PR вида «Автоматическое обновление новостей» (например, PR #796). Такие PR нужно проверять перед слиянием: в них меняются `sitemap.xml` и файл `.github/skip-indexing-for-this-deployment`.
- **Блог** — [blog.html](../blog.html). Открытый вопрос: сообщение «Не получилось отправить» в форме комментариев. Нужен статус запроса из DevTools (раздел 10).
- **Новостные ссылки** убраны из текста страниц и блоков «Что посмотреть дальше» (PR #798). Новости доступны через меню.

---

## 7. Автоматизация (GitHub Actions)

В `.github/workflows/` 99 файлов. По назначению:
- **41** отправляют отчёты в Telegram (секреты `TELEGRAM_REPORT_BOT_TOKEN` и `TELEGRAM_REPORT_CHAT_ID`; значения в репозиторий не записываются).
- **42** запускаются по расписанию (`cron`).
- **43** используют ключи Google, GA4 или BigQuery.
- **26** берут данные с внешних сайтов (hh.ru, ATI, RSS, Яндекс и Google Вебмастер).

**Еженедельная рассылка** — [`weekly-digest.yml`](../.github/workflows/weekly-digest.yml), понедельник 09:00 по Москве.
- Содержит: просмотры (`/api/pv/stats`, сейчас HTTP 401, см. раздел 10), топ страниц и целей, состояние sitemap, рынок труда (`hh_history.json`), CI.
- Исправление (PR #795): шаг получал `TELEGRAM_REPORT_CHAT_ID` и `GH_TOKEN` из `github.token`, раньше чат не находился.
- Ручной запуск: `gh workflow run weekly-digest.yml`.

**GA4 и Search Console** (решение: оставить как есть):
- Регулярные отчёты: `analytics-ga4-reports-monitor`, `analytics-private-snapshot`, `analytics-ga4-wif`.
- Защита приватности: `analytics-ga4-form-privacy-monitor` (ежедневно). Не отключать без проверки.
- Резервная копия: `analytics-ga4-encrypted-backup`.
- Разовые инструменты настройки и диагностики остаются в репозитории и запускаются вручную.

---

## 8. Тесты и проверка

- Python: `python3 -m unittest discover -s tests -p 'test_*.py'`. Последний результат: 1629 OK, пропущено 51.
- JavaScript: `node --test tests/executive-pages.test.js`.
- Тест [`tests/test_site.py`](../tests/test_site.py) проверяет, что каждая страница из `sitemap.xml` использует меню и что блок стилей главной совпадает с `css/executive.css`.
- Браузерные проверки (`tests/…browser…`) в песочнице не запускаются: нужен `CHROME_PATH`.
- Визуально проверяйте на компьютере и телефоне: в тестах нет проверки вёрстки.

---

## 9. Как добавить страницу

1. Создайте `имя.html` по образцу страницы с меню (например, `calculators.html`).
2. Добавьте её в `MENU` в `scripts/build_menu.py`, запустите скрипт.
3. Добавьте страницу в `sitemap.xml`.
4. Если страница не должна быть публичной, поставьте `<meta name="robots" content="noindex">` и не добавляйте в меню.
5. Запустите тесты.

Если страница старого типа (без `executive-nav`), сначала переведите её на общее меню по образцу `checklist.html`.

---

## 10. Открытые вопросы

| Вопрос | Статус |
|---|---|
| Статистика в рассылке (`/api/pv/stats` → HTTP 401) | Вы выбрали пропустить. Цифры смотрите в кабинете |
| Форма блога «Не получилось отправить» | Нужен статус запроса из DevTools: F12 → «Сеть» → код ответа и текст |
| Проверка главной `Homepage browser regression` в CI | Падает на `main`. Причину не выяснял, журнал недоступен из песочницы |
| Сеть у части пользователей (Ростелеком) | Сайт отдаётся полностью; с мобильного интернета открывается. Причина на стороне провайдера |
| Блок «Быстрые проверки» на «Инструментах» | Решение: оставить |
| Кабинет продвижения (`promotion.html`) вне меню | Решение: оставить вне меню |
| Визуальная проверка на компьютере | Вы проверили: всё в порядке |

---

## 11. История (основные PR)

- **#782** — `/api/pv/stats` только для владельца.
- **#785, #786, #788** — отзывы перенесены в базу, модерация в кабинете, ручное добавление.
- **#790** — единое меню на всех страницах.
- **#791** — визитка перенесена из публичного сайта в кабинет.
- **#792** — CSP для `reviews.html`.
- **#793** — исправлено сохранение отзыва с пустыми полями.
- **#795** — еженедельная рассылка: чат и токен для CI.
- **#796** — автоматическое обновление новостей (слито с ошибкой проверки главной, см. раздел 10).
- **#798** — меню по разделам, все публичные страницы в меню, новости только через меню, общее меню на страницах с собственной вёрсткой, удалён старый заголовок и `style.css`.

Историю смотрите в [списке PR](https://github.com/965910-bit/Panibratsky-Dmitry/pulls?q=is%3Apr+is%3Amerged).
