'use strict';
// Vendors are stubbed: verifies our integration, not actual delivery to their servers.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright-core');
const root=path.resolve(__dirname,'..');
const chrome=process.env.CHROME_PATH;
if (!chrome) throw new Error('Set CHROME_PATH to installed Chromium');
const args=['--no-sandbox','--disable-dev-shm-usage',...JSON.parse(process.env.BROWSER_ARGS || '[]')];

test('consent, events and withdrawal in real Chromium with mocked analytics vendors',async()=>{
 const browser=await chromium.launch({executablePath:chrome,headless:true,args});
 const ctx=await browser.newContext(); const page=await ctx.newPage(); const vendors=[];
 try {
  await page.route('**/*',async route=>{
    const u=new URL(route.request().url());
    if (u.hostname==='mc.yandex.ru' || u.hostname==='www.googletagmanager.com') {vendors.push(u.href);return route.fulfill({status:200,contentType:'application/javascript',body:'/* vendor stub */'});}
    if (u.hostname!=='scm-news.ru') return route.abort();
    const file=path.resolve(root,'.'+(u.pathname==='/'?'/index.html':u.pathname));
    if (!file.startsWith(root+path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return route.fulfill({status:404,body:''});
    const type=file.endsWith('.html')?'text/html; charset=utf-8':file.endsWith('.js')?'application/javascript':file.endsWith('.css')?'text/css':'application/octet-stream';
    return route.fulfill({status:200,contentType:type,body:fs.readFileSync(file)});
  });
  await page.goto('https://scm-news.ru/career.html?private=do-not-send#secret');
  await page.waitForSelector('.analytics-choice');
  assert.equal(vendors.length,0,'No vendor request before choice');
  await page.locator('[data-choice="no"]').click();
  assert.equal(vendors.length,0);
  await page.reload(); assert.equal(vendors.length,0); assert.equal(await page.locator('.analytics-choice').isVisible(),false);
  await page.locator('.analytics-settings').click(); await page.locator('[data-choice="yes"]').click();
  await page.waitForFunction(()=>window.ym && window.gtag);
  const config=await page.evaluate(()=>({ym:Array.from(window.ym.a[0]),ga:Array.from(window.dataLayer).map(x=>Array.from(x))}));
  assert.equal(config.ym[1],'init'); assert.equal(config.ym[2].webvisor,false); assert.equal(config.ym[2].clickmap,false); assert.equal(config.ym[2].trackLinks,false);
  assert.doesNotMatch(JSON.stringify(config),/private|do-not-send|secret/);
  await page.evaluate(()=>{const a=document.querySelector('a[href^="tel:"]');a.dispatchEvent(new MouseEvent('click',{bubbles:true,button:0}));});
  let events=await page.evaluate(()=>window.ym.a.map(x=>Array.from(x)));
  assert.equal(events.filter(x=>x[2]==='contact_phone_click').length,1);
  await page.evaluate(()=>{const a=document.querySelector('a[data-presentation-download]');a.dispatchEvent(new MouseEvent('click',{bubbles:true,button:0}));});
  events=await page.evaluate(()=>window.ym.a.map(x=>Array.from(x)));
  assert.equal(events.filter(x=>x[2]==='presentation_download').length,1);
  await page.goto('https://scm-news.ru/scm-review-questions.html');
  await page.evaluate(()=>{window.print=()=>{};document.getElementById('print-checklist').click();});
  events=await page.evaluate(()=>window.ym.a.map(x=>Array.from(x)));
  assert.equal(events.filter(x=>x[2]==='checklist_print_click').length,1);
  assert.equal(await page.evaluate(()=>window.dataLayer.filter(x=>x[0]==='event'&&x[1]==='checklist_print_click').length),1,'one GA4 checklist event');
  await page.goto('https://scm-news.ru/inventory-turnover-calculator.html');
  await page.evaluate(()=>document.querySelector('form[data-inventory-tool]').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})));
  events=await page.evaluate(()=>window.ym.a.map(x=>Array.from(x)));
  assert.equal(events.filter(x=>x[2]==='calculator_calculate').length,1);
  assert.equal(await page.evaluate(()=>window.dataLayer.filter(x=>x[0]==='event'&&x[1]==='calculator_calculate').length),1,'one GA4 calculator event');
  // Three public guides contain no data-entry fields. Test consent and sanitize the URL.
  for (const guide of ['/scm-problems.html','/scm-network-operations.html','/scm-warehouse-equipment.html']) {
    await page.goto('https://scm-news.ru'+guide+'?private=do-not-send#secret');
    await page.waitForFunction(()=>Array.isArray(window.dataLayer));
    const ga=await page.evaluate(()=>window.dataLayer.map(x=>Array.from(x)));
    assert.ok(ga.some(x=>x[0]==='config' && x[1]==='G-DM41FJYWX0'));
    assert.doesNotMatch(JSON.stringify(ga),/private|do-not-send|secret/);
  }
  await page.goto('https://scm-news.ru/scm-diagnostic.html');
  await page.locator('#stock').selectOption('review'); await page.locator('#supply').selectOption('unknown');
  events=await page.evaluate(()=>window.ym.a.map(x=>Array.from(x)));
  assert.equal(events.filter(x=>x[2]==='diagnostic_start').length,1);
  assert.equal(await page.evaluate(()=>window.dataLayer.filter(x=>x[0]==='event'&&x[1]==='diagnostic_start').length),1,'one GA4 diagnostic event');
  assert.doesNotMatch(JSON.stringify(await page.evaluate(()=>window.dataLayer.map(x=>Array.from(x)))),/review|unknown/);
  assert.doesNotMatch(JSON.stringify(events),/review|unknown/);
  await page.locator('.analytics-settings').click();
  await Promise.all([page.waitForNavigation({waitUntil:'domcontentloaded',timeout:45000}), page.locator('[data-choice="no"]').dispatchEvent('click')]);
  assert.equal(await page.evaluate(()=>typeof window.ym),'undefined');
  assert.equal(await page.evaluate(()=>localStorage.getItem('scm_analytics_choice_v2')),'no');
 } finally {await browser.close();}
});

test('expanded GA scope requires a fresh choice and a cross-tab refusal does not erase unsaved work', {timeout:180000}, async()=>{
 const browser=await chromium.launch({executablePath:chrome,headless:true,args});
 const ctx=await browser.newContext({serviceWorkers:'block'}); const vendors=[];
 try {
  await ctx.route('**/*',async route=>{
   const u=new URL(route.request().url());
   if (u.hostname==='mc.yandex.ru' || u.hostname==='www.googletagmanager.com') {vendors.push(u.hostname);return route.fulfill({status:200,contentType:'application/javascript',body:'/* vendor stub */'});}
   if (u.hostname!=='scm-news.ru') return route.abort();
   const file=path.resolve(root,'.'+(u.pathname==='/'?'/index.html':u.pathname));
   if (!file.startsWith(root+path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return route.fulfill({status:404,body:''});
   return route.fulfill({status:200,contentType:file.endsWith('.html')?'text/html; charset=utf-8':file.endsWith('.js')?'application/javascript':file.endsWith('.css')?'text/css':'application/octet-stream',body:fs.readFileSync(file)});
  });
  const a=await ctx.newPage(), b=await ctx.newPage();
  await a.goto('https://scm-news.ru/projects.html');
  await a.evaluate(()=>localStorage.setItem('scm_analytics_choice_v1','yes'));
  await a.reload();
  assert.equal(vendors.length,0,'v1 yes must not enable the expanded scope');
  assert.equal(await a.locator('.analytics-choice').isVisible(),true);
  await a.locator('[data-choice="yes"]').click();
  await a.waitForFunction(()=>Array.isArray(window.dataLayer));
  assert.ok(await a.evaluate(()=>window.dataLayer.some(x=>x[0]==='config' && x[1]==='G-DM41FJYWX0')));
  await b.goto('https://scm-news.ru/scm-diagnostic.html');
  await b.waitForFunction(()=>Array.isArray(window.dataLayer));
  await b.evaluate(()=>{const x=document.createElement('input');x.id='unsaved-test';x.value='draft';document.body.append(x);});
  await a.locator('.analytics-settings').click();
  await Promise.all([a.waitForNavigation({waitUntil:'domcontentloaded'}),a.locator('[data-choice="no"]').click()]);
  await b.waitForFunction(()=>window['ga-disable-G-DM41FJYWX0']===true);
  assert.equal(await b.locator('#unsaved-test').inputValue(),'draft');
  assert.equal(await b.evaluate(()=>typeof window.gtag),'undefined');
  assert.match(await b.locator('.analytics-choice [role="status"]').innerText(),/обновите вкладку/i);
  await b.reload();
  assert.equal(await b.evaluate(()=>typeof window.gtag),'undefined');
 } finally {await ctx.close();await browser.close();}
});

test('an inaccessible storage never starts analytics or silently reuses old consent', {timeout:60000}, async()=>{
 const browser=await chromium.launch({executablePath:chrome,headless:true,args});
 const ctx=await browser.newContext({serviceWorkers:'block'}); const vendors=[];
 try {
  await ctx.addInitScript(()=>{for(const key of ['getItem','setItem','removeItem']) Storage.prototype[key]=function(){throw Error('blocked');};});
  await ctx.route('**/*',async route=>{
   const u=new URL(route.request().url());
   if (u.hostname==='mc.yandex.ru'||u.hostname==='www.googletagmanager.com') {vendors.push(u.hostname);return route.abort();}
   if (u.hostname!=='scm-news.ru') return route.abort();
   const file=path.resolve(root,'.'+(u.pathname==='/'?'/index.html':u.pathname));
   if (!file.startsWith(root+path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return route.fulfill({status:404,body:''});
   return route.fulfill({status:200,contentType:file.endsWith('.html')?'text/html; charset=utf-8':file.endsWith('.js')?'application/javascript':file.endsWith('.css')?'text/css':'application/octet-stream',body:fs.readFileSync(file)});
  });
  const page=await ctx.newPage(); await page.goto('https://scm-news.ru/projects.html');
  await page.locator('[data-choice="yes"]').click();
  assert.match(await page.locator('[role="status"]').innerText(),/не удалось сохранить выбор/i);
  assert.deepEqual(vendors,[]);assert.equal(await page.evaluate(()=>typeof window.gtag),'undefined');
 } finally {await ctx.close();await browser.close();}
});

test('failed withdrawal storage stops this tab and a session refusal survives reload', {timeout:60000}, async()=>{
 const browser=await chromium.launch({executablePath:chrome,headless:true,args});
 const ctx=await browser.newContext({serviceWorkers:'block'}); const vendors=[];
 try {
  await ctx.addInitScript(()=>{
   const orig=Storage.prototype.setItem;
   Storage.prototype.setItem=function(k,v){
    if (this===localStorage && k==='scm_analytics_choice_v2' && v==='no') throw Error('write blocked');
    return orig.call(this,k,v);
   };
  });
  await ctx.route('**/*',async route=>{
   const u=new URL(route.request().url());
   if (u.hostname==='mc.yandex.ru'||u.hostname==='www.googletagmanager.com') {vendors.push(u.hostname);return route.fulfill({status:200,contentType:'application/javascript',body:'/* vendor stub */'});}
   if (u.hostname!=='scm-news.ru') return route.abort();
   const file=path.resolve(root,'.'+(u.pathname==='/'?'/index.html':u.pathname));
   if (!file.startsWith(root+path.sep)||!fs.existsSync(file)||!fs.statSync(file).isFile()) return route.fulfill({status:404,body:''});
   return route.fulfill({status:200,contentType:file.endsWith('.html')?'text/html; charset=utf-8':file.endsWith('.js')?'application/javascript':file.endsWith('.css')?'text/css':'application/octet-stream',body:fs.readFileSync(file)});
  });
  const page=await ctx.newPage();await page.goto('https://scm-news.ru/projects.html');
  await page.locator('[data-choice="yes"]').click();await page.waitForFunction(()=>typeof window.gtag==='function');
  await page.locator('.analytics-settings').click();await page.locator('[data-choice="no"]').click();
  assert.equal(await page.evaluate(()=>typeof window.gtag),'undefined');
  assert.equal(await page.evaluate(()=>window['ga-disable-G-DM41FJYWX0']),true);
  assert.match(await page.locator('.analytics-choice [role="status"]').innerText(),/не удалось сохранить отказ/i);
  const count=vendors.length;await page.reload();
  assert.equal(await page.evaluate(()=>typeof window.gtag),'undefined');assert.equal(vendors.length,count);
 } finally {await ctx.close();await browser.close();}
});
