'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const http=require('node:http'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('playwright-core');
const root=path.resolve(__dirname,'..'),chrome=process.env.CHROME_PATH;
if(!chrome)throw new Error('Set CHROME_PATH');

test('registry deletion fails closed for stale and duplicate records on phone and desktop',async()=>{
 const server=http.createServer((req,res)=>{
  const p=path.resolve(root,'.'+new URL(req.url,'http://local').pathname);
  if(!p.startsWith(root+path.sep)||!fs.existsSync(p)||!fs.statSync(p).isFile()){res.writeHead(404);return res.end();}
  res.setHeader('Content-Type',({'.html':'text/html; charset=utf-8','.css':'text/css','.js':'text/javascript'})[path.extname(p)]||'application/octet-stream');fs.createReadStream(p).pipe(res);
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));const base=`http://127.0.0.1:${server.address().port}`;let browser;
 try {
  browser=await chromium.launch({executablePath:chrome,headless:true,args:['--no-sandbox','--disable-dev-shm-usage',...JSON.parse(process.env.BROWSER_ARGS||'[]')]});
  for(const width of [390,1280]){
   const context=await browser.newContext({viewport:{width,height:844},serviceWorkers:'block'}),page=await context.newPage();
   await page.route('**/*',r=>r.request().url().startsWith(base+'/')?r.continue():r.abort());
   await page.goto(base+'/scm-platform/audit-registry.html');
   const audit={id:'a',type:'Плановый',date:'2025-01-01',totalPercent:50};
   await page.evaluate(a=>{localStorage.setItem('audit_registry_default',JSON.stringify([a]));localStorage.setItem('scm_checklists_default',JSON.stringify({sample:['Пункт','Другой'],empty:[]}));localStorage.setItem('checklist_sample_default',JSON.stringify({sample_0:true}));},audit);
   await page.reload();
   assert.equal(await page.locator('#deleteAllBtn').isDisabled(),true);
   assert.equal(await page.locator('#checklistsList button.danger').first().isDisabled(),true);
   assert.match(await page.locator('.btn-group').innerText(),/не полная резервная копия/);
   assert.match(await page.locator('#checklistsList').innerText(),/Не указана/);
   assert.match(await page.locator('#checklistsList').innerText(),/Нет пунктов — доля не определена/);
   await page.locator('#checklistsList button').filter({hasText:'Просмотр'}).first().click();
   assert.match(await page.locator('.modal').innerText(),/Отмечено пользователем/);
   assert.match(await page.locator('.modal').innerText(),/Не отмечено/);
   await page.locator('.modal .close-modal').click();
   const changed=await page.evaluate(a=>{const raw=JSON.stringify([{...a,totalPercent:75}]);localStorage.setItem('audit_registry_default',raw);return raw;},audit);
   const accept=d=>d.accept();page.on('dialog',accept);
   await page.locator('#auditsList button.danger').click();
   assert.equal(await page.evaluate(()=>localStorage.getItem('audit_registry_default')),changed);
   await page.evaluate(a=>localStorage.setItem('audit_registry_default',JSON.stringify([a,a])),audit);await page.reload();
   await page.locator('#auditsList button.danger').first().click();
   assert.equal(await page.evaluate(()=>JSON.parse(localStorage.getItem('audit_registry_default')).length),2);
   await page.evaluate(a=>localStorage.setItem('audit_registry_default',JSON.stringify([a])),audit);await page.reload();
   await page.locator('#auditsList button.danger').click();
   assert.equal(await page.evaluate(()=>localStorage.getItem('audit_registry_default')),'[]');
   assert.equal(await page.evaluate(()=>localStorage.getItem('checklist_sample_default')),'{"sample_0":true}');
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth+1),true);
   await page.goto(base+'/scm-platform/report-generator.html?type=checklist&name=empty');
   assert.match(await page.locator('#reportContent').innerText(),/Не определена: нет пунктов \(0\/0\)/);
   await page.goto(base+'/scm-platform/report-generator.html?type=checklist&name=sample');
   assert.match(await page.locator('#reportContent').innerText(),/Отмечено пользователем/);
   assert.match(await page.locator('#reportContent').innerText(),/Не отмечено/);
   assert.match(await page.locator('#reportContent').innerText(),/не подтверждают выполнение/);
   page.off('dialog',accept);await context.close();
  }
 } finally {if(browser)await browser.close();await new Promise(r=>server.close(r));}
});
