'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const http=require('node:http'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('playwright-core');
const root=path.resolve(__dirname,'..'),chrome=process.env.CHROME_PATH;
if(!chrome)throw new Error('Set CHROME_PATH');
test('task edits preserve planner and refuse stale or duplicate records',async()=>{
 const server=http.createServer((req,res)=>{
  const p=path.resolve(root,'.'+new URL(req.url,'http://local').pathname);
  if(!p.startsWith(root+path.sep)||!fs.existsSync(p)||!fs.statSync(p).isFile()){res.writeHead(404);return res.end();}
  res.setHeader('Content-Type',({'.html':'text/html; charset=utf-8','.css':'text/css','.js':'text/javascript'})[path.extname(p)]||'application/octet-stream');fs.createReadStream(p).pipe(res);
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));const base=`http://127.0.0.1:${server.address().port}`;let browser;
 try {
  browser=await chromium.launch({executablePath:chrome,headless:true,args:['--no-sandbox','--disable-dev-shm-usage',...JSON.parse(process.env.BROWSER_ARGS||'[]')]});
  for(const width of [390,1280]) {
   const context=await browser.newContext({viewport:{width,height:844},serviceWorkers:'block'}),page=await context.newPage();
   await page.route('**/*',r=>r.request().url().startsWith(base+'/')?r.continue():r.abort());await page.goto(base+'/scm-platform/tasks-registry.html');
   const task={id:'a',text:'Исходное',assignee:'А',status:'new',priority:'high'};
   const planner='{"backlog":[{"source":"registry","text":"сохранить"}]}';
   await page.evaluate(({task,planner})=>{localStorage.setItem('tasks_registry_default',JSON.stringify([task]));localStorage.setItem('scm_planner_tasks_v5_default',planner);},{task,planner});await page.reload();
   const accept=d=>d.accept();page.on('dialog',accept);
   await page.getByRole('button',{name:'Редактировать поручение'}).click();await page.locator('#taskText').fill('Исправлено');await page.locator('#modalSaveBtn').click();
   assert.equal(await page.evaluate(()=>JSON.parse(localStorage.getItem('tasks_registry_default'))[0].text),'Исправлено');assert.equal(await page.evaluate(()=>localStorage.getItem('scm_planner_tasks_v5_default')),planner);
   await page.getByRole('button',{name:'Редактировать поручение'}).click();await page.locator('#taskText').fill('Устарело');
   const external=JSON.stringify([{...task,text:'Другая вкладка'}]);await page.evaluate(raw=>localStorage.setItem('tasks_registry_default',raw),external);
   await page.locator('#modalSaveBtn').click();assert.equal(await page.evaluate(()=>localStorage.getItem('tasks_registry_default')),external);assert.equal(await page.locator('#taskModal').isVisible(),true);
   await page.locator('#modalCancelBtn').click();await page.evaluate(task=>localStorage.setItem('tasks_registry_default',JSON.stringify([task,task])),task);await page.reload();
   await page.getByRole('button',{name:'Удалить поручение'}).first().click();assert.equal(await page.evaluate(()=>JSON.parse(localStorage.getItem('tasks_registry_default')).length),2);
   assert.equal(await page.evaluate(()=>localStorage.getItem('scm_planner_tasks_v5_default')),planner);
   page.off('dialog',accept);await context.close();
  }
 } finally {if(browser)await browser.close();await new Promise(r=>server.close(r));}
});
