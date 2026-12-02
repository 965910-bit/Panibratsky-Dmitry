'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright-core');
const root = path.resolve(__dirname, '..');
const chrome = process.env.CHROME_PATH;
if (!chrome) throw new Error('Set CHROME_PATH to installed Chromium');
const sample = {
  schema_version: 1, source: 'hh.ru API', queries: ['склад'], date_from: '2026-11-01',
  total_vacancies: 10, salary_sample_size: 5, salary_stats: { avg: 90000 }, top_skills: [],
  avg_salary_by_region: { 'Москва': 90000, 'Сургут': 120000 },
  experience_distribution: { no_experience: 2, between_1_and_3: 3 },
  timeline: [{date:'2026-11-10',count:3},{date:'2026-11-16',count:2}], updated_at: '2026-11-16T12:00:00Z'
};
test('dashboard filters, missing data and mobile layout', async () => {
  const browser = await chromium.launch({executablePath: chrome, headless: true, args: ['--no-sandbox','--disable-dev-shm-usage',...JSON.parse(process.env.BROWSER_ARGS || '[]')]});
  const page = await browser.newPage({viewport:{width:390,height:844}});
  const errors = []; page.on('pageerror', error => errors.push(error.message));
  try {
    await page.route('**/*', async route => {
      const url = new URL(route.request().url());
      if (url.hostname !== 'scm-news.ru') return route.abort();
      if (url.pathname === '/data/hh_history.json') return route.fulfill({json:{schema_version:1, source:'hh.ru API', series:{warehouse:[{updated_at:'2026-11-09T12:00:00Z',queries:['склад'],total_vacancies:5}]}}});
      if (url.pathname === '/data/hh_warehouse.json') return route.fulfill({json:sample});
      if (url.pathname === '/data/hh_transport.json') return route.fulfill({json:{current:sample}});
      const file = path.resolve(root, '.' + url.pathname);
      if (!file.startsWith(root + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return route.fulfill({status:404});
      const type = file.endsWith('.html')?'text/html; charset=utf-8':file.endsWith('.js')?'application/javascript':file.endsWith('.css')?'text/css':'application/octet-stream';
      return route.fulfill({contentType:type, body:fs.readFileSync(file)});
    });
    await page.goto('https://scm-news.ru/analytics.html');
    await page.getByText('Доступна одна выборка', {exact:false}).waitFor();
    assert.equal(await page.locator('.kpi-value').first().textContent(), '10');
    assert.match(await page.locator('.trend-item').first().textContent(), /\+5/);
    assert.match(await page.locator('.trend-item').nth(1).textContent(), /Пока нет сравнения/);
    assert.equal(await page.getByRole('heading', {name: 'Требуемый опыт'}).isVisible(), true);
    assert.equal(await page.locator('.chart-bar').count(), 30);
    const regionCard = page.locator('.dash-layout > section');
    const search = page.getByPlaceholder('Например, Москва');
    await search.fill('сург');
    assert.equal(await regionCard.locator('.bar-list .bar-row').first().locator('.bar-top span').textContent(), 'Сургут');
    assert.equal(await regionCard.locator('.bar-list .bar-row').count(), 1);
    await search.fill('');
    await page.getByLabel('Сортировка').selectOption('name');
    assert.equal(await regionCard.locator('.bar-list .bar-row').first().locator('.bar-top span').textContent(), 'Москва');
    await page.getByLabel('Период до даты обновления').selectOption('7');
    assert.match(await page.locator('.dashboard-detail').allTextContents().then(x=>x.join(' ')), /5 вакансий/);
    await page.locator('[data-sector="transport"]').click();
    assert.equal(await page.getByText('Данные пока недоступны').isVisible(), true);
    await page.locator('[data-sector="warehouse"]').click();
    assert.equal(await page.locator('[data-sector="warehouse"]').getAttribute('aria-pressed'), 'true');
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true, 'no horizontal overflow');
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
});
