'use strict';
// Local-only Prompt Hub regression. Third-party requests are blocked, including analytics.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright-core');

const root = path.resolve(__dirname, '..');
const chrome = process.env.CHROME_PATH;
if (!chrome) throw new Error('Set CHROME_PATH to an installed Chrome/Chromium');
const allowed = new Set([
  'prompts.html', 'data/prompts.json',
  'css/executive-pages.css', 'css/portfolio-menu.css', 'css/vendor/font-awesome-6.4.0/css/all.min.css',
  'js/executive-theme.js', 'js/executive-pages.js', 'js/portfolio-menu.js',
  // These may be present in the published version. They are served locally;
  // all third-party requests they could make are blocked by the browser route.
  'js/analytics-consent.js', 'js/visitor-events.js'
]);
const types = { '.html':'text/html; charset=utf-8', '.json':'application/json; charset=utf-8',
  '.js':'text/javascript; charset=utf-8', '.css':'text/css; charset=utf-8' };

test('Prompt Hub works without JavaScript and recovers a failed catalogue load', async () => {
  let catalogueOnline = true, catalogueRequests = 0;
  const server = http.createServer((req, res) => {
    const url = new URL(req.url, 'http://local');
    const name = url.pathname.slice(1);
    if (!allowed.has(name)) { res.writeHead(404); res.end(); return; }
    if (name === 'data/prompts.json') {
      catalogueRequests++;
      if (!catalogueOnline) { res.writeHead(503); res.end(); return; }
    }
    res.writeHead(200, { 'Content-Type': types[path.extname(name)] });
    fs.createReadStream(path.join(root, name)).pipe(res);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  let browser;
  try {
    browser = await chromium.launch({ executablePath: chrome, headless: true,
      args: ['--no-sandbox', '--disable-dev-shm-usage', ...JSON.parse(process.env.BROWSER_ARGS || '[]')] });
    for (const width of [320, 768, 1440]) {
      const context = await browser.newContext({ viewport:{width, height:850}, javaScriptEnabled:false, serviceWorkers:'block' });
      try {
        const page = await context.newPage();
        await page.route('**/*', route => route.request().url().startsWith(base + '/') ? route.continue() : route.abort());
        const before = catalogueRequests;
        await page.goto(base + '/prompts.html', {waitUntil:'load'});
        assert.equal(await page.locator('.prompt-example').count(), 5);
        for (const example of await page.locator('.prompt-example').all()) {
          await example.scrollIntoViewIfNeeded();
          assert.equal(await example.locator('blockquote').isVisible(), true);
          assert.ok((await example.locator('blockquote').innerText()).length > 100);
        }
        assert.equal(await page.locator('noscript').count(), 1);
        assert.match(await page.locator('.prompt-examples-intro').first().innerText(), /20 × 7 \+ 60 = 200/);
        assert.equal(catalogueRequests, before, 'no catalogue request is needed for static examples');
        const size = await page.evaluate(() => ({page:document.documentElement.scrollWidth, viewport:document.documentElement.clientWidth}));
        assert.ok(size.page <= size.viewport + 1, `page overflows at ${width}px: ${JSON.stringify(size)}`);
      } finally { await context.close(); }
    }

    catalogueOnline = false;
    const context = await browser.newContext({ viewport:{width:375, height:850}, serviceWorkers:'block' });
    try {
      const page = await context.newPage();
      const pageErrors = [];
      page.on('pageerror', error => pageErrors.push(error.message));
      // Isolate the explicit retry path from the native viewport observer:
      // scrolling the search field must not launch a second automatic retry.
      await page.addInitScript(() => { window.IntersectionObserver = class { observe() {} disconnect() {} }; });
      await page.route('**/*', route => route.request().url().startsWith(base + '/') ? route.continue() : route.abort());
      await page.goto(base + '/prompts.html', {waitUntil:'load'});
      const search = page.locator('#promptSearch');
      await search.fill('клиентский путь');
      await page.getByText('Не удалось загрузить каталог.', {exact:false}).waitFor();
      assert.equal(await page.locator('#promptRetry').isVisible(), true);
      assert.equal(await page.locator('#promptTbody tr').count(), 30, 'static preview is retained after failure');
      catalogueOnline = true;
      await page.locator('#promptRetry').click();
      await page.locator('#prompt-6').waitFor();
      assert.equal(await page.locator('#promptRetry').isHidden(), true);
      assert.ok(catalogueRequests >= 2);
      await page.locator('#prompt-6 .prompt-open').click();
      assert.equal(await page.locator('#promptModal').getAttribute('aria-hidden'), 'false');
      assert.match(await page.locator('#promptModalContent').innerText(), /Клиентский путь/i);
      await page.keyboard.press('Escape');
      assert.equal(await page.locator('#promptModal').getAttribute('aria-hidden'), 'true');
      assert.equal(await page.locator('#prompt-6 .prompt-open').evaluate(node => node === document.activeElement), true);
      await search.fill('точка заказа и позиция запаса');
      await page.locator('#prompt-661').waitFor();
      await page.locator('#prompt-661 .prompt-open').click();
      assert.match(await page.locator('#promptModalContent').innerText(), /Порог не определяет размер заказа/);
      await page.keyboard.press('Escape');
      assert.equal(await page.locator('#prompt-661 .prompt-open').evaluate(node => node === document.activeElement), true);
      await search.fill('3035');
      await page.locator('#prompt-3035').waitFor();
      await search.fill('ABC XYZ');
      await page.locator('#prompt-2').waitFor();
      assert.deepEqual(pageErrors, []);
    } finally { await context.close(); }

    // Exercise the native lazy-loading observer independently of the retry test.
    const lazyContext = await browser.newContext({viewport:{width:375, height:850}, serviceWorkers:'block'});
    try {
      const page = await lazyContext.newPage();
      await page.route('**/*', route => route.request().url().startsWith(base + '/') ? route.continue() : route.abort());
      await page.goto(base + '/prompts.html', {waitUntil:'load'});
      await page.locator('.prompt-table-wrap').scrollIntoViewIfNeeded();
      await page.getByText('Показано: 30 из 3035', {exact:true}).waitFor();
      assert.equal(await page.locator('#promptMore').isVisible(), true);
    } finally { await lazyContext.close(); }
  } finally {
    if (browser) await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
});
