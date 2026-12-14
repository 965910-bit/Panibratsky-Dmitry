'use strict';
// Exercise the production smoke against local fixtures only. No real network.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright-core');
const {checkPublicFixes}=require('../scripts/live_home_browser.cjs');
const root=path.resolve(__dirname,'..');
const chrome=process.env.CHROME_PATH;
if(!chrome) throw Error('Set CHROME_PATH to installed Chromium');
const args=['--no-sandbox','--disable-dev-shm-usage',...JSON.parse(process.env.BROWSER_ARGS || '[]')];

function fixture(overrides={}) {
 return async route=>{
  const pathname=new URL(route.request().url()).pathname;
  if(Object.hasOwn(overrides,pathname)) return route.fulfill({status:200,contentType:'text/html; charset=utf-8',body:overrides[pathname]});
  const file=path.resolve(root,'.'+(pathname==='/'?'/index.html':pathname));
  if(!file.startsWith(root+path.sep)||!fs.existsSync(file)||!fs.statSync(file).isFile()) return route.fulfill({status:404,body:''});
  const type=/\.html?$/.test(file)?'text/html; charset=utf-8':file.endsWith('.js')?'application/javascript':file.endsWith('.css')?'text/css':'application/octet-stream';
  return route.fulfill({status:200,contentType:type,body:fs.readFileSync(file)});
 };
}
async function withPage(run) {
 const browser=await chromium.launch({executablePath:chrome,headless:true,args});
 const ctx=await browser.newContext({viewport:{width:320,height:568},serviceWorkers:'block'});
 try {await run(await ctx.newPage());} finally {await ctx.close();await browser.close();}
}

test('published-fix smoke checks mobile dismissal, no analytics and local-tool robots directives', {timeout:60000}, async()=>{
 await withPage(async page=>{
  assert.deepEqual(await checkPublicFixes(page,{serveSameOrigin:fixture()}),{
   mobileDismissedWithoutConsent:true,navigation:true,meetingNoindex:true,
  });
 });
});

test('published-fix smoke rejects an old notice without the close control', {timeout:60000}, async()=>{
 await withPage(async page=>{
  const old='<html lang="ru"><head><title>Fixture</title></head><body><section class="analytics-choice"><p>Old notice</p></section></body></html>';
  await assert.rejects(checkPublicFixes(page,{serveSameOrigin:fixture({'/scm-knowledge.html':old})}),/consent_dismissal_unavailable/);
 });
});

test('published-fix smoke rejects a missing local-tool noindex', {timeout:60000}, async()=>{
 await withPage(async page=>{
  const old='<html lang="ru"><head><title>Fixture</title></head><body>Local tool</body></html>';
  await assert.rejects(checkPublicFixes(page,{serveSameOrigin:fixture({'/scm-platform/meeting-protocol.htm':old})}),/meeting_robots_unconfirmed/);
 });
});

test('published-fix smoke blocks and flags vendor requests before any choice', {timeout:60000}, async()=>{
 await withPage(async page=>{
  const file=fs.readFileSync(path.join(root,'scm-knowledge.html'),'utf8');
  const extra=file.replace('</head>','<script src="https://www.googletagmanager.com/gtag/js?id=fixture"></script></head>');
  assert.notEqual(extra,file);
  await assert.rejects(checkPublicFixes(page,{serveSameOrigin:fixture({'/scm-knowledge.html':extra})}),/consent_safety_unconfirmed/);
 });
});
