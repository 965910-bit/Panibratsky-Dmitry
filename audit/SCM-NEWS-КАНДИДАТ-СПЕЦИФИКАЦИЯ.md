# SCM News — спецификация локального кандидата (подготовка без релиза)

Дата среза: рабочее дерево на `bd0dfe35ba1000fddd4e918e9ead98881f638c70` (`main`, HEAD ветки совпадает).
Это инвентаризация для будущего отдельного решения о релизе. Она не является релизом, PR или согласием на публикацию.

## Объём рабочего дерева

- Изменено отслеживаемых файлов относительно `main`: **101**; неотслеживаемых: **44**.
- Это накопленная работа нескольких проходов, а не один кандидат. Просто заменить опубликованные файлы локальными нельзя.

## Ядро кандидата по сверке плана (недели 1–5)

Не опубликованы в сборке Pages и присутствуют только локально:

- `scm-reading-practice.html`: якоря `service-fee-scenarios`, `incident-status-update`, `capacity-allocation-model`, `air-chargeable-weight`, `delivery-unloading`, `epcis-correction`, `buyer-order-feasibility`, `humanitarian-allocation` (якорь `reorder-data-quality` уже опубликован и в ядро не входит).
- `scm-encyclopedia.html`: якорь `otif-explanation` (вместе с формой калькулятора OTIF).

Проверки ядра на этом срезе:

- Адресные тесты содержания: **60 тестов OK** (`test_service_fee_content`, `test_incident_update_content`, `test_delivery_unloading_content`, `test_epcis_correction_content`, `test_resource_air_freight_content`, `test_reuse_humanitarian_content`, `test_responsible_order_content`, `test_otif_content`, `test_additional_book_practices`, `test_five_direction_development`).
- `check_sitemap_anchors.py` — OK; `check_sitemap_inlinks.py` — OK.

**Ключевой риск состава:** host-файлы нельзя выпускать «по одному якорю» без посекционной работы. Дифф `scm-reading-practice.html` — +495 строк: 30 новых статей, правки 6 уже опубликованных статей и перестройка опубликованного каталога; `scm-encyclopedia.html` — +49 строк. Посекционный состав и зависимости приведены ниже.

## Остальные изменения (не ядро недель 1–5)

- **Executive-редизайн:** `index.html`, `career.html`, `experience.html` и большинство `scm-*.html`, `css/executive*.css`, `js/executive*.js`, `kontur-360.html` + изображения, связанные браузерные тесты. Требует отдельного обзора и замеров; с ядром не смешивать.
- **Калькуляторы и инструменты:** `inventory-*-calculator.html`, `safety-stock-calculator.html`, `reorder-point-calculator.html`, `calculators.html`, `js/lcl-wm-calculator.js` (новый), их тесты.
- **Wiki и каталоги:** `wiki.html` (171 ссылка указателя локально против 160 публично), `library.html`, `scm-topic-catalog.html`, `scripts/book_coverage_queue.py`.
- **Служебное:** `sitemap.xml`, `scripts/generate_sitemap.py`, `scripts/audit_static_assets.py`, `server/assistant.js`, `_config.yml`, `README.md`, `package.json` (только списки тестов; зависимости синхронны с lock), `tools/pagespeed/package-lock.json`.
- **Удаления (отдельное решение, в кандидат не включать без подтверждения):** `.github/workflows/hh-skills-snapshot.yml`, `scripts/hh_skills_snapshot.py`, `research/hh_skills_*`.
- **Не трогать в рамках кандидата:** `.github/workflows/update_news.yml` (изменён в рабочем дереве; новостной контур на паузе).
- **Документация аудита:** отчёты недель 1–5, сверка, статус этапа 1, журналы книг — локальные рабочие документы, не часть сайта.

## Подтверждено сверкой

- Спорные маршруты `rop-calculator.html`, `demurrage-calculator.html`, `scm-search-console.html`, `scm-search-console-privacy.html` присутствуют и в `main`, и локально. Это не 404; как новые файлы в кандидат не включать.
- `package-lock.json` не отличается от `main`; корневые зависимости `package.json` совпадают с lock.

## Классификация двух падений полного набора (проверено 2026-12-14)

Прогон `tests.test_semantic_content tests.test_site`: 34 теста, 2 падения. **Оба вне ядра кандидата:**

1. `test_search_answer_pages_keep_formulas_limits_and_internal_links` — причина не в HTML, а в локальной правке самого теста. В `main` тест требует ровно по одному `js/analytics-consent.js` и `js/visitor-events.js` на страницах-ответах; локальная версия теста заменяет это на запрет обоих скриптов (`assertNotRegex`). HTML при этом не менялся: и в `main`, и локально `inventory-turnover-calculator.html` подключает оба скрипта по одному разу. Итог: локально ужесточённое ожидание приватности не реализовано в разметке. Это поток «различия аналитики»; ни тест, ни HTML без отдельного решения не править (события самостоятельно не включать и не отключать).
2. `test_no_previous_surname_in_public_text_or_paths` — локальная правка `audit/продвижение/GA4-WIF-автоматизация.md` добавляла прямую ссылку на run GitHub Actions; URL репозитория содержит прежнюю фамилию и срабатывал на скан по её латинской подстроке. **Исправлено 2026-12-14:** ссылка заменена текстом с номером run (`48951861877`), URL убран; тест проходит. В `main` совпадений в файле не было; это документация аудита, не кандидат.

Вывод: полный набор рабочего дерева не зелёный из-за двух посторонних локальных изменений; ядро кандидата и его расширенный набор (см. ниже) проходят.

## Посекционный состав двух host-файлов

Добавленные идентификаторы секций относительно `main` (удаления в диффе — перемещения/переформатирование тех же секций, не потери):

### `scm-reading-practice.html` (+495 строк; статей 26 в `main` → 56 локально)

Точное множество новых идентификаторов относительно `main` — **38, удалённых — 0** (проверено сравнением множеств `id`, 2026-12-14). Каталог `book-1`…`book-144`, поиск по каталогу, секции направлений и ряд практических секций **уже опубликованы**; дифф их перестраивает, а не добавляет. Из 26 существующих статей содержимое изменено у 6: `five-directions`, `contract-control`, `packaging-tradeoff`, `supply-finance`, `responsible-purchasing`, `customs-import` — эти правки уже опубликованного текста требуют построчного обзора отдельно от новых секций.

Новые секции:

- **Группа A — ядро недель 1–5 (8 статей):** `service-fee-scenarios`, `incident-status-update`, `capacity-allocation-model`, `air-chargeable-weight`, `delivery-unloading`, `epcis-correction`, `buyer-order-feasibility`, `humanitarian-allocation`.
- **Группа D — LCL-калькулятор (1 статья + форма):** `lcl-weight-measurement`, `lcl-wm-form/help/mass/volume/rate/minimum/extra/output` (+ новый `js/lcl-wm-calculator.js`, тест `tests/lcl-wm-calculator.test.js`).
- **Группа E — дополнительные практические статьи (21):** `career-skill-evidence`, `cash-plan-repayment`, `change-pilot-mix`, `collaboration-cost-allocation`, `customer-survey-coverage`, `empty-distance-and-load`, `feedback-incentive-evidence`, `hospitality-waste-measurement`, `immersive-training-comparison`, `integration-reconciliation`, `knowledge-transfer-coverage`, `ledger-evidence-boundaries`, `multimodal-emissions-comparison`, `portfolio-common-movement`, `profit-cash-inventory`, `recruitment-funnel-evidence`, `returnable-packaging-economics`, `safety-exposure-measures`, `shared-supplier-risk`, `training-follow-up-coverage`, `workload-change-capacity`.

Зависимости новых секций между собой (внутренние ссылки): ядро A зависит от группы E только одной ссылкой `capacity-allocation-model → #profit-cash-inventory`; LCL ссылается на ядро (`lcl-weight-measurement → #air-chargeable-weight`); внутри E есть цепочки (`portfolio-common-movement → cash-plan-repayment → profit-cash-inventory`, `workload-change-capacity ↔ training-follow-up-coverage → change-pilot-mix` и др.). Все ссылки ядра на каталог книг и на якоря других страниц (`scm-network-operations`, `scm-practical-guides#incoterms`, `scm-procurement-practice#contracts`, `scm-advanced-practice#supply-allocation`) разрешаются уже в `main`.

### `scm-encyclopedia.html` (+49 строк)

- **Группа F — OTIF:** новых идентификаторов всего 2 — `otif-explanation` (ядро) и `otif-input-help`; сам калькулятор OTIF (`otif-calculator/form/completed/total/output`) и `glossary`/`metrics` уже в `main`, локально перестроены.

Покрытие тестами: каждая группа имеет адресные тесты (Python и/или JS). Расширенный прогон кандидата — 15 модулей, **90 тестов OK** (ядро 60 + `test_knowledge_transfer_content`, `test_profit_cash_inventory_content`, `test_change_pilot_content`, `test_catalog_final_pass`, `test_book_coverage_queue`). Секции без Python-теста (`agricultural-due-diligence`, `eu-import-preparation`, `us-import-preparation`, `inventory-nrv`, LCL) покрыты `tests/reading-practice.test.js` / `tests/lcl-wm-calculator.test.js`.

Следствие для будущего релиза: кандидат можно собирать по группам (A отдельно от B–F), но внутри одного host-файла группы делят общий файл — релиз группы A потребует либо включения остальных групп файла, либо посекционной сборки. Это решение владельца при согласовании состава.

## Факт-чек ядра (группы A и F, выполнен 2026-12-14)

Автоматизированный слой по 9 секциям ядра (`service-fee-scenarios`, `incident-status-update`, `capacity-allocation-model`, `air-chargeable-weight`, `delivery-unloading`, `epcis-correction`, `buyer-order-feasibility`, `humanitarian-allocation`, `otif-explanation`):

- Объём 437–840 слов; у каждой 2–4 внешних источника, все авторитетные для темы: FAR 16.601 и World Bank (закупки), CDC/WHO (коммуникация инцидентов), IATA и DHL (платный вес), ICC Incoterms 2020 и trade.gov (поставка/разгрузка), GS1 EPCIS и AWS Builders' Library (исправление событий), ILO и OECD Due Diligence (заказы/ответственные закупки), Logistics Cluster и IFRC (гуманитарное распределение), APQC и McKinsey (OTIF), страницы издателя Kogan Page (модель распределения мощностей).
- Все числа и проценты — учебные примеры с явно прописанными допущениями, а не утверждения о внешних фактах: доли даны интервалами при неизвестных (`60–75%`, `40–55%`), гуманитарный план назван учебным, сравнение Incoterms — с оговоркой «не юридическое заключение».
- Выборочная проверка арифметики сходится: объёмный вес 3×100×80×60 см = 1 440 000 см³, /6000 = 240 кг против фактических 180 кг; DAP 110 000+6 000+8 000 = 124 000 ₽ против DPU 121 000 ₽; тарифный сценарий A = 60 000 + 12×90 000 + 3 000h = 1 140 000 + 3 000h.
- Дубли между секциями ядра не выявлены: темы, примеры и источники не пересекаются; пересечения только по внутренним ссылкам на каталог и смежные секции (см. зависимости выше).
- Оговорка границы: проверялись локальные тексты и их внутренние ссылки; содержимое внешних страниц по ссылкам в этом проходе не перечитывалось, карточки книг не выдаются за полное чтение.

## Факт-чек остальных групп (E, D; выполнен 2026-12-14)

Тем же автоматизированным методом проверены 21 статья группы E и LCL-статья группы D:

- Все 22 секции имеют внешние источники (1–3 на секцию) и явные оговорки учебности/допущений; объём 277–684 слова.
- Домены источников авторитетны по темам: IFRS (4 секции), NIST и OSHA (безопасность/измерения), CDC/WHO, ILO, World Bank, FAO, EPA archive, GHG Protocol, GS1, EC, FCA, HSE, APQC и др. Коммерческих/непроверяемых доменов не выявлено.
- Выборочная проверка самой «числовой» секции `change-pilot-mix` (17 процентов): это разобранный пример парадокса Симпсона — 90/1000 = 9%, 160/2000 = 8%, итог 100/2000 = 5% против 160/2100 ≈ 7,6% — арифметика верна, вывод снабжён оговоркой «ноль в группе не доказывает отсутствия риска».
- Граница та же, что у ядра: внешние страницы по ссылкам не перечитывались; карточки книг за полное чтение не выдаются.

## Локальный лабораторный замер payload (выполнен 2026-12-14)

Метод payload: `audit/lab_measurement.py` (повторяем: `python3 audit/lab_measurement.py`), сравнение локальной версии с `origin/main`. Вес активов для обеих версий взят с локального диска (приближение).

Метод рендеринга (добавлен в том же проходе): Lighthouse 13.6.0, headless Chromium из `@sparticuz/chromium` (GitHub, `CHROME_PATH=/tmp/chromium`, `LD_LIBRARY_PATH=/tmp/al2023/lib`), локальный `http.server`, кандидат из рабочего дерева против worktree `origin/main`, по 3 прогона на конфигурацию, в таблице медианы. Это лабораторный замер на эмулируемом устройстве; не полевые данные. Полные числа и команда повтора: `audit/SCM-NEWS-КАНДИДАТ-ЗАМЕР-LIGHTHOUSE.json`.

| Страница | Версия | HTML | gzip | DOM | Активы | Итого |
|---|---|---:|---:|---:|---:|---:|
| `scm-reading-practice.html` | main | 274.0 КБ | 68.2 КБ | 1 869 | 44.6 КБ | 318.6 КБ |
| `scm-reading-practice.html` | кандидат | 537.9 КБ | 124.7 КБ | 3 383 | 49.0 КБ | 586.8 КБ |
| `scm-encyclopedia.html` | main | 50.6 КБ | 14.0 КБ | 399 | 44.6 КБ | 95.2 КБ |
| `scm-encyclopedia.html` | кандидат | 58.2 КБ | 16.1 КБ | 436 | 44.6 КБ | 102.8 КБ |

Выводы payload: энциклопедия растёт умеренно (+15% HTML). Страница практики почти удваивается (HTML ×1.96, DOM +81%) — цена размещения 30 новых статей в одном документе; при будущем релизе это аргумент за посекционный состав или отдельное решение по объёму страницы. Изображений и отсутствующих активов нет; блокирующий JS в head — 1 в обеих версиях (загрузка темы, не регрессия кандидата). Новый актив кандидата — только `js/lcl-wm-calculator.js` (4.4 КБ).

Результаты Lighthouse (медианы 3 прогонов, score / LCP / CLS):

| Страница и форм-фактор | main | Кандидат | Итог |
|---|---:|---:|---|
| `scm-reading-practice` mobile | 74 / 2.56 с / 0.44 | 79 / 3.98 с / 0 | LCP хуже (страница вдвое тяжелее), CLS исправлен 0.44 → 0 |
| `scm-reading-practice` desktop | 100 / 0.50 с / 0 | 99 / 0.71 с / 0 | практически паритет |
| `scm-encyclopedia` mobile | 100 / 1.56 с / 0 | 100 / 1.51 с / 0 | паритет |
| `scm-encyclopedia` desktop | 100 / 0.34 с / 0 | 100 / 0.35 с / 0 | паритет |

TBT у всех медиан — 0 мс. Единичные выбросы прогонов зафиксированы в JSON замера; выводы делаются по медианам. Кандидат энциклопедии производительности не вредит; цена кандидата страницы практики — мобильный LCP, что усиливает аргумент за посекционный состав при будущем решении о релизе.

## Обзор правок уже опубликованных статей (2026-12-14)

Пословное сравнение шести изменённых статей `scm-reading-practice.html` с `main`: все правки — только добавления перекрёстных ссылок на новые секции, удалённого или переписанного опубликованного текста нет. `five-directions`: +181 слово (списки ссылок на новые материалы направлений); `packaging-tradeoff`: +22 (ссылка на позицию каталога № 91 с оговоркой о неизученном полном тексте); `contract-control` +6, `supply-finance` +8, `responsible-purchasing` +6, `customs-import` +8 — по одной ссылке. Риск для опубликованного содержания — минимальный; при посекционном релизе эти добавления уходят вместе со своими новыми секциями, без них ссылки повиснут, что учитывается в графе зависимостей.

## Разбор различия аналитики (только чтение, 2026-12-14)

- В `main`: 70 HTML-страниц; оба скрипта (`analytics-consent.js` + `visitor-events.js`) подключены на 50 контентных страницах; без скриптов — 20 служебных (404, admin, login, cabinet, kontur-360, страницы Search Console, верификационные файлы Яндекса/Google/Zen и др.). Частичных подключений нет.
- Локальное дерево по числу скриптов **не отличается от `main` ни на одной странице** — расхождение создаёт только локальная правка теста `test_semantic_content.py`, которая запрещает оба скрипта на пяти страницах-ответах (`inventory-turnover-calculator`, `safety-stock-calculator`, `reorder-point-calculator`, `scm-problems`, `career`), хотя все пять имеют по 2 скрипта и в `main`, и локально.
- Вывод: это зафиксированное, но не реализованное намерение ужесточить приватность страниц-ответов, а не регрессия кандидата. Включать/отключать события самостоятельно нельзя; вопрос политики приватности — за владельцем. Read-only превью GA4 от 2026-12-14 (`read_confirmed=true`, формы/поиск/исходящие отключены) относится к настройкам потока GA4 и этого различия не снимает.

## Следующие шаги без участия владельца

1. Очередь книг: форматы вторых EAN № 56 (9780749496869), № 97 (9781789668230), № 141 (9781789663983) — перепроверять по открытым данным при появлении независимых подтверждений; расхождение даты/объёма № 57 (издатель против Walmart) — перепроверить ближе к марту 2027. Сверка 2026-12-14: № 101 и № 107 разрешены полностью, печатные ISBN № 56/97/141 подтверждены, даты изданий № 82/88/114 не изменились (см. `audit/КНИГИ-И-ТЕМЫ-ПОРЯДОК-РАБОТЫ.md`, п. 13).
2. Замер Lighthouse mobile/desktop выполнен 2026-12-14 (см. раздел замера и `SCM-NEWS-КАНДИДАТ-ЗАМЕР-LIGHTHOUSE.json`); при изменении состава кандидата замер повторяется той же командой.

## Что требует владельца (здесь не выполняется)

Согласование состава кандидата, PR, слияние, проверка production, любые отправки в каналы, восстановление редакционного учёта из корзины, решения по удалениям hh-skills и по `update_news.yml`.
