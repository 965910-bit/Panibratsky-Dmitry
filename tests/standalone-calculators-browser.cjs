'use strict';
// Optional real-browser regression; the existing Chrome/Playwright gate is unchanged.
// CHROME_PATH=/path/to/chromium node --test tests/standalone-calculators-browser.cjs
const { test } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright-core');
const root = path.resolve(__dirname, '..');
const chrome = process.env.CHROME_PATH;
if (!chrome) throw new Error('Set CHROME_PATH to an installed Chrome/Chromium');
const compact = text => text.replace(/\s/g, '');

test('standalone calculators reject invalid entries and update without network writes', async () => {
  const server = http.createServer((req, res) => {
    const file = path.resolve(root, '.' + new URL(req.url, 'http://local').pathname);
    if (!file.startsWith(root + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
      res.writeHead(404); return res.end();
    }
    res.writeHead(200, {'Content-Type': file.endsWith('.html') ? 'text/html; charset=utf-8' : 'text/javascript'});
    fs.createReadStream(file).pipe(res);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  let browser, noJsBrowser;
  try {
    browser = await chromium.launch({executablePath: chrome, headless: true,
      args: ['--no-sandbox', '--disable-dev-shm-usage', ...JSON.parse(process.env.BROWSER_ARGS || '[]')]});
    for (const width of [320, 1280]) {
      const context = await browser.newContext({viewport:{width,height:850},serviceWorkers:'block'});
      const page = await context.newPage();
      const blocked = [], writes = [];
      await page.route('**/*', route => {
        if (!route.request().url().startsWith(base + '/')) {
          blocked.push(route.request().url());
          return route.abort();
        }
        if (route.request().method() !== 'GET') writes.push(route.request().method());
        return route.continue();
      });
      await page.goto(base + '/rop-calculator.html');
      assert.equal(await page.getByRole('heading', {name: 'Пример: спрос 25 единиц в день'}).isVisible(), true);
      assert.equal(await page.locator('main a[href="reorder-point-calculator.html"]').isVisible(), true);
      assert.equal(compact(await page.locator('#ss').innerText()), '27шт.');
      assert.equal(compact(await page.locator('#rop').innerText()), '202шт.');
      assert.equal(compact(await page.locator('#ltDemand').innerText()), '175шт.');
      for (const value of ['0', '1.5', '']) {
        await page.locator('#lead').fill(value);
        assert.equal(await page.locator('#lead').getAttribute('aria-invalid'), 'true');
        assert.equal(await page.locator('#rop').innerText(), '—');
        assert.equal(await page.locator('#calc-error').isVisible(), true);
      }
      await page.locator('#lead').fill('7');
      assert.equal(await page.locator('#calc-error').isVisible(), false);
      await page.locator('#service').selectOption('2.33');
      assert.equal(compact(await page.locator('#ss').innerText()), '37шт.');
      await page.locator('#demand').fill('1e308');
      assert.match(await page.locator('#calc-error').innerText(), /слишком велик/);
      assert.equal(await page.locator('#rop').innerText(), '—');
      await page.goto(base + '/demurrage-calculator.html');
      assert.equal(await page.getByRole('heading', {name: 'Пример: ожидание шести машин'}).isVisible(), true);
      assert.equal(await page.locator('a[href="scm-network-operations.html#dock-scheduling"]').isVisible(), true);
      assert.equal(compact(await page.locator('#dayCost').innerText()), '37500₽');
      assert.equal(compact(await page.locator('#monthCost').innerText()), '825000₽');
      assert.equal(compact(await page.locator('#yearCost').innerText()), '9900000₽');
      for (const value of ['0', '32', '1.5', '']) {
        await page.locator('#days').fill(value);
        assert.equal(await page.locator('#days').getAttribute('aria-invalid'), 'true');
        assert.equal(await page.locator('#monthCost').innerText(), '—');
      }
      await page.locator('#days').fill('22');
      await page.locator('#trucks').fill('-5');
      assert.equal(await page.locator('#dayCost').innerText(), '—');
      await page.locator('#trucks').fill('6');
      await page.locator('#hours').fill('2.25');
      assert.equal(compact(await page.locator('#dayCost').innerText()), '33750₽');
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      assert.deepEqual(writes, []);
      assert.deepEqual(blocked, []);
      await context.close();
    }
    // A separate browser makes JavaScript-disabled rendering explicit even in
    // Chromium builds where the Playwright context setting is not honoured.
    noJsBrowser = await chromium.launch({executablePath: chrome, headless: true,
      args: ['--no-sandbox', '--disable-dev-shm-usage', '--blink-settings=scriptEnabled=false']});
    const noJs = await noJsBrowser.newContext();
    const page = await noJs.newPage();
    await page.goto(base + '/rop-calculator.html');
    assert.equal(await page.locator('noscript p').isVisible(), true);
    assert.equal(await page.locator('noscript p').innerText(), 'Для расчёта необходим JavaScript.');
    assert.equal(await page.locator('#rop').innerText(), '—');
    assert.equal(await page.getByRole('heading', {name: 'Пример: спрос 25 единиц в день'}).isVisible(), true);
    assert.match(await page.locator('body').innerText(), /202 единицы/);
    await page.goto(base + '/demurrage-calculator.html');
    assert.equal(await page.getByRole('heading', {name: 'Пример: ожидание шести машин'}).isVisible(), true);
    assert.match(await page.locator('body').innerText(), /9 900 000 ₽/);
    await noJs.close();
  } finally {
    if (noJsBrowser) await noJsBrowser.close();
    if (browser) await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
});
