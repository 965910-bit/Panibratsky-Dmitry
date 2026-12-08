'use strict';
// Exercises the candidate using a fictional origin. Every request is intercepted;
// vendors are stubs. It does not test real providers, deployed caches or old tabs.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const {chromium}=require('playwright-core');
const root=path.resolve(__dirname,'..');
const origin='https://analytics-fixture.invalid';
const key='scm_analytics_choice_v1';
const chrome=process.env.CHROME_PATH;
if (!chrome) throw new Error('Set CHROME_PATH to installed Chromium');
const args=['--no-sandbox','--disable-dev-shm-usage',...JSON.parse(process.env.BROWSER_ARGS || '[]')];
const pages=[...fs.readFileSync(path.join(root,'sitemap.xml'),'utf8').matchAll(/<loc>([^<]+)<\/loc>/g)].map(m=>new URL(m[1]).pathname || '/');
const tracked=new Set(execFileSync('git',['ls-files','-z'],{cwd:root}).toString('utf8').split('\0').filter(Boolean));
const news=[{title:'Synthetic fixture title',description:'Synthetic fixture description',link:'https://example.test/article',source:'Fixture source',category:'fixture',tags:['fixture'],pubDate:'2026-01-01'}];

async function routedContext(browser) {
 const context=await browser.newContext({serviceWorkers:'block'});const vendors=[];const requested=[];
 await context.route('**/*',async route=>{
  const request=route.request(),u=new URL(request.url());
  if (/(^|\.)(?:yandex\.ru|yandex\.com|google-analytics\.com|googletagmanager\.com)$/i.test(u.hostname)) {
   vendors.push({host:u.hostname,method:request.method()});
   return route.fulfill({status:200,contentType:'application/javascript',body:'/* inert vendor stub */'});
  }
  if (request.method()!=='GET' || u.origin!==origin) return route.abort();
  const file=decodeURIComponent(u.pathname==='/'?'/index.html':u.pathname).slice(1);requested.push(file);
  if (file==='cached-markup-fixture.html') return route.fulfill({status:200,contentType:'text/html',body:
   '<!doctype html><html><head></head><body><a href="/career.html">fixture</a><a data-presentation-download href="/file.pdf">PDF</a>'+
   '<script src="/js/analytics-consent.js" defer></script><script src="/js/visitor-events.js" defer></script>'+
   '<script src="/js/presentation-download.js" defer></script></body></html>'});
  if (file==='data/news.json') return route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(news)});
  // Never read the historical mail-derived file or untracked/private files.
  if (file==='data/google_alerts.json' || !tracked.has(file) || file.startsWith('.') || file.includes('..')) return route.fulfill({status:404,body:''});
  const full=path.resolve(root,file);
  if (!full.startsWith(root+path.sep) || !fs.existsSync(full) || !fs.statSync(full).isFile()) return route.fulfill({status:404,body:''});
  const type=file.endsWith('.html')?'text/html; charset=utf-8':file.endsWith('.js')?'application/javascript':file.endsWith('.css')?'text/css':file.endsWith('.json')?'application/json':'application/octet-stream';
  return route.fulfill({status:200,contentType:type,body:fs.readFileSync(full)});
 });
 return {context,vendors,requested};
}
async function go(page,pathname) {
 const response=await page.goto(origin+pathname,{waitUntil:'domcontentloaded',timeout:30000});
 assert.equal(response.status(),200,pathname);
}
async function preventNavigationAndClick(page,selector) {
 return page.evaluate(selector=>{
  const link=document.querySelector(selector);if(!link) throw Error('fixture link missing: '+selector);
  let cancelledBeforeWindow=null;
  window.addEventListener('click',e=>{cancelledBeforeWindow=e.defaultPrevented;e.preventDefault();},{once:true});
  link.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,button:0}));
  return cancelledBeforeWindow;
 },selector);
}

test('analytics pause, interactions and storage failures in Chromium with fictional vendor stubs',async()=>{
 assert.equal(pages.length,50);
 const browser=await chromium.launch({executablePath:chrome,headless:true,args});
 try {
  // All current pages with a stored old opt-in. The pause leaves that choice alone.
  {
   const {context,vendors,requested}=await routedContext(browser);
   try {
    const page=await context.newPage();await go(page,'/index.html');
    await page.evaluate(k=>localStorage.setItem(k,'yes'),key);
    for (const pathname of pages) {
     await go(page,pathname);
     assert.deepEqual(await page.evaluate(k=>({choice:localStorage.getItem(k),ym:typeof window.ym,gtag:typeof window.gtag,
      panel:document.querySelectorAll('.analytics-choice,.analytics-settings').length}),key),
      {choice:'yes',ym:'undefined',gtag:'undefined',panel:0},pathname);
    }
    for (const choice of ['no','unexpected',null]) {
     await page.evaluate(({k,value})=>value===null?localStorage.removeItem(k):localStorage.setItem(k,value),{k:key,value:choice});
     await go(page,'/career.html');
     assert.equal(await page.evaluate(k=>localStorage.getItem(k),key),choice);
     assert.equal(await page.locator('.analytics-choice,.analytics-settings').count(),0);
    }
    assert.deepEqual(vendors,[]);
    assert.equal(requested.filter(f=>['js/analytics-consent.js','js/visitor-events.js','js/presentation-download.js'].includes(f)).length,0);
   } finally {await context.close();}
  }
  // Simulate blocked reads, writes and removals for the legacy choice key only.
  {
   const {context,vendors}=await routedContext(browser);
   try {
    await context.addInitScript(({origin,k})=>{
     if (location.origin!==origin) return;
     const get=Storage.prototype.getItem,set=Storage.prototype.setItem,remove=Storage.prototype.removeItem;
     set.call(localStorage,k,'yes');window.__choiceOperations=[];
     for (const [name,original] of [['getItem',get],['setItem',set],['removeItem',remove]]) {
      Storage.prototype[name]=function(nameKey){if(nameKey===k){window.__choiceOperations.push(name);throw Error('synthetic storage failure');}return original.apply(this,arguments);};
     }
    },{origin,k:key});
    const page=await context.newPage();
    for (const pathname of ['/index.html','/career.html','/trends.html']) {
     await go(page,pathname);
     assert.deepEqual(await page.evaluate(()=>window.__choiceOperations),[],pathname);
     assert.equal(await page.locator('.analytics-choice,.analytics-settings').count(),0);
    }
    assert.deepEqual(vendors,[]);
   } finally {await context.close();}
  }
  // Inject pre-existing analytics globals: page actions must not call them.
  {
   const {context,vendors}=await routedContext(browser);
   try {
    await context.addInitScript(()=>{
     window.__analyticsCalls=[];window.ym=(...args)=>window.__analyticsCalls.push(['ym',...args]);
     window.gtag=(...args)=>window.__analyticsCalls.push(['gtag',...args]);
     window.__opened=[];window.open=(...args)=>{window.__opened.push(args);return null;};
    });
    const page=await context.newPage();
    for (const pathname of ['/index.html','/career.html']) {
     await go(page,pathname);
     const download=page.locator('a[data-presentation-download]');
     assert.equal(await download.getAttribute('href'),'documents/gerasimov-presentation.pdf');
     assert.equal(await preventNavigationAndClick(page,'a[data-presentation-download]'),false);
     assert.equal(await preventNavigationAndClick(page,'a[href^="tel:"]'),false);
     assert.deepEqual(await page.evaluate(()=>window.__analyticsCalls),[]);
    }
    await go(page,'/trends.html');
    await page.locator('.news-title-link').waitFor();
    assert.equal(await page.locator('.news-title-link').innerText(),'Synthetic fixture title');
    assert.equal(await preventNavigationAndClick(page,'.news-title-link'),false);
    await page.locator('.like-btn').click();
    assert.equal(await page.locator('.like-count').innerText(),'1');
    await page.locator('.share-btn[data-share="tg"]').click();
    assert.match(await page.evaluate(()=>window.__opened[0][0]),/^https:\/\/t\.me\/share\/url\?/);
    await page.locator('#searchInput').fill('fixture');await page.locator('#searchBtn').click();
    assert.equal(await page.locator('.news-title-link').innerText(),'Synthetic fixture title');
    await page.locator('#tagcloud span').first().click();
    assert.equal(await page.locator('.news-title-link').innerText(),'Synthetic fixture title');
    assert.equal(await preventNavigationAndClick(page,'#nav-menu a[href="about.html"]'),false);
    assert.deepEqual(await page.evaluate(()=>window.__analyticsCalls),[]);
    await go(page,'/inventory-turnover-calculator.html');
    await page.getByRole('button',{name:'Рассчитать'}).click();
    assert.match(await page.locator('#tool-result').innerText(),/10 раз за период/);
    assert.deepEqual(await page.evaluate(()=>window.__analyticsCalls),[]);
    await go(page,'/scm-diagnostic.html');
    await page.locator('#stock').selectOption('review');await page.locator('#supply').selectOption('unknown');
    assert.deepEqual(await page.evaluate(()=>window.__analyticsCalls),[]);
    await go(page,'/scm-review-questions.html');
    await page.evaluate(()=>{window.__prints=0;window.print=()=>window.__prints++;});
    await page.locator('#print-checklist').click();
    assert.equal(await page.evaluate(()=>window.__prints),1);
    assert.deepEqual(await page.evaluate(()=>window.__analyticsCalls),[]);
    assert.deepEqual(vendors,[]);
   } finally {await context.close();}
  }
  // Two candidate tabs: changing old storage in one must not reload the other
  // or lose input. This does not simulate or stop an already-open legacy tab.
  {
   const {context,vendors}=await routedContext(browser);
   try {
    const first=await context.newPage(),second=await context.newPage();
    await go(first,'/index.html');await first.evaluate(k=>localStorage.setItem(k,'yes'),key);
    await go(second,'/scm-diagnostic.html');
    await second.evaluate(()=>{
     const input=document.createElement('input');input.id='synthetic-unsaved';input.value='not yet saved';document.body.append(input);
     window.__choiceStorageEvents=[];window.addEventListener('storage',e=>window.__choiceStorageEvents.push({key:e.key,value:e.newValue}));
    });
    await first.evaluate(k=>localStorage.setItem(k,'no'),key);
    await second.waitForFunction(k=>window.__choiceStorageEvents.some(e=>e.key===k && e.value==='no'),key);
    assert.equal(await second.locator('#synthetic-unsaved').inputValue(),'not yet saved');
    assert.equal(new URL(second.url()).pathname,'/scm-diagnostic.html');
    assert.deepEqual(vendors,[]);
   } finally {await context.close();}
  }
  // An illustrative old HTML document that requests the *new* inert files.
  // Cached old JS and old inline tracking are not covered by this fixture.
  {
   const {context,vendors,requested}=await routedContext(browser);
   try {
    await context.addInitScript(()=>{window.__analyticsCalls=[];window.ym=(...x)=>window.__analyticsCalls.push(x);window.gtag=(...x)=>window.__analyticsCalls.push(x);});
    const page=await context.newPage();await go(page,'/cached-markup-fixture.html');
    await page.evaluate(k=>localStorage.setItem(k,'yes'),key);await page.reload({waitUntil:'domcontentloaded'});
    assert.equal(await page.evaluate(k=>localStorage.getItem(k),key),'yes');
    assert.equal(await preventNavigationAndClick(page,'a[data-presentation-download]'),false);
    assert.equal(await preventNavigationAndClick(page,'a[href="/career.html"]'),false);
    assert.deepEqual(await page.evaluate(()=>window.__analyticsCalls),[]);
    for (const file of ['js/analytics-consent.js','js/visitor-events.js','js/presentation-download.js']) assert.ok(requested.includes(file),file);
    assert.deepEqual(vendors,[]);
   } finally {await context.close();}
  }
 } finally {await browser.close();}
});
