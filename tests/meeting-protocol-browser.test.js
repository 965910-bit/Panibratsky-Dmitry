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
   await page.evaluate(seed=>{localStorage.setItem('meeting_protocols_default',JSON.stringify([seed]));localStorage.setItem('tasks_registry_default','[{"id":"existing","text":"Задача","status":"new"}]');localStorage.setItem('scm_planner_tasks_v5_default','{"old":[]}');localStorage.setItem('meeting_protocols_other','[{"id":"other"}]');},seed);
   await page.reload();
   const before=await page.evaluate(()=>Object.fromEntries(Object.entries(localStorage).filter(([k])=>/^(meeting_protocols|tasks_registry|scm_planner_tasks_v5)_/.test(k))));
   assert.equal(await page.getByRole('button',{name:'Редактировать протокол'}).isEnabled(),true);
   await page.getByRole('button',{name:'Просмотр протокола'}).click();
   assert.match(page.url(),/meeting-protocol\.htm\?view=saved/);
   // Navigation can expose the form before its initialization has loaded the saved data.
   await page.waitForFunction(value=>document.getElementById('agenda')?.value===value,seed.agenda);
   assert.equal(await page.locator('#agenda').inputValue(),seed.agenda);
   assert.equal(await page.locator('#salesForecast').inputValue(),'Прогноз');
   assert.equal(await page.locator('#sopBlock').isVisible(),true);
   assert.equal(await page.locator('#branchSelector').isDisabled(),true);
   assert.equal(await page.locator('#saveProtocolBtn').isDisabled(),true);
   assert.equal(await page.locator('#decisionsContainer input').count(),5);
   assert.equal(await page.locator('#decisionsContainer input').nth(2).inputValue(),'Решение <b>');
   assert.equal(await page.locator('#decisionsContainer input').nth(2).isDisabled(),true);
   assert.match(await page.locator('#openTasksContainer').innerText(),/не является снимком/);
   assert.deepEqual(await page.evaluate(()=>Object.fromEntries(Object.entries(localStorage).filter(([k])=>/^(meeting_protocols|tasks_registry|scm_planner_tasks_v5)_/.test(k)))),before);
   page.once('dialog',dialog=>dialog.accept());
   await page.goto(base+'/scm-platform/meeting-protocol.htm?view=missing');
   assert.equal(await page.locator('#protocolForm').isHidden(),true);
   assert.deepEqual(await page.evaluate(()=>Object.fromEntries(Object.entries(localStorage).filter(([k])=>/^(meeting_protocols|tasks_registry|scm_planner_tasks_v5)_/.test(k)))),before);
   await page.goto(base+'/scm-platform/meetings-list.html');
   await page.getByRole('button',{name:'Редактировать протокол'}).click();
   // The form exists before edit initialization loads the record and locks its branch.
   await page.waitForFunction(value=>document.getElementById('agenda')?.value===value && document.getElementById('branchSelector')?.disabled===true,seed.agenda);
   assert.equal(await page.locator('#branchSelector').isDisabled(),true);
   await page.locator('#agenda').fill('Изменённая повестка');
   const acceptDialogs=d=>d.accept();page.on('dialog',acceptDialogs);
   await page.locator('#saveProtocolBtn').click();
   const updated=await page.evaluate(()=>JSON.parse(localStorage.getItem('meeting_protocols_default')));
   assert.equal(updated.length,1); assert.equal(updated[0].id,'saved'); assert.equal(updated[0].agenda,'Изменённая повестка');
   assert.equal(updated[0].salesForecast,'Прогноз');
   assert.equal(await page.locator('#saveProtocolBtn').isDisabled(),true);
   page.off('dialog',acceptDialogs);
   assert.equal(await page.evaluate(()=>localStorage.getItem('tasks_registry_default')),before.tasks_registry_default);
   assert.equal(await page.evaluate(()=>localStorage.getItem('scm_planner_tasks_v5_default')),before.scm_planner_tasks_v5_default);
   // An external change after opening causes a conflict and no overwrite.
   await page.goto(base+'/scm-platform/meeting-protocol.htm?edit=saved');
   await page.locator('#agenda').fill('Устаревшая правка');
   const concurrent=JSON.stringify([{...updated[0],agenda:'Из другой вкладки'}]);
   await page.evaluate(v=>localStorage.setItem('meeting_protocols_default',v),concurrent);
   page.on('dialog',acceptDialogs);
   await page.locator('#saveProtocolBtn').click();
   page.off('dialog',acceptDialogs);
   assert.equal(await page.evaluate(()=>localStorage.getItem('meeting_protocols_default')),concurrent);
   assert.equal(await page.evaluate(()=>localStorage.getItem('tasks_registry_default')),before.tasks_registry_default);
   assert.equal(await page.locator('#saveProtocolBtn').isDisabled(),true);
   // Simulate a failure writing the planner after the protocol and task registry were saved.
   await page.goto(base+'/scm-platform/meeting-protocol.htm');
   await page.locator('#addDecisionBtn').click();
   await page.locator('#decisionsContainer input[data-field="decided"]').fill('Новое решение');
   await page.locator('#decisionsContainer input[data-field="decided"]').blur();
   await page.evaluate(()=>{const original=Storage.prototype.setItem;Storage.prototype.setItem=function(k,v){if(k==='scm_planner_tasks_v5_default')throw new Error('simulated quota');return original.call(this,k,v);};});
   let message='';page.once('dialog',d=>{message=d.message();return d.accept();});
   await page.locator('#saveProtocolBtn').click();
   assert.match(message,/могли уже записаться/);
   assert.equal(await page.locator('#saveProtocolBtn').isDisabled(),true);
   assert.equal(await page.evaluate(()=>JSON.parse(localStorage.getItem('meeting_protocols_default')).length),2);
   assert.equal(await page.evaluate(()=>JSON.parse(localStorage.getItem('tasks_registry_default')).length),2);
   // A stale list must not delete an externally changed record; duplicates are refused too.
   await page.goto(base+'/scm-platform/meetings-list.html');
   const stale=await page.evaluate(()=>localStorage.getItem('meeting_protocols_default'));
   const changed=await page.evaluate(()=>{const rows=JSON.parse(localStorage.getItem('meeting_protocols_default'));rows[0].agenda='Внешнее изменение';const value=JSON.stringify(rows);localStorage.setItem('meeting_protocols_default',value);return value;});
   page.on('dialog',acceptDialogs);
   await page.getByRole('button',{name:'Удалить протокол'}).first().click();
   assert.equal(await page.evaluate(()=>localStorage.getItem('meeting_protocols_default')),changed);
   assert.notEqual(changed,stale);
   await page.evaluate(seed=>localStorage.setItem('meeting_protocols_default',JSON.stringify([seed,seed])),seed);
   await page.reload();
   await page.getByRole('button',{name:'Удалить протокол'}).first().click();
   assert.equal(await page.evaluate(()=>JSON.parse(localStorage.getItem('meeting_protocols_default')).length),2);
   await page.evaluate(seed=>localStorage.setItem('meeting_protocols_default',JSON.stringify([seed])),seed);
   await page.reload();
   await page.getByRole('button',{name:'Удалить протокол'}).click();
   assert.equal(await page.evaluate(()=>localStorage.getItem('meeting_protocols_default')),'[]');
   assert.equal(await page.evaluate(()=>JSON.parse(localStorage.getItem('tasks_registry_default')).length),2);
   page.off('dialog',acceptDialogs);
   await context.close();
  }
 } finally {if(browser)await browser.close();await new Promise(r=>server.close(r));}
});
