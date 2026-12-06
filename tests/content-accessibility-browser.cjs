'use strict';
// Optional targeted audit: CHROME_PATH=/path/to/chromium node --test tests/content-accessibility-browser.cjs
// This does not modify the existing browser gate. All third-party traffic is blocked.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright-core');

const root = path.resolve(__dirname, '..');
const chrome = process.env.CHROME_PATH;
if (!chrome) throw new Error('Set CHROME_PATH to an installed Chrome/Chromium');
const files = ['index.html', 'contact.html', 'career.html', 'library.html',
  'inventory-methodology.html', 'analytics.html', 'trends.html', 'calculators.html',
  'rop-calculator.html', 'demurrage-calculator.html'];

test('key pages have readable text, recognisable links and matching accessible brand names', async () => {
  const server = http.createServer((req, res) => {
    const file = path.resolve(root, '.' + new URL(req.url, 'http://local').pathname);
    if (!file.startsWith(root + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
      res.writeHead(404); return res.end();
    }
    const ext = path.extname(file);
    const type = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript',
      '.css': 'text/css', '.json': 'application/json', '.svg': 'image/svg+xml' }[ext] || 'application/octet-stream';
    res.writeHead(200, { 'Content-Type': type });
    fs.createReadStream(file).pipe(res);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  let browser;
  const failures = [];
  try {
    browser = await chromium.launch({ executablePath: chrome, headless: true,
      args: ['--no-sandbox', '--disable-dev-shm-usage', ...JSON.parse(process.env.BROWSER_ARGS || '[]')] });
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: 'block' });
    const page = await context.newPage();
    await page.route('**/*', route => route.request().url().startsWith(base + '/') ? route.continue() : route.abort());
    for (const file of files) {
      await page.goto(`${base}/${file}`, { waitUntil: 'load' });
      await page.addScriptTag({ path: require.resolve('axe-core/axe.min.js') });
      for (const theme of ['dark', 'light']) {
        await page.evaluate(({ file, theme }) => {
          if (file === 'index.html') document.body.classList.toggle('light', theme === 'light');
          else document.documentElement.setAttribute('data-executive-theme', theme);
        }, { file, theme });
        // Legacy cards animate color; measure the settled state rather than a transition frame.
        await page.waitForTimeout(450);
        const violations = await page.evaluate(async () => (await window.axe.run(document, {
          runOnly: ['color-contrast', 'label-content-name-mismatch', 'link-in-text-block']
        })).violations.map(v => ({ id: v.id, nodes: v.nodes.map(n => n.target) })));
        if (violations.length) failures.push({ file, theme, violations });
      }
    }
    await context.close();
  } finally {
    if (browser) await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
  assert.deepEqual(failures, [], JSON.stringify(failures, null, 2));
});
