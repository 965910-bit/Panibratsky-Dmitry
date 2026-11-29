'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const http=require('node:http'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('playwright-core');
const root=path.resolve(__dirname,'..'),chrome=process.env.CHROME_PATH;if(!chrome)throw new Error('Set CHROME_PATH');
test('planner saves day without touching registry or shared planner and blocks stale overwrite',async()=>{
 const server=http.createServer((req,res)=>{const p=path.resolve(root,'.'+new URL(req.url,'http://local').pathname);if(!p.startsWith(root+path.sep)||!fs.existsSync(p)||!fs.statSync(p).isFile()){res.writeHead(404);return res.end()}res.setHeader('Content-Type',({'.html':'text/html; charset=utf-8','.css':'text/css','.js':'text/javascript'})[path.extname(p)]||'application/octet-stream');fs.createReadStream(p).pipe(res)});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));const base=`http://127.0.0.1:${server.address().port}`;let browser;
 try {browser=await chromium.launch({executablePath:chrome,headless:true,args:['--no-sandbox','--disable-dev-shm-usage',...JSON.parse(process.env.BROWSER_ARGS||'[]')]});
  for(const width of [390,1280]){
   const context=await browser.newContext({viewport:{width,height:844},serviceWorkers:'block'}),page=await context.newPage();await page.route('**/*',r=>r.request().url().startsWith(base+'/')?r.continue():r.abort());await page.goto(base+'/scm-platform/planner.html');
   const seed=await page.evaluate(()=>{const date=new Date().toISOString().slice(0,10),key='daily_planner_default_'+date,day=JSON.stringify({events:[],tasks:[],frogTaskId:null,elephantTaskId:null,memo:'before'}),shared=JSON.stringify({[date]:[{id:'t',text:'from shared',source:'registry',originalId:'r',category:'Поручения',extra:'keep'}]}),registry='[{"id":"r","status":"progress"}]';localStorage.setItem(key,day);localStorage.setItem('scm_planner_tasks_v5_default',shared);localStorage.setItem('tasks_registry_default',registry);return{key,day,shared,registry}});await page.reload();
   let dialogs=[];page.on('dialog',d=>{dialogs.push(d.message());return d.accept()});assert.equal(await page.locator('#syncWithRegistryBtn').isDisabled(),true);
   await page.locator('#memoText').evaluate(e=>e.value='saved');await page.locator('#saveAllBtn').click();
   assert.equal(await page.evaluate(key=>JSON.parse(localStorage.getItem(key)).memo,seed.key),'saved');assert.equal(await page.evaluate(()=>localStorage.getItem('scm_planner_tasks_v5_default')),seed.shared);assert.equal(await page.evaluate(()=>localStorage.getItem('tasks_registry_default')),seed.registry);
   await page.evaluate(key=>localStorage.setItem(key,'{"events":[],"tasks":[],"memo":"external"}'),seed.key);await page.locator('#memoText').evaluate(e=>e.value='stale');await page.locator('#saveAllBtn').click();
   assert.match(dialogs.at(-1),/Сохранение отменено/);assert.equal(await page.evaluate(key=>JSON.parse(localStorage.getItem(key)).memo,seed.key),'external');assert.equal(await page.evaluate(()=>localStorage.getItem('scm_planner_tasks_v5_default')),seed.shared);
   await context.close();
  }
 } finally {if(browser)await browser.close();await new Promise(r=>server.close(r));}
});
