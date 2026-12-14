'use strict';
// Read-only synthetic smoke of the published homepage and two public fixes.
// Analytics and all other third parties are blocked. Not a PSI run.
const { chromium } = require('playwright-core');
const host = 'https://scm-news.ru/';
const path = process.env.CHROME_PATH;
const extra = JSON.parse(process.env.BROWSER_ARGS || '[]');

async function probe(width, dpr) {
  const browser = await chromium.launch({ executablePath: path, headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage', ...extra] });
  try {
    const page = await browser.newPage({viewport:{width, height:823}, deviceScaleFactor:dpr});
    await page.addInitScript(() => {
      window.__shifts = [];
      new PerformanceObserver(list => list.getEntries().forEach(entry => {
        if (!entry.hadRecentInput) window.__shifts.push(entry.value);
      })).observe({type:'layout-shift', buffered:true});
    });
    await page.route('**/*', async route => {
      const url = route.request().url();
      if (!url.startsWith(host)) return route.abort();
      if (url.endsWith('/js/executive.js')) await new Promise(resolve => setTimeout(resolve, 1500));
      return route.continue();
    });
    const response = await page.goto(host, {waitUntil:'load', timeout:30000});
    if (!response || response.status() !== 200) throw Error('Homepage did not return 200');
    await page.waitForTimeout(300);
    const data = await page.evaluate(() => ({
      cls: window.__shifts.reduce((sum, x) => sum + x, 0),
      header: Math.round(document.querySelector('.site-header').getBoundingClientRect().height),
      image: new URL(document.querySelector('.portrait-frame img').currentSrc).pathname,
    }));
    if (data.cls >= 0.01) throw Error('Unexpected layout shift: ' + data.cls.toFixed(4));
    if (data.header !== (width <= 820 ? 68 : 83)) throw Error('Unexpected header height');
    if (!/^\/images\/profile-hero(?:-(?:480|640))?\.webp$/.test(data.image)) throw Error('Unexpected portrait');
    if (width <= 820) {
      const control = page.getByRole('checkbox', {name:'Показать меню'});
      await control.focus();
      await page.keyboard.press('Space');
      if (!await page.locator('#site-nav').isVisible()) throw Error('Menu did not open');
      await page.keyboard.press('Escape');
      if (await page.locator('#site-nav').isVisible()) throw Error('Menu did not close');
    }
    console.log(`::notice title=Production browser ${width}px::CLS=${data.cls.toFixed(4)}, header=${data.header}px, portrait=${data.image}; third parties blocked; JS delayed 1.5s`);
  } finally { await browser.close(); }
}
// Use a fresh page/context with service workers blocked. This function owns its
// route until the page closes, so even a regression cannot send analytics.
// Injection is solely for isolated fixture tests; production uses the fixed host.
async function checkPublicFixes(page, {serveSameOrigin = route => route.continue()} = {}) {
  let vendorAttempts = 0;
  await page.route('**/*', route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin === 'https://scm-news.ru' && request.method() === 'GET') return serveSameOrigin(route);
    if (url.hostname === 'mc.yandex.ru' || url.hostname === 'www.googletagmanager.com' ||
        url.hostname === 'google-analytics.com' || url.hostname.endsWith('.google-analytics.com')) vendorAttempts++;
    return route.abort();
  });
  const knowledge = await page.goto(host + 'scm-knowledge.html', {waitUntil:'load', timeout:30000});
  if (!knowledge || knowledge.status() !== 200 || new URL(page.url()).pathname !== '/scm-knowledge.html') throw Error('knowledge_unavailable');
  const panel = page.locator('.analytics-choice');
  const close = page.getByRole('button', {name:'Закрыть настройки аналитики'});
  if (await close.count() !== 1 || !await close.isVisible() || !await panel.isVisible()) throw Error('consent_dismissal_unavailable');
  await close.click({timeout:5000});
  if (await panel.isVisible()) throw Error('consent_dismissal_failed');
  const state = await page.evaluate(() => ({
    choice: localStorage.getItem('scm_analytics_choice_v2'),
    gtag: typeof window.gtag, ym: typeof window.ym,
  }));
  if (state.choice !== null || state.gtag !== 'undefined' || state.ym !== 'undefined' || vendorAttempts) throw Error('consent_safety_unconfirmed');
  const link = page.getByRole('link', {name:'Практическая справка по запасам'});
  await link.scrollIntoViewIfNeeded();
  await link.click({timeout:5000});
  if (new URL(page.url()).hash !== '#inventory-guide') throw Error('mobile_navigation_unconfirmed');
  if (vendorAttempts) throw Error('consent_safety_unconfirmed');
  const meeting = await page.goto(host + 'scm-platform/meeting-protocol.htm', {waitUntil:'load', timeout:30000});
  if (!meeting || meeting.status() !== 200 || new URL(page.url()).pathname !== '/scm-platform/meeting-protocol.htm') throw Error('meeting_unavailable');
  const directives = await page.locator('meta[name]').evaluateAll(nodes => nodes
    .filter(node => (node.getAttribute('name') || '').toLowerCase() === 'robots')
    .flatMap(node => (node.getAttribute('content') || '').toLowerCase().split(/[\s,]+/)));
  if (!directives.includes('noindex') || !directives.includes('nofollow')) throw Error('meeting_robots_unconfirmed');
  return {mobileDismissedWithoutConsent:true, navigation:true, meetingNoindex:true};
}

async function probePublicFixes() {
  const browser = await chromium.launch({ executablePath:path, headless:true, args:['--no-sandbox','--disable-dev-shm-usage', ...extra] });
  try {
    const context = await browser.newContext({viewport:{width:320,height:568}, serviceWorkers:'block'});
    const page = await context.newPage();
    await checkPublicFixes(page);
    console.log('::notice title=Production public fixes::mobile_dismissal_without_consent=true; navigation=true; meeting_meta_noindex_nofollow=true; third_parties_blocked=true');
  } finally { await browser.close(); }
}

module.exports = {checkPublicFixes};
if (require.main === module) {
  (async () => {
    if (!path) throw Error('CHROME_PATH is required');
    await probe(412, 1.75); await probe(1350, 1); await probePublicFixes();
  })().catch(() => {
    // Do not dump browser console, third-party URLs or request details into logs.
    console.error('::error title=Production browser smoke::Live check failed or is unconfirmed; third parties were blocked.');
    process.exitCode = 1;
  });
}
