'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const http=require('node:http'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('playwright-core');
const root=path.resolve(__dirname,'..'),chrome=process.env.CHROME_PATH;
if(!chrome)throw new Error('Set CHROME_PATH');

test('section import validates and confirms replacement without stacking handlers on re-entry',async()=>{
 const server=http.createServer((req,res)=>{
  const p=path.resolve(root,'.'+new URL(req.url,'http://local').pathname);
  if(!p.startsWith(root+path.sep)||!fs.existsSync(p)||!fs.statSync(p).isFile()){res.writeHead(404);return res.end();}
  res.setHeader('Content-Type',({'.html':'text/html; charset=utf-8','.css':'text/css','.js':'text/javascript','.json':'application/json'})[path.extname(p)]||'application/octet-stream');fs.createReadStream(p).pipe(res);
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));const base=`http://127.0.0.1:${server.address().port}`;let browser;
 try {
  browser=await chromium.launch({executablePath:chrome,headless:true,args:['--no-sandbox','--disable-dev-shm-usage',...JSON.parse(process.env.BROWSER_ARGS||'[]')]});
  for(const width of [390,1280]) {
   const context=await browser.newContext({viewport:{width,height:844},serviceWorkers:'block'}),page=await context.newPage();
   await page.route('**/*',r=>r.request().url().startsWith(base+'/')?r.continue():r.abort());
   await page.goto(base+'/cabinet.html');await page.locator('#loginBtn').click();
   await page.locator('#logoutBtn').click();await page.locator('#loginBtn').click();
   await page.evaluate(()=>localStorage.setItem('subscribers','[{"email":"old@example.com"}]'));
   await page.locator('[data-tab="subscribers"]').click();
   let dialogs=[];page.on('dialog',d=>{dialogs.push({type:d.type(),message:d.message()});return d.accept();});
   await page.locator('#importSubscribersFile').setInputFiles({name:'bad.json',mimeType:'application/json',buffer:Buffer.from('[null]')});
   await page.waitForFunction(()=>document.querySelector('#importSubscribersFile').value==='');
   await page.waitForTimeout(200);assert.equal(await page.evaluate(()=>localStorage.getItem('subscribers')),'[{"email":"old@example.com"}]');assert.equal(dialogs.length,1);assert.match(dialogs[0].message,/отменён/);
   dialogs=[];
   await page.locator('#importSubscribersFile').setInputFiles({name:'good.json',mimeType:'application/json',buffer:Buffer.from('[{"email":"new@example.com"}]')});
   await page.waitForFunction(()=>localStorage.getItem('subscribers')==='[{"email":"new@example.com"}]');
   assert.equal(dialogs.filter(x=>x.type==='confirm').length,1);assert.match(dialogs[0].message,/Заменить раздел/);
   assert.match(await page.locator('#subscribersList').innerText(),/new@example.com/);
   assert.equal(await page.locator('#importAllBtn').isDisabled(),true);
   await context.close();
  }
 } finally {if(browser)await browser.close();await new Promise(r=>server.close(r));}
});
