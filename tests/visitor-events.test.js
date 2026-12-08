'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const pausedFiles = ['analytics-consent', 'visitor-events', 'presentation-download', 'contact-goals', 'resume-goals'];
const scriptRef = new RegExp('<script\\b[^>]*\\bsrc\\s*=\\s*["\'][^"\']*js/(?:' + pausedFiles.join('|') + ')\\.js(?:[?#][^"\']*)?["\']', 'i');

test('paused visitor-events registers no listeners and ignores existing analytics globals', () => {
  const calls = [], listeners = [];
  const window = {ym: (...args) => calls.push(args), gtag: (...args) => calls.push(args),
    document: {addEventListener: (...args) => listeners.push(args)}};
  vm.runInNewContext(fs.readFileSync('js/visitor-events.js','utf8'), {window, document:window.document});
  assert.deepEqual(listeners, []);
  assert.deepEqual(calls, []);
});

test('sitemap pages do not load the paused or disabled analytics scripts', () => {
  const urls=[...fs.readFileSync('sitemap.xml','utf8').matchAll(/<loc>([^<]+)<\/loc>/g)];
  const pages=new Set(urls.map(m=>new URL(m[1]).pathname.slice(1) || 'index.html'));
  assert.equal(pages.size, 50);
  for (const filename of pages) assert.ok(fs.existsSync(filename), filename);
  // Check all root HTML, including pages not in the sitemap, not only the 50.
  for (const filename of fs.readdirSync('.').filter(f => f.endsWith('.html'))) {
    const html=fs.readFileSync(filename,'utf8');
    assert.doesNotMatch(html, scriptRef, filename);
    assert.doesNotMatch(html, /<script\b[^>]*\bsrc\s*=\s*["'][^"']*(?:mc\.yandex\.ru\/metrika\/tag\.js|googletagmanager\.com\/gtag\/js)/i, filename);
  }
});

test('home still provides distinct user channels and the book interest link', () => {
  const html=fs.readFileSync('index.html','utf8');
  for (const url of ['https://m.tenchat.ru/u/3CguEuQy','https://setka.ru/communities/01a15b2e-dfa8-7b4d-9059-6b74529f0ac3','https://setka.ru/communities/01a19c5c-b9c8-7a87-b08c-60a87d8f6049']) {
    assert.equal(html.split('href="'+url+'"').length - 1, 1, url);
  }
  assert.match(html, /<a href="\/#book">Об авторской книге/);
  assert.match(html, /id="book"/);
});
