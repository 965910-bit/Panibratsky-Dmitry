'use strict';
// All local UI pages; external services and analytics are blocked.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const http=require('node:http'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('playwright-core');
const root=path.resolve(__dirname,'..'),chrome=process.env.CHROME_PATH;
if(!chrome)throw new Error('Set CHROME_PATH');
// Include public pages AND intentionally noindex local tools, not just the sitemap.
// Search-engine ownership verification files are plain text and have no UI.
const rootPages=fs.readdirSync(root).filter(name=>name.endsWith('.html')&&!/^(?:google4d160d44d70a9cf5|yandex_108fc8ce05da4c6d)\.html$/.test(name));
const platformPages=fs.readdirSync(path.join(root,'scm-platform')).filter(name=>name.endsWith('.html')).map(name=>'scm-platform/'+name);
const pages=[...rootPages,...platformPages].sort();
test('public pages and local tools fit mobile, tablet and desktop viewport without document overflow',async()=>{
 const server=http.createServer((req,res)=>{
  const p=path.resolve(root,'.'+new URL(req.url,'http://local').pathname);
  if(!p.startsWith(root+path.sep)||!fs.existsSync(p)||!fs.statSync(p).isFile()){res.writeHead(404);return res.end();}
  const ext=path.extname(p),type={'.html':'text/html; charset=utf-8','.js':'text/javascript','.css':'text/css','.json':'application/json','.svg':'image/svg+xml'}[ext]||'application/octet-stream';
  res.writeHead(200,{'Content-Type':type});fs.createReadStream(p).pipe(res);
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const base=`http://127.0.0.1:${server.address().port}`;
 const browser=await chromium.launch({executablePath:chrome,headless:true,args:['--no-sandbox','--disable-dev-shm-usage',...JSON.parse(process.env.BROWSER_ARGS||'[]')]});
 const errors=[];
 try{
  for(const width of [320,375,768,1440]){
   const ctx=await browser.newContext({viewport:{width,height:850},serviceWorkers:'block'}),page=await ctx.newPage();
   await page.route('**/*',r=>r.request().url().startsWith(base+'/')?r.continue():r.abort());
   for(const file of pages){
    try{
     const response=await page.goto(`${base}/${file}`,{waitUntil:'load',timeout:30000}); // 'load': domcontentloaded can fire before the stylesheet is applied
     if(!response||response.status()!==200){errors.push(`${file}@${width}: unavailable`);continue;}
     await page.evaluate(()=>{for(const d of document.querySelectorAll('details'))d.open=true;});
     const result=await page.evaluate(()=>({width:document.documentElement.clientWidth,scroll:document.documentElement.scrollWidth, offenders:[...document.querySelectorAll('body *')].filter(e=>{const r=e.getBoundingClientRect();return r.width>0 && r.right>innerWidth+1 }).slice(-12).map(e=>e.tagName+'.'+String(e.className).slice(0,80)+' '+Math.round(e.getBoundingClientRect().right)), inner:[...document.querySelectorAll('body *')].filter(e=>e.clientWidth>0 && e.scrollWidth>e.clientWidth+3 && getComputedStyle(e).overflowX==='visible').slice(-12).map(e=>e.tagName+'.'+String(e.className).slice(0,80)+' '+e.clientWidth+'/'+e.scrollWidth)}));
     if(result.scroll>result.width+1)errors.push(`${file}@${width}: ${result.scroll}px ${result.offenders.join(' | ')} inner=${result.inner.join(' | ')}`);
    }catch(e){errors.push(`${file}@${width}: load failed`);}
   }
   if(width===320 || width===1440){
    await page.goto(`${base}/scm-toolkit-guide.html`);
    assert.equal(await page.locator('[data-wiki-topic]:visible').count(),118);
    await page.getByLabel('Найти инструмент или задачу').fill('срок окупаемости');
    assert((await page.locator('[data-wiki-topic]:visible').count())>0);
    assert.match(await page.locator('#wiki-search-status').innerText(),/Показано ссылок указателя/);
    await page.getByLabel('Найти инструмент или задачу').fill('<img src=x>');
    assert.equal(await page.locator('#wiki-search-empty').isVisible(),true);
    await page.getByLabel('Найти инструмент или задачу').clear();
    assert.equal(await page.locator('[data-wiki-topic]:visible').count(),118);
   }
   await ctx.close();
  }
 }finally{await browser.close();await new Promise(r=>server.close(r));}
 assert.deepEqual(errors,[],errors.join('\n'));
});
