'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const http=require('node:http'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('playwright-core');
const root=path.resolve(__dirname,'..'),chrome=process.env.CHROME_PATH;
if(!chrome)throw new Error('Set CHROME_PATH');

test('meeting view displays the saved protocol without modifying tasks or other branches',async()=>{
 const server=http.createServer((req,res)=>{
  const name=decodeURIComponent(new URL(req.url,'http://local').pathname), p=path.resolve(root,'.'+name);
  if(!p.startsWith(root+path.sep)||!fs.existsSync(p)||!fs.statSync(p).isFile()){res.writeHead(404);return res.end();}
  const ext=path.extname(p);res.setHeader('Content-Type',({'.html':'text/html; charset=utf-8','.htm':'text/html; charset=utf-8','.js':'text/javascript','.css':'text/css'})[ext]||'application/octet-stream');fs.createReadStream(p).pipe(res);
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));const base=`http://127.0.0.1:${server.address().port}`;
 let browser;
 try {
  browser=await chromium.launch({executablePath:chrome,headless:true,args:['--no-sandbox','--disable-dev-shm-usage',...JSON.parse(process.env.BROWSER_ARGS||'[]')]});
  for(const width of [390,1280]) {
   const context=await browser.newContext({viewport:{width,height:844},serviceWorkers:'block'}),page=await context.newPage();
   await page.route('**/*',r=>r.request().url().startsWith(base+'/')?r.continue():r.abort());
   await page.goto(base+'/scm-platform/meetings-list.html');
   const seed={id:'saved',type:'sop',date:'2025-06-05',time:'10:10',chairperson:'Председатель',attendees:'Участник',agenda:'Повестка <img src=x>',salesForecast:'Прогноз',decisions:[{listened:'Данные',spoke:'Команда',decided:'Решение <b>',assignee:'Ответственный',dueDate:'2025-07-01'}]};
   await page.evaluate(seed=>{localStorage.setItem('meeting_protocols_default',JSON.stringify([seed]));localStorage.setItem('tasks_registry_default','[{"id":"existing","text":"Задача","status":"new"}]');localStorage.setItem('planner_tasks_default','{"old":[]}');localStorage.setItem('meeting_protocols_other','[{"id":"other"}]');},seed);
   await page.reload();
   const before=await page.evaluate(()=>Object.fromEntries(Object.entries(localStorage).filter(([k])=>/^(meeting_protocols|tasks_registry|planner_tasks)_/.test(k))));
   assert.equal(await page.getByRole('button',{name:'Редактирование временно недоступно'}).isDisabled(),true);
   await page.getByRole('button',{name:'Просмотр протокола'}).click();
   assert.match(page.url(),/meeting-protocol\.htm\?view=saved/);
   assert.equal(await page.locator('#agenda').inputValue(),seed.agenda);
   assert.equal(await page.locator('#salesForecast').inputValue(),'Прогноз');
   assert.equal(await page.locator('#sopBlock').isVisible(),true);
   assert.equal(await page.locator('#branchSelector').isDisabled(),true);
   assert.equal(await page.locator('#saveProtocolBtn').isDisabled(),true);
   assert.equal(await page.locator('#decisionsContainer input').count(),5);
   assert.equal(await page.locator('#decisionsContainer input').nth(2).inputValue(),'Решение <b>');
   assert.equal(await page.locator('#decisionsContainer input').nth(2).isDisabled(),true);
   assert.match(await page.locator('#openTasksContainer').innerText(),/не является снимком/);
   assert.deepEqual(await page.evaluate(()=>Object.fromEntries(Object.entries(localStorage).filter(([k])=>/^(meeting_protocols|tasks_registry|planner_tasks)_/.test(k)))),before);
   page.once('dialog',dialog=>dialog.accept());
   await page.goto(base+'/scm-platform/meeting-protocol.htm?view=missing');
   assert.equal(await page.locator('#protocolForm').isHidden(),true);
   assert.deepEqual(await page.evaluate(()=>Object.fromEntries(Object.entries(localStorage).filter(([k])=>/^(meeting_protocols|tasks_registry|planner_tasks)_/.test(k)))),before);
   await context.close();
  }
 } finally {if(browser)await browser.close();await new Promise(r=>server.close(r));}
});
