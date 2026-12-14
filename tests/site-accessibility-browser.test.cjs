'use strict';

const {test} = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright-core');

const root = path.resolve(__dirname, '..');
const chrome = process.env.CHROME_PATH;
if (!chrome) throw new Error('Set CHROME_PATH');

const pages = {
  'admin.html': ['#dateFrom', '#dateTo'],
  'scm-platform/audit-registry.html': ['#filterDateFrom', '#filterDateTo', '#filterAuditType', '#filterMinScore'],
  'scm-platform/branches.html': [],
  'scm-platform/dashboard.html': [],
  'scm-platform/kpi-center.html': ['#categoryFilter', '#otd_val_otd'],
  'scm-platform/meeting-protocol.htm': ['#meetingDate', '#meetingTime', '#meetingPlace', '#chairperson', '#secretary', '#attendees', '#agenda'],
  'scm-platform/meetings-list.html': ['#filterDateFrom', '#filterDateTo', '#filterChairperson', '#filterType'],
  'scm-platform/tasks-registry.html': ['#filterDueDate', '#filterStatus', '#filterPriority', '#filterAssignee', '#filterTheme', '#taskText', '#taskAssignee', '#taskDueDate'],
};

async function checkAxe(page, file) {
  const violations = await page.evaluate(async () => {
    const result = await axe.run(document, {
      runOnly: {type: 'rule', values: ['label', 'button-name', 'image-alt']},
      resultTypes: ['violations'],
    });
    return result.violations.map(v => ({rule: v.id, targets: v.nodes.map(n => n.target.join(' '))}));
  });
  assert.deepEqual(violations, [], `${file}: accessible names and image alternatives`);
}

test('audited controls retain accessible names on mobile and desktop without external requests', {timeout: 120000}, async () => {
  const server = http.createServer((req, res) => {
    let requested;
    try { requested = decodeURIComponent(new URL(req.url, 'http://local').pathname); }
    catch { res.writeHead(400); return res.end(); }
    const file = path.resolve(root, '.' + requested);
    if (!file.startsWith(root + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
      res.writeHead(404); return res.end();
    }
    const types = {'.html': 'text/html; charset=utf-8', '.htm': 'text/html; charset=utf-8',
      '.js': 'text/javascript', '.css': 'text/css'};
    res.setHeader('Content-Type', types[path.extname(file)] || 'application/octet-stream');
    fs.createReadStream(file).pipe(res);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  let browser;
  try {
    browser = await chromium.launch({executablePath: chrome, headless: true,
      args: ['--no-sandbox', '--disable-dev-shm-usage', ...JSON.parse(process.env.BROWSER_ARGS || '[]')]});
    for (const width of [390, 1280]) {
      for (const [file, selectors] of Object.entries(pages)) {
        const context = await browser.newContext({viewport: {width, height: 844}, serviceWorkers: 'block'});
        try {
          await context.addInitScript({path: require.resolve('axe-core/axe.min.js')});
          const page = await context.newPage();
          await page.route('**/*', route => route.request().url().startsWith(base + '/') ? route.continue() : route.abort());
          await page.goto(base + '/' + file, {waitUntil: 'domcontentloaded'});

          if (file.endsWith('/kpi-center.html')) {
            await page.waitForSelector('#otd_val_otd');
            const allLabeled = await page.locator('#kpiGrid input').evaluateAll(inputs =>
              inputs.length >= 17 && inputs.every(input => input.labels.length === 1 && input.labels[0].textContent.trim()));
            assert.equal(allLabeled, true, 'dynamically generated KPI fields have associated labels');
            await page.getByLabel('Доставки вовремя, %').fill('95.5');
            await page.locator('.calc-kpi[data-kpi="otd"]').click();
            assert.equal(await page.locator('#result_otd').textContent(), '95.5 %');
            assert.equal(await page.evaluate(() => JSON.parse(localStorage.getItem('kpi_otd_default')).result), 95.5);
          }
          if (file.endsWith('/branches.html')) {
            const name = 'Отдел "А" <img src=x onerror=window.__branchInjected=1>';
            await page.evaluate(name => localStorage.setItem('scm_branches', JSON.stringify([
              {id: 'branch-1', name, type: 'РЦ', parentId: null, order: 0},
            ])), name);
            await page.reload({waitUntil: 'domcontentloaded'});
            assert.equal(await page.getByRole('button', {name: `Редактировать бизнес-единицу: ${name}`}).count(), 1);
            assert.equal(await page.getByRole('button', {name: `Удалить бизнес-единицу: ${name}`}).count(), 1);
            assert.equal(await page.locator('.branch-name img').count(), 0);
            assert.equal(await page.evaluate(() => window.__branchInjected), undefined);
          }
          for (const selector of selectors) {
            const hasLabel = await page.locator(selector).evaluate(el =>
              Array.from(el.labels || []).some(label => label.textContent.trim().length > 0));
            assert.equal(hasLabel, true, `${file} ${selector} has an associated visible label`);
          }
          await checkAxe(page, file);
          if (file.endsWith('/meeting-protocol.htm')) {
            assert.match(await page.locator('meta[name="robots"]').getAttribute('content'), /\bnoindex\b/i);
            await page.locator('.tab[data-type="sop"]').click();
            await checkAxe(page, file + ' (S&OP)');
            for (const selector of ['#salesForecast', '#productionCapacity', '#inventoryManagement', '#financialPlan', '#balancedPlan']) {
              const name = await page.locator(selector).getAttribute('aria-labelledby');
              assert.ok(name && await page.locator('#' + name).count(), `${selector} names its S&OP section`);
            }
          }
        } finally {
          await context.close();
        }
      }
    }
  } finally {
    if (browser) await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
});
