'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const http=require('node:http'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('playwright-core');
const root=path.resolve(__dirname,'..'),chrome=process.env.CHROME_PATH;
if(!chrome)throw new Error('Set CHROME_PATH');

test('PWA cabinet login, list, editor CRUD and logout work on mobile and desktop',async()=>{
 const server=http.createServer((req,res)=>{
  const p=path.resolve(root,'.'+new URL(req.url,'http://local').pathname);
  if(!p.startsWith(root+path.sep)||!fs.existsSync(p)||!fs.statSync(p).isFile()){res.writeHead(404);return res.end();}
  res.setHeader('Content-Type',({'.html':'text/html; charset=utf-8','.css':'text/css','.js':'text/javascript','.json':'application/json','.png':'image/png'})[path.extname(p)]||'application/octet-stream');fs.createReadStream(p).pipe(res);
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));const base=`http://127.0.0.1:${server.address().port}`;let browser;
 try {
  browser=await chromium.launch({executablePath:chrome,headless:true,args:['--no-sandbox','--disable-dev-shm-usage',...JSON.parse(process.env.BROWSER_ARGS||'[]')]});
  for(const width of [390,1280]) {
   const context=await browser.newContext({viewport:{width,height:844},serviceWorkers:'block'}),page=await context.newPage();
   await page.route('**/*',r=>r.request().url().startsWith(base+'/')?r.continue():r.abort());
   await page.goto(base+'/cabinet.html');
   // 1. login with the seeded demo account
   await page.locator('#loginOverlay.active').waitFor();
   await page.locator('#loginEmail').fill('redactor@scm-news.ru');
   await page.locator('#loginPass').fill('redactor123');
   await page.locator('#loginBtn').click();
   await page.locator('#listView.active').waitFor();
   const seeded=await page.locator('#artList tr').count();
   assert.ok(seeded>=5,'seeded articles render: '+seeded);
   // 2. create a new material through the editor
   await page.locator('#newArtBtn').click();
   await page.locator('#editorView.active').waitFor();
   const title='Тестовый материал '+width;
   await page.locator('#artTitle').fill(title);
   await page.locator('#artBody').fill('Достаточно длинный текст материала для проверки сохранения в локальном хранилище кабинета.');
   await page.locator('#saveArtBtn').click();
   await page.locator('#listView.active').waitFor();
   await page.getByText(title,{exact:false}).first().waitFor();
   // 3. edit it: row action opens the editor prefilled
   const row=page.locator('#artList tr',{hasText:title});
   await row.locator('[data-act="edit"]').click();
   await page.locator('#editorView.active').waitFor();
   await page.locator('#artTitle').fill(title+' (upd)');
   await page.locator('#saveArtBtn').click();
   await page.locator('#listView.active').waitFor();
   await page.getByText(title+' (upd)',{exact:false}).first().waitFor();
   // 4. publish toggle (new material starts as a draft)
   const row2=page.locator('#artList tr',{hasText:title+' (upd)'});
   await row2.locator('[data-act="toggle"]').click();
   await page.waitForTimeout(150);
   // 5. delete with confirmation
   page.once('dialog',d=>d.accept());
   const row3=page.locator('#artList tr',{hasText:title+' (upd)'});
   await row3.locator('[data-act="del"]').click();
   await page.waitForTimeout(250);
   assert.equal(await page.locator('#artList tr',{hasText:title+' (upd)'}).count(),0);
   // 6. logout returns to the login overlay
   await page.locator('#logoutBtn').click();
   await page.locator('#loginOverlay.active').waitFor();
   await context.close();
  }
 } finally {if(browser)await browser.close();await new Promise(r=>server.close(r));}
});
