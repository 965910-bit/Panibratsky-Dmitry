'use strict';

// The source marker prevents historical example files from being presented as collected data.
function validateMarketData(data, now = Date.now()) {
  if (!data || data.schema_version !== 1 || data.source !== 'hh.ru API' ||
      !Array.isArray(data.queries) || !data.queries.every(q => typeof q === 'string') || !data.queries.length ||
      typeof data.date_from !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(data.date_from) ||
      !Number.isInteger(data.total_vacancies) || data.total_vacancies < 1 ||
      !Number.isInteger(data.salary_sample_size) || data.salary_sample_size < 0 || data.salary_sample_size > data.total_vacancies ||
      !data.salary_stats || !Array.isArray(data.top_skills) || !data.avg_salary_by_region ||
      typeof data.avg_salary_by_region !== 'object' || Array.isArray(data.avg_salary_by_region)) return null;
  const updated = Date.parse(data.updated_at);
  if (!Number.isFinite(updated) || updated > now + 300000) return null;
  const average = data.salary_stats.avg;
  if (data.salary_sample_size === 0 ? average !== null : !(typeof average === 'number' && Number.isFinite(average) && average > 0)) return null;
  return { data, updated, stale: now - updated > 9 * 24 * 3600000 };
}

function hiringWeeks(count, weeklyRate) {
  if (!Number.isInteger(count) || count < 1 || count > 100000 || !Number.isFinite(weeklyRate) || weeklyRate < 0.01 || weeklyRate > 100000) return null;
  return Math.ceil(count / weeklyRate);
}

async function loadMarketCard(id, path, fetcher = fetch) {
  const target = document.getElementById(id);
  const element = (tag, text, className) => {
    const el = document.createElement(tag);
    el.textContent = text;
    if (className) el.className = className;
    return el;
  };
  try {
    const response = await fetcher(path, { cache: 'no-store' });
    if (!response.ok) throw new Error('unavailable');
    const result = validateMarketData(await response.json());
    if (!result) throw new Error('unverified');
    const { data, updated, stale } = result;
    const number = value => new Intl.NumberFormat('ru-RU').format(value);
    const nodes = [
      element('p', `Обновлено: ${new Date(updated).toLocaleString('ru-RU')} · запросы: ${data.queries.join(', ')}`, 'market-updated'),
      element('p', stale ? 'Данные старше 9 суток — используйте с осторожностью.' : 'Дата обновления указана выше; проверяйте актуальность перед использованием.', stale ? 'market-warning' : 'market-updated'),
      element('p', number(data.total_vacancies), 'market-value'),
      element('p', `уникальных вакансий в выборке с ${data.date_from}`, 'market-label'),
      element('p', data.salary_sample_size ? `${number(data.salary_stats.avg)} ₽` : 'Нет данных', 'market-value'),
      element('p', `средняя нижняя граница зарплаты · наблюдений: ${number(data.salary_sample_size)}`, 'market-label')
    ];
    const regions = Object.entries(data.avg_salary_by_region)
      .filter(([name, value]) => name && typeof value === 'number' && Number.isFinite(value) && value > 0)
      .sort((a, b) => b[1] - a[1]).slice(0, 5);
    if (regions.length) {
      nodes.push(element('h3', 'Регионы · средняя нижняя граница'));
      const list = document.createElement('ul'); list.className = 'market-list';
      for (const [name, value] of regions) {
        const row = document.createElement('li');
        row.append(element('span', name), element('strong', `${number(value)} ₽`));
        list.appendChild(row);
      }
      nodes.push(list);
    }
    if (data.top_skills.length === 0) nodes.push(element('p', 'Краткая выдача API не содержит данных о навыках; вывод о требованиях вакансий сделать нельзя.', 'market-updated'));
    target.replaceChildren(...nodes);
    return true;
  } catch (_) {
    target.replaceChildren(element('p', 'Проверенная выборка пока недоступна. Исторический пример не используется как актуальная статистика.', 'market-warning'));
    return false;
  }
}

function filterRegions(regions, search = '', sort = 'salary') {
  const query = search.trim().toLocaleLowerCase('ru-RU');
  return Object.entries(regions || {})
    .filter(([name, value]) => name.toLocaleLowerCase('ru-RU').includes(query) && typeof value === 'number' && Number.isFinite(value) && value > 0)
    .sort((a, b) => sort === 'name' ? a[0].localeCompare(b[0], 'ru') : b[1] - a[1] || a[0].localeCompare(b[0], 'ru'));
}

function filterTimeline(timeline, updated, days) {
  if (!Array.isArray(timeline)) return [];
  const end = new Date(updated).toISOString().slice(0, 10);
  const start = new Date(Date.parse(end + 'T00:00:00Z') - (days - 1) * 86400000).toISOString().slice(0, 10);
  return timeline.filter(item => item && /^\d{4}-\d{2}-\d{2}$/.test(item.date) && item.date >= start && item.date <= end && Number.isInteger(item.count) && item.count >= 0).sort((a, b) => a.date.localeCompare(b.date));
}

function trendComparison(data, entries, targetDays) {
  if (!Array.isArray(entries) || ![7, 30].includes(targetDays)) return null;
  const now = Date.parse(data.updated_at);
  const tolerance = targetDays === 7 ? 2 : 4;
  const candidates = entries.filter(item => {
    if (!item || !Array.isArray(item.queries) || JSON.stringify(item.queries) !== JSON.stringify(data.queries) ||
        !Number.isInteger(item.total_vacancies) || item.total_vacancies < 1) return false;
    const age = (now - Date.parse(item.updated_at)) / 86400000;
    return Number.isFinite(age) && age >= targetDays - tolerance && age <= targetDays + tolerance;
  }).sort((a, b) => Math.abs((now - Date.parse(a.updated_at)) / 86400000 - targetDays) - Math.abs((now - Date.parse(b.updated_at)) / 86400000 - targetDays));
  if (!candidates.length) return null;
  const base = candidates[0];
  const delta = data.total_vacancies - base.total_vacancies;
  return { delta, percent: delta / base.total_vacancies * 100, updated: base.updated_at, base: base.total_vacancies };
}

function initDashboard() {
  const status = document.getElementById('market-status');
  const content = document.getElementById('dashboard-content');
  const source = document.getElementById('dashboard-source');
  const buttons = [...document.querySelectorAll('[data-sector]')];
  const datasets = {};
  let history = null;
  let selected = 'warehouse';
  const number = value => new Intl.NumberFormat('ru-RU').format(value);
  function el(tag, text, cls) { const node = document.createElement(tag); if (text != null) node.textContent = text; if (cls) node.className = cls; return node; }
  function add(parent, tag, text, cls) { const child = el(tag, text, cls); parent.appendChild(child); return child; }
  function kpi(parent, label, value, note) { const card = add(parent, 'div', null, 'dash-card kpi'); add(card, 'span', label, 'kpi-label'); add(card, 'strong', value, 'kpi-value'); add(card, 'span', note, 'kpi-note'); }
  function barList(target, rows, unit) {
    target.replaceChildren();
    if (!rows.length) { add(target, 'p', 'Нет данных для выбранного фильтра.', 'empty-note'); return; }
    const max = Math.max(...rows.map(row => row[1]), 1);
    const list = add(target, 'ul', null, 'bar-list');
    rows.forEach(([label, value]) => { const row = add(list, 'li', null, 'bar-row'); const top = add(row, 'div', null, 'bar-top'); add(top, 'span', label); add(top, 'strong', number(value) + unit); const track = add(row, 'div', null, 'bar-track'); const fill = add(track, 'div', null, 'bar-fill'); fill.style.width = `${value / max * 100}%`; });
  }
  function render() {
    buttons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.sector === selected)));
    const result = datasets[selected];
    content.replaceChildren();
    if (!result) {
      const empty = add(content, 'div', null, 'empty-state'); add(empty, 'span', '↗'); add(empty, 'h3', 'Данные пока недоступны'); add(empty, 'p', 'Проверенная выборка ещё не опубликована или временно недоступна. Исторический пример не показывается как актуальная статистика.');
      source.textContent = 'Источник: hh.ru API'; return;
    }
    const {data, updated, stale} = result;
    source.textContent = `hh.ru API · обновлено ${new Date(updated).toLocaleString('ru-RU')}`;
    if (stale) source.textContent += ' · старше 9 суток';
    const kpis = add(content, 'div', null, 'dashboard-kpis');
    kpi(kpis, 'Уникальных вакансий', number(data.total_vacancies), `в выборке с ${data.date_from}`);
    kpi(kpis, 'Средняя нижняя граница', data.salary_sample_size ? `${number(data.salary_stats.avg)} ₽` : 'Нет данных', 'в месяц, в рублях');
    kpi(kpis, 'Зарплатная выборка', number(data.salary_sample_size), `${number(Math.round(data.salary_sample_size / data.total_vacancies * 100))}% от вакансий`);
    kpi(kpis, 'Города и регионы', number(filterRegions(data.avg_salary_by_region).length), 'по доступным данным');
    const trends = add(content, 'section', null, 'dash-card trend-card');
    const trendHead = add(trends, 'div', null, 'dash-card-head'); const trendTitle = add(trendHead, 'div');
    add(trendTitle, 'span', 'ИЗМЕНЕНИЕ ВЫБОРКИ', 'control-caption'); add(trendTitle, 'h3', 'Динамика к прошлым снимкам');
    add(trendTitle, 'p', 'Сравнение количества вакансий в скользящей 30-дневной выборке, а не полного рынка.', 'subtle');
    const trendGrid = add(trends, 'div', null, 'trend-grid');
    const series = history && history.schema_version === 1 && history.source === 'hh.ru API' && history.series && history.series[selected];
    [[7, 'К прошлой неделе'], [30, 'Примерно к прошлому месяцу']].forEach(([days, label]) => {
      const block = add(trendGrid, 'div', null, 'trend-item'); add(block, 'span', label, 'kpi-label');
      const comparison = trendComparison(data, series, days);
      if (!comparison) { add(block, 'strong', 'Пока нет сравнения', 'trend-empty'); add(block, 'span', 'Нужен сопоставимый прошлый снимок.', 'kpi-note'); return; }
      const direction = comparison.delta > 0 ? '↑' : comparison.delta < 0 ? '↓' : '→';
      const delta = `${comparison.delta > 0 ? '+' : ''}${number(comparison.delta)}`;
      const percent = `${comparison.percent > 0 ? '+' : ''}${comparison.percent.toLocaleString('ru-RU', {maximumFractionDigits: 1})}%`;
      add(block, 'strong', `${direction} ${delta} · ${percent}`, comparison.delta < 0 ? 'trend-value trend-down' : 'trend-value');
      add(block, 'span', `Было ${number(comparison.base)} · снимок ${new Date(comparison.updated).toLocaleDateString('ru-RU')}`, 'kpi-note');
    });
    const layout = add(content, 'div', null, 'dash-layout');
    const regions = add(layout, 'section', null, 'dash-card'); const reghead = add(regions, 'div', null, 'dash-card-head'); const regtitle = add(reghead, 'div'); add(regtitle, 'span', 'ГЕОГРАФИЯ', 'control-caption'); add(regtitle, 'h3', 'Зарплаты по городам и регионам'); add(regtitle, 'p', 'Средняя нижняя граница · ₽ в месяц', 'subtle');
    const controls = add(regions, 'div', null, 'dash-controls');
    const searchLabel = add(controls, 'label', 'Поиск города или региона'); const search = add(searchLabel, 'input'); search.type = 'search'; search.placeholder = 'Например, Москва';
    const sortLabel = add(controls, 'label', 'Сортировка'); const sort = add(sortLabel, 'select'); [['salary', 'По зарплате ↓'], ['name', 'По названию А–Я']].forEach(([value, label]) => { const o = add(sort, 'option', label); o.value = value; });
    const regionRows = add(regions, 'div'); const regionCount = add(regions, 'p', null, 'dashboard-detail');
    const more = add(regions, 'button', 'Показать все регионы', 'show-more'); more.type = 'button';
    let showAll = false;
    function drawRegions() { const rows = filterRegions(data.avg_salary_by_region, search.value, sort.value); barList(regionRows, showAll ? rows : rows.slice(0, 12), ' ₽'); regionCount.textContent = `Городов и регионов: ${number(rows.length)}. Размер зарплатной выборки по каждой территории не указан; сравнивайте осторожно.`; more.hidden = rows.length <= 12; more.textContent = showAll ? 'Свернуть список' : `Показать все города и регионы (${number(rows.length)})`; }
    search.addEventListener('input', () => { showAll = false; drawRegions(); }); sort.addEventListener('change', drawRegions); more.addEventListener('click', () => { showAll = !showAll; drawRegions(); }); drawRegions();
    const right = add(layout, 'div', null, 'dash-stack');
    const timelineCard = add(right, 'section', null, 'dash-card'); const title = add(timelineCard, 'div', null, 'dash-card-head'); const text = add(title, 'div'); add(text, 'span', 'ДИНАМИКА ВЫБОРКИ', 'control-caption'); add(text, 'h3', 'Публикации по дням'); add(text, 'p', 'Дата публикации вакансий внутри выборки', 'subtle');
    const periodControls = add(timelineCard, 'div', null, 'dash-controls'); const periodLabel = add(periodControls, 'label', 'Период до даты обновления'); const period = add(periodLabel, 'select'); [['7', 'Последние 7 дней'], ['14', 'Последние 14 дней'], ['30', 'Последние 30 дней']].forEach(([value, label]) => { const o = add(period, 'option', label); o.value = value; }); period.value = '30';
    const timelineTarget = add(timelineCard, 'div');
    function drawTimeline() { timelineTarget.replaceChildren(); const observed = filterTimeline(data.timeline, updated, Number(period.value)); if (!observed.length) { add(timelineTarget, 'p', 'Данные по датам недоступны для выбранного периода.', 'empty-note'); return; } const counts = new Map(observed.map(item => [item.date, item.count])); const end = Date.parse(new Date(updated).toISOString().slice(0, 10) + 'T00:00:00Z'); const rows = Array.from({length: Number(period.value)}, (_, i) => { const date = new Date(end - (Number(period.value) - i - 1) * 86400000).toISOString().slice(0, 10); return {date, count: counts.get(date) || 0}; }); const chart = add(timelineTarget, 'div', null, 'chart'); chart.setAttribute('aria-hidden', 'true'); const max = Math.max(...rows.map(r => r.count), 1); rows.forEach(item => { const bar = add(chart, 'div', null, 'chart-bar'); bar.style.height = `${Math.max(item.count / max * 100, 1)}%`; bar.title = `${item.date}: ${number(item.count)}`; }); const caption = add(timelineTarget, 'div', null, 'chart-caption'); add(caption, 'span', rows[0].date); add(caption, 'span', rows[rows.length - 1].date); const details = add(timelineTarget, 'details', null, 'dashboard-detail'); add(details, 'summary', 'Показать данные по дням'); const list = add(details, 'ul', null, 'bar-list'); rows.forEach(item => { const row = add(list, 'li', null, 'bar-top'); add(row, 'span', item.date); add(row, 'strong', number(item.count)); }); add(timelineTarget, 'p', `В показанном периоде: ${number(rows.reduce((sum, row) => sum + row.count, 0))} вакансий из выборки. Фильтр периода не меняет другие показатели.`, 'dashboard-detail'); }
    period.addEventListener('change', drawTimeline); drawTimeline();
    const exp = add(right, 'section', null, 'dash-card experience-list'); add(exp, 'span', 'ПРОФИЛЬ ВАКАНСИЙ', 'control-caption'); add(exp, 'h3', 'Требуемый опыт'); add(exp, 'p', 'Количество вакансий, где категория доступна', 'subtle');
    const expData = data.experience_distribution || {}; const expRows = [['Без опыта', expData.no_experience], ['1–3 года', expData.between_1_and_3], ['3–6 лет', expData.between_3_and_6], ['Более 6 лет', expData.more_than_6]].filter(([, value]) => Number.isInteger(value) && value > 0); barList(add(exp, 'div'), expRows, '');
    add(content, 'p', `Поисковые запросы: ${data.queries.join(', ')}. Выборки направлений могут пересекаться; их нельзя складывать. Поиск меняет только список городов и регионов.`, 'dashboard-detail');
  }
  buttons.forEach(button => button.addEventListener('click', () => { selected = button.dataset.sector; render(); }));
  Promise.all([['warehouse', 'data/hh_warehouse.json'], ['transport', 'data/hh_transport.json'], ['history', 'data/hh_history.json']].map(async ([key, path]) => {
    try { const response = await fetch(path, { cache: 'no-store' }); if (!response.ok) throw Error('unavailable'); const data = await response.json(); if (key === 'history') history = data; else datasets[key] = validateMarketData(data); } catch (_) { if (key !== 'history') datasets[key] = null; }
  })).then(() => { const count = Object.values(datasets).filter(Boolean).length; status.textContent = count === 2 ? 'Выборки загружены. Показатели не описывают весь рынок.' : count === 1 ? 'Доступна одна выборка; другая временно недоступна.' : 'Проверенные данные ещё не опубликованы или временно недоступны.'; if (!datasets[selected] && datasets.transport) selected = 'transport'; render(); });
}

if (typeof module !== 'undefined' && module.exports) module.exports = { validateMarketData, hiringWeeks, loadMarketCard, filterRegions, filterTimeline, trendComparison };
if (typeof document !== 'undefined') {
  initDashboard();
  const form = document.getElementById('hiring-form');
  form.addEventListener('submit', event => {
    event.preventDefault();
    const weeks = hiringWeeks(Number(document.getElementById('hiring-count').value), Number(document.getElementById('hiring-rate').value));
    document.getElementById('hiring-result').textContent = weeks === null ? 'Введите целое количество людей и положительную скорость найма.' :
      `Оценка сценария (недель): ${new Intl.NumberFormat('ru-RU').format(weeks)} при сохранении указанной скорости. Реальный срок может отличаться.`;
  });
}
