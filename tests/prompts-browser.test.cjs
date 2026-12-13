'use strict';
// Local-only browser regressions. Third-party requests, including analytics, are blocked.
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
  'prompts.html', 'business-plan.html', 'data/prompts.json',
  'css/executive-pages.css', 'css/portfolio-menu.css', 'css/vendor/font-awesome-6.4.0/css/all.min.css',
  'js/executive-theme.js', 'js/executive-pages.js', 'js/portfolio-menu.js',
  'js/analytics-consent.js', 'js/visitor-events.js'
]);
const types = { '.html':'text/html; charset=utf-8', '.json':'application/json; charset=utf-8',
  '.js':'text/javascript; charset=utf-8', '.css':'text/css; charset=utf-8' };

async function localServer() {
  let catalogueOnline = true, catalogueRequests = 0;
  const server = http.createServer((req, res) => {
    const name = new URL(req.url, 'http://local').pathname.slice(1);
    if (!allowed.has(name)) { res.writeHead(404); res.end(); return; }
    if (name === 'data/prompts.json') {
      catalogueRequests++;
      if (!catalogueOnline) { res.writeHead(503); res.end(); return; }
    }
    res.writeHead(200, { 'Content-Type': types[path.extname(name)] });
    fs.createReadStream(path.join(root, name)).pipe(res);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  return {
    base:`http://127.0.0.1:${server.address().port}`,
    setOnline:value=>{catalogueOnline=value;}, requests:()=>catalogueRequests,
    close:()=>new Promise(resolve => server.close(resolve))
  };
}
async function restrict(page, base) {
  await page.route('**/*', route => route.request().url().startsWith(base + '/') ? route.continue() : route.abort());
}
async function noOverflow(page, width) {
  const size = await page.evaluate(() => ({page:document.documentElement.scrollWidth, viewport:document.documentElement.clientWidth}));
  assert.ok(size.page <= size.viewport + 1, `page overflows at ${width}px: ${JSON.stringify(size)}`);
}
const browserOptions = {executablePath:chrome, headless:true,
  args:['--no-sandbox', '--disable-dev-shm-usage', ...JSON.parse(process.env.BROWSER_ARGS || '[]')]};

test('Prompt Hub: no-JS examples, offline retry, opt-in archive, copying and accessible dialog', async () => {
  const server = await localServer();
  const {base} = server;
  let browser;
  try {
    browser = await chromium.launch(browserOptions);
    for (const width of [320, 768, 1440]) {
      const context = await browser.newContext({viewport:{width,height:850}, javaScriptEnabled:false, serviceWorkers:'block'});
      try {
        const page = await context.newPage(); await restrict(page, base);
        const before = server.requests();
        await page.goto(base + '/prompts.html', {waitUntil:'load'});
        assert.equal(await page.locator('.prompt-example').count(), 5);
        for (const example of await page.locator('.prompt-example').all()) {
          await example.scrollIntoViewIfNeeded();
          assert.equal(await example.locator('blockquote').isVisible(), true);
          assert.ok((await example.locator('blockquote').innerText()).length > 100);
        }
        assert.match(await page.locator('.prompt-examples-intro').first().innerText(), /20 × 7 \+ 60 = 200/);
        assert.match(await page.locator('.prompt-examples').innerText(), /109,5 единицы/);
        assert.match(await page.locator('.prompt-guidance').innerText(), /2933 записи.*черновые заготовки/s);
        assert.equal(await page.locator('noscript').count(), 1);
        assert.equal(server.requests(), before, 'reading static examples must not request the catalogue');
        await noOverflow(page, width);
      } finally { await context.close(); }
    }

    server.setOnline(false);
    const context = await browser.newContext({viewport:{width:375,height:850}, serviceWorkers:'block'});
    try {
      const page = await context.newPage(), pageErrors = [];
      page.on('pageerror', error => pageErrors.push(error.message));
      await page.addInitScript(() => {
        window.IntersectionObserver = class { observe() {} disconnect() {} };
        Object.defineProperty(navigator, 'clipboard', {configurable:true, value:{writeText:async value => {window.__copiedPrompt=value;}}});
      });
      await restrict(page, base);
      await page.goto(base + '/prompts.html', {waitUntil:'load'});
      const search = page.locator('#promptSearch');
      await search.fill('клиентский путь');
      await page.getByText('Не удалось загрузить каталог.', {exact:false}).waitFor();
      assert.equal(await page.locator('#promptRetry').isVisible(), true);
      assert.equal(await page.locator('#promptTbody tr').count(), 30, 'reviewed static preview remains on failure');
      assert.equal(await page.locator('#prompt-6').count(), 0);
      server.setOnline(true);
      await page.locator('#promptRetry').click();
      await page.locator('#prompt-52').waitFor();
      assert.equal(await page.locator('#promptRetry').isHidden(), true);
      assert.ok(server.requests() >= 2);
      assert.equal(await page.locator('.analytics-choice').isVisible(), true, 'the test starts without an analytics choice');
      assert.equal(await page.evaluate(() => localStorage.getItem('scm_analytics_choice_v2')), null);
      await page.locator('#prompt-52 .prompt-open').click();
      const modal = page.locator('#promptModal');
      assert.equal(await modal.getAttribute('aria-hidden'), 'false');
      assert.match(await modal.innerText(), /Проработанный сценарий/);
      assert.equal(await page.locator('#promptModalClose').evaluate(node => node === document.activeElement), true);
      await page.keyboard.press('Shift+Tab');
      assert.equal(await page.locator('.prompt-modal-copy').evaluate(node => node === document.activeElement), true);
      await page.keyboard.press('Tab');
      assert.equal(await page.locator('#promptModalClose').evaluate(node => node === document.activeElement), true);
      await page.locator('.prompt-modal-copy').click();
      const expected = JSON.parse(fs.readFileSync(path.join(root,'data/prompts.json'),'utf8')).find(p => p.id === 52).template;
      assert.equal(await page.evaluate(() => window.__copiedPrompt), expected);
      assert.match(await page.locator('#promptCopyStatus').innerText(), /Скопировано/);
      await noOverflow(page, 375);
      await page.keyboard.press('Escape');
      assert.equal(await modal.getAttribute('aria-hidden'), 'true');
      assert.equal(await page.locator('#prompt-52 .prompt-open').evaluate(node => node === document.activeElement), true);
      assert.equal(await page.locator('.analytics-choice').isVisible(), true, 'opening the dialog must not dismiss the consent choice');
      assert.equal(await page.evaluate(() => localStorage.getItem('scm_analytics_choice_v2')), null, 'opening the dialog must not change consent');

      await page.locator('#filterQuality').selectOption('draft');
      assert.equal(await page.locator('#filterRole').isDisabled(), true);
      await page.locator('#prompt-6').waitFor();
      assert.match(await page.locator('#prompt-6').innerText(), /Черновик/);
      await page.locator('#prompt-6 .prompt-open').click();
      assert.match(await modal.innerText(), /Архивная заготовка, не проработана/);
      await modal.getByRole('button', {name:'Клиентский путь заказа: обещание и исполнение'}).click();
      assert.match(await modal.innerText(), /Проработанный сценарий/);
      await page.keyboard.press('Escape');
      assert.equal(await page.locator('#prompt-6 .prompt-open').evaluate(node => node === document.activeElement), true);

      await page.locator('#filterQuality').selectOption('reviewed');
      assert.equal(await page.locator('#filterRole').isDisabled(), false);
      await search.fill('точка заказа и позиция запаса');
      await page.locator('#prompt-661').waitFor();
      await page.locator('#prompt-661 .prompt-open').click();
      assert.match(await modal.innerText(), /Порог не определяет размер заказа/);
      await page.keyboard.press('Escape');
      await search.fill('EOQ');
      await page.locator('#prompt-118').waitFor();
      await page.locator('#prompt-118 .prompt-open').click();
      assert.match(await modal.innerText(), /D > 0, S > 0 и H > 0/);
      await page.keyboard.press('Escape');
      assert.deepEqual(pageErrors, []);
    } finally { await context.close(); }

    // A broken direct link to an archived ID should reopen automatically after retry.
    server.setOnline(false);
    const hashContext = await browser.newContext({viewport:{width:320,height:800}, serviceWorkers:'block'});
    try {
      const page = await hashContext.newPage();
      await page.addInitScript(() => { window.IntersectionObserver = class { observe() {} disconnect() {} }; });
      await restrict(page, base);
      await page.goto(base + '/prompts.html#prompt-3035', {waitUntil:'load'});
      await page.locator('#promptRetry').waitFor({state:'visible'});
      server.setOnline(true); await page.locator('#promptRetry').click();
      await page.locator('#promptModal[aria-hidden="false"]').waitFor();
      assert.match(await page.locator('#promptModalContent').innerText(), /Архивная заготовка, не проработана/);
      assert.match(await page.locator('#promptModalContent').innerText(), /3035/);
      await noOverflow(page, 320);
      await page.keyboard.press('Escape');
      assert.equal(await page.locator('#promptSearch').evaluate(node => node === document.activeElement), true);
    } finally { await hashContext.close(); }

    // Exercise the native lazy-loading observer separately from the failure path.
    const lazyContext = await browser.newContext({viewport:{width:375,height:850}, serviceWorkers:'block'});
    try {
      const page = await lazyContext.newPage(); await restrict(page, base);
      await page.goto(base + '/prompts.html', {waitUntil:'load'});
      await page.getByRole('link', {name:'Найти сценарий ↓'}).click();
      assert.equal(new URL(page.url()).hash, '#prompt-catalog');
      await page.locator('.prompt-table-wrap').scrollIntoViewIfNeeded();
      await page.getByText('Показано: 30 из 102', {exact:true}).waitFor();
      assert.equal(await page.locator('#promptMore').isVisible(), true);
      await page.locator('#promptMore').click();
      assert.equal(await page.locator('#promptCount').innerText(), 'Показано: 60 из 102');
    } finally { await lazyContext.close(); }
  } finally {
    if (browser) await browser.close();
    await server.close();
  }
});

test('public business concept is readable on mobile and without JS, and separates facts from hypotheses', async () => {
  const server = await localServer();
  const {base} = server;
  let browser;
  try {
    browser = await chromium.launch(browserOptions);
    for (const width of [320, 375, 768, 1440]) {
      const context = await browser.newContext({viewport:{width,height:850}, javaScriptEnabled:false, serviceWorkers:'block'});
      try {
        const page = await context.newPage(); await restrict(page, base);
        await page.goto(base + '/business-plan.html', {waitUntil:'load'});
        assert.equal(await page.locator('main').count(), 1);
        assert.match(await page.locator('h1').innerText(), /цепями поставок/i);
        assert.match(await page.locator('.concept-notice').innerText(), /не инвестиционное предложение/i);
        assert.match(await page.locator('[aria-labelledby="available-title"]').innerText(), /доступно сейчас/i);
        assert.match(await page.locator('[aria-labelledby="hypotheses-title"]').innerText(), /не запущенные продукты/i);
        assert.equal(await page.locator('[aria-labelledby="hypotheses-title"] .concept-tag').count(), 3);
        assert.equal(await page.locator('[aria-labelledby="available-title"] a[href="prompts.html"]').count(), 1);
        assert.equal(await page.locator('link[rel="canonical"]').getAttribute('href'), 'https://scm-news.ru/business-plan.html');
        const text = await page.locator('main').innerText();
        assert.doesNotMatch(text, /2 500 000 ₽|18 месяцев|50 000\+|Дата генерации документа/);
        await noOverflow(page, width);
      } finally { await context.close(); }
    }
    const context = await browser.newContext({viewport:{width:375,height:850}, serviceWorkers:'block'});
    try {
      const page = await context.newPage(), errors=[];
      page.on('pageerror', error=>errors.push(error.message)); await restrict(page, base);
      await page.goto(base + '/business-plan.html', {waitUntil:'load'});
      await page.emulateMedia({media:'print'});
      assert.equal(await page.locator('.executive-bar').isHidden(), true);
      assert.equal(await page.locator('main h1').isVisible(), true);
      assert.equal(await page.locator('.print-button').isHidden(), true);
      assert.deepEqual(errors, []);
    } finally { await context.close(); }
  } finally {
    if (browser) await browser.close();
    await server.close();
  }
});
