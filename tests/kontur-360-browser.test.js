'use strict';
// Isolated browser checks: no real email, phone calls, analytics, or external requests.
// Run with CHROME_PATH pointing to an installed Chromium and playwright-core/axe-core available.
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
  'index.html', 'kontur-360.html', 'css/kontur-360.css', 'js/executive.js',
  'images/profile-hero.webp', 'images/profile-hero-480.webp', 'images/profile-hero-640.webp',
  'images/book-concept-bridge.webp', 'icons/android/launchericon-192x192.png',
  'icons/ios/icon-180.png', 'icons/ios/icon-120.png', 'manifest.json',
  ...['overview-640', 'overview-1200', 'price-480', 'price-960', 'offer-480', 'offer-960',
    'delivery-480', 'delivery-960', 'demand-480', 'demand-960', 'location-480', 'location-960',
    'customer-480', 'customer-960'].map(name => `images/kontur-360/${name}.webp`)
]);
const types = { '.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8', '.webp': 'image/webp', '.png': 'image/png',
  '.json': 'application/json' };

// Lazy images may still be loading when the test reaches them. decode() on an
// image whose request has not finished can reject with EncodingError even when
// the file is valid, so wait for the load (or error) first.
async function loadAndDecode(locator) {
  await locator.evaluate(image => image.complete ? undefined : new Promise((resolve, reject) => {
    image.addEventListener('load', resolve, { once: true });
    image.addEventListener('error', () => reject(new Error('image failed to load')), { once: true });
  }));
  await locator.evaluate(image => image.decode());
}

async function noOverflow(page, label) {
  const dimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    content: document.documentElement.scrollWidth
  }));
  assert.ok(dimensions.content <= dimensions.viewport + 1, `${label}: ${JSON.stringify(dimensions)}`);
}

async function targetSize(locator, label) {
  const box = await locator.boundingBox();
  assert.ok(box && box.width >= 44 && box.height >= 44, `${label}: ${JSON.stringify(box)}`);
}

async function accessibility(page, selector, label) {
  const source = fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');
  await page.evaluate(source);
  const violations = await page.evaluate(async selector => {
    const scope = selector ? document.querySelector(selector) : document;
    return (await window.axe.run(scope, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] } }))
      .violations.map(item => ({ id: item.id, targets: item.nodes.map(node => node.target) }));
  }, selector);
  assert.deepEqual(violations, [], `${label}: ${JSON.stringify(violations)}`);
}

test('product journey is usable on desktop and mobile, including without JavaScript', { timeout: 180000 }, async () => {
  const server = http.createServer((req, res) => {
    const pathname = new URL(req.url, 'http://local').pathname;
    const name = pathname === '/' ? 'index.html' : pathname.slice(1);
    if (!allowed.has(name)) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { 'Content-Type': types[path.extname(name)] || 'application/octet-stream' });
    fs.createReadStream(path.join(root, name)).pipe(res);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  let browser;
  try {
    browser = await chromium.launch({ executablePath: chrome, headless: true,
      args: ['--no-sandbox', '--disable-dev-shm-usage', ...JSON.parse(process.env.BROWSER_ARGS || '[]')] });
    for (const width of [320, 360, 375, 768, 1024, 1440]) {
      const context = await browser.newContext({ viewport: { width, height: 900 }, serviceWorkers: 'block', reducedMotion: 'reduce' });
      try {
        const page = await context.newPage();
        const errors = [];
        page.on('pageerror', error => errors.push(error.message));
        await page.route('**/*', route => route.request().url().startsWith(base + '/') ? route.continue() : route.abort());
        await page.goto(base + '/', { waitUntil: 'load' });
        await noOverflow(page, `home@${width}`);
        const product = page.locator('#kontur-360');
        assert.equal(await product.count(), 1);
        assert.equal(await product.evaluate(node => node.previousElementSibling.id), 'book');
        const homeImage = product.locator('.kontur-visual-image');
        await homeImage.scrollIntoViewIfNeeded();
        await loadAndDecode(homeImage);
        assert.ok(await homeImage.evaluate(image => image.naturalWidth > 0), `home illustration@${width}`);
        const overview = product.locator('a[href="kontur-360.html"]');
        const homeMail = product.locator('a[href^="mailto:"]');
        await targetSize(overview, `home overview@${width}`);
        await targetSize(homeMail, `home email@${width}`);
        if (width === 375 || width === 1440) {
          await accessibility(page, '#kontur-360', `home dark@${width}`);
          await page.evaluate(() => document.body.classList.add('light'));
          await accessibility(page, '#kontur-360', `home light@${width}`);
          await page.evaluate(() => document.body.classList.remove('light'));
        }
        await page.keyboard.press('Tab');
        await overview.focus();
        assert.equal(await overview.evaluate(node => node.matches(':focus-visible')), true, `home keyboard focus@${width}`);
        await Promise.all([page.waitForURL(url => url.pathname === '/kontur-360.html'), page.keyboard.press('Enter')]);
        assert.equal(await page.locator('h1').count(), 1);
        assert.match(await page.locator('h1').innerText(), /SCM Контур\s+360°/);
        assert.equal(await page.locator('link[rel="stylesheet"][href="css/kontur-360.css?v=3"]').count(), 1);
        const heroImage = page.locator('.hero-art');
        await loadAndDecode(heroImage);
        assert.ok(await heroImage.evaluate(image => image.naturalWidth > 0), `hero illustration@${width}`);
        await noOverflow(page, `product@${width}`);
        assert.equal(await page.locator('.scenario-card').count(), 6);
        const scenarios = page.locator('.scenario-image');
        assert.equal(await scenarios.count(), 6);
        if (width === 320 || width === 1440) {
          for (const image of await scenarios.all()) {
            await image.scrollIntoViewIfNeeded();
            await loadAndDecode(image);
            assert.ok(await image.evaluate(node => node.naturalWidth > 0), `scenario illustration@${width}`);
          }
        }
        assert.equal(await page.locator('.approach-steps li').count(), 3);
        assert.equal(await page.locator('.alternative-card').count(), 3);
        assert.match(await page.locator('.decision-caveat').innerText(), /не экран работающей системы/);
        await targetSize(page.locator('.hero .button-primary'), `product email@${width}`);
        await targetSize(page.locator('.hero .button-secondary'), `product scenarios@${width}`);
        for (const link of await page.locator('.top-nav a').all()) {
          await targetSize(link, `product navigation@${width}`);
        }
        if (width === 320 || width === 1440) await accessibility(page, null, `product@${width}`);
        await page.locator('.hero .button-secondary').click();
        assert.equal(new URL(page.url()).hash, '#scenarios');
        assert.equal(await page.locator('#scenarios h2').isVisible(), true);
        await page.locator('.top-nav a[href="#difference"]').click();
        assert.equal(new URL(page.url()).hash, '#difference');
        assert.equal(await page.locator('#difference h2').isVisible(), true);
        assert.match(await page.locator('.difference-note').innerText(), /а не доказанное превосходство/);
        await page.evaluate(() => {
          window.__konturContacts = [];
          document.addEventListener('click', event => {
            const link = event.target.closest('a[href^="mailto:"],a[href^="tel:"]');
            if (link) { event.preventDefault(); window.__konturContacts.push(link.getAttribute('href')); }
          }, true);
        });
        const contact = page.locator('#contact .button-primary');
        await contact.focus();
        await page.keyboard.press('Enter');
        const mail = await page.evaluate(() => window.__konturContacts);
        assert.equal(mail.length, 1);
        assert.match(mail[0], /^mailto:dmitry\.gerasimov\.2026@yandex\.ru\?subject=/);
        assert.deepEqual(errors, [], `JavaScript errors@${width}: ${JSON.stringify(errors)}`);
      } finally { await context.close(); }
    }
    // CSS can still be in flight at DOMContentLoaded. The intrinsic image sizes
    // must not create horizontal overflow even before the stylesheet arrives.
    const slowCss = await browser.newContext({ viewport: { width: 320, height: 900 }, javaScriptEnabled: false, serviceWorkers: 'block' });
    let releaseCss;
    const cssGate = new Promise(resolve => { releaseCss = resolve; });
    let cssRequested;
    const cssRequest = new Promise(resolve => { cssRequested = resolve; });
    try {
      const page = await slowCss.newPage();
      await page.route('**/css/kontur-360.css?*', async route => {
        cssRequested();
        await cssGate;
        await route.continue();
      });
      await page.goto(base + '/kontur-360.html', { waitUntil: 'domcontentloaded' });
      await cssRequest;
      assert.equal(await page.locator('link[rel="stylesheet"]').first().evaluate(link => link.sheet), null);
      assert.equal(await page.locator('.hero-art').evaluate(image => getComputedStyle(image).maxWidth), '100%');
      await noOverflow(page, 'product/delayed-css');
      releaseCss();
      await page.waitForLoadState('load');
      assert.equal(await page.locator('link[rel="stylesheet"]').first().evaluate(link => !!link.sheet), true);
      await noOverflow(page, 'product/loaded-css');
    } finally {
      releaseCss();
      await slowCss.close();
    }
    // Content and the route to the product must not depend on JS.
    const noJs = await browser.newContext({ viewport: { width: 320, height: 900 }, javaScriptEnabled: false, serviceWorkers: 'block' });
    try {
      const page = await noJs.newPage();
      await page.goto(base + '/');
      await noOverflow(page, 'home/no-js');
      await Promise.all([
        page.waitForURL(url => url.pathname === '/kontur-360.html'),
        page.locator('#kontur-360 a[href="kontur-360.html"]').click()
      ]);
      assert.equal(await page.locator('h1').isVisible(), true);
      assert.equal(await page.locator('#contact .button-primary').isVisible(), true);
      await noOverflow(page, 'product/no-js');
    } finally { await noJs.close(); }
    // A visitor may still receive the previous HTML while the CDN cache expires.
    // Its decorative orbit must remain styled by the current unversioned CSS.
    for (const width of [320, 1440]) {
      const cached = await browser.newContext({ viewport: { width, height: 900 }, serviceWorkers: 'block' });
      try {
        const page = await cached.newPage();
        await page.goto(base + '/kontur-360.html');
        // A stylesheet swap can finish without a load event in some Chromium builds,
        // so wait for the rule set itself instead of the event.
        await page.evaluate(() => { document.querySelector('link[rel="stylesheet"]').href = 'css/kontur-360.css'; });
        await page.waitForFunction(() => {
          const link = document.querySelector('link[rel="stylesheet"]');
          return link.sheet && link.sheet.href.endsWith('/css/kontur-360.css');
        }, null, { timeout: 15000 });
        await page.locator('.hero-visual').evaluate(node => {
          node.innerHTML = '<div class="visual-top"><span>SCM / КОНТУР</span></div>' +
            '<div class="orbit-field"><span class="orbit orbit-outer"></span>' +
            '<span class="orbit-center"><strong>360°</strong><small>ДАННЫЕ → РЕШЕНИЕ</small></span>' +
            '<span class="orbit-label label-market">РЫНОК</span></div>';
        });
        assert.equal(await page.locator('.orbit-field').evaluate(node => getComputedStyle(node).display), 'grid');
        assert.equal(await page.locator('.orbit-outer').evaluate(node => getComputedStyle(node).position), 'absolute');
        assert.equal(await page.locator('.orbit-label').evaluate(node => getComputedStyle(node).position), 'absolute');
        assert.ok((await page.locator('.orbit-field').boundingBox()).width > 100);
        await noOverflow(page, `cached product hero@${width}`);
      } finally { await cached.close(); }
    }
  } finally {
    if (browser) await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
});
