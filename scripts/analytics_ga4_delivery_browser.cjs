'use strict';
// Fixed test events and one explicitly selected non-key site click; no form data.
const {chromium}=require('playwright-core');
const MEASUREMENT='G-DM41FJYWX0';
const CLICK_OPERATION='ga4_project_click_test';
const CLICK_SELECTOR='details.resource-directory a[href="scm-problems.html"]';
const EVENTS={ga4_delivery_test:'scm_delivery_test',ga4_standard_delivery_test:'scm_delivery_standard_test',ga4_headed_delivery_test:'scm_delivery_headed_test',[CLICK_OPERATION]:'interest_problems'};
function hasHeadlessSignal(userAgent,brands=[]) {
 return /headlesschrome/i.test(userAgent)||brands.some(brand=>/headlesschrome/i.test(brand));
}
function isTestEvent(request,eventName=EVENTS.ga4_delivery_test) {
 const url=new URL(request.url());
 if(!Object.values(EVENTS).includes(eventName) || url.searchParams.get('tid')!==MEASUREMENT ||
    !(['www.google-analytics.com','region1.google-analytics.com','www.google.com','region1.google.com'].includes(url.hostname)) || url.pathname!=='/g/collect') return false;
 const payload=url.searchParams.toString()+'\n'+(request.postData()||'');
 return payload.split(/[&\n]/).some(field=>field==='en='+eventName);
}
module.exports={isTestEvent,hasHeadlessSignal,EVENTS,CLICK_OPERATION,CLICK_SELECTOR};
if(require.main===module)(async()=>{
 if(process.env.GITHUB_EVENT_NAME!=='workflow_dispatch'||process.env.GITHUB_REF!=='refs/heads/main'||process.env.GITHUB_REPOSITORY_ID!=='1102759388')throw Error('blocked');
 const operation=process.env.SCM_GA4_OPERATION||'ga4_delivery_test';
 if(!Object.hasOwn(EVENTS,operation))throw Error('invalid operation');
 const eventName=EVENTS[operation], debug=operation==='ga4_delivery_test', clickTest=operation===CLICK_OPERATION;
 const headed=operation==='ga4_headed_delivery_test'||clickTest;
 // Headed Chrome under Xvfb avoids a headless-only synthetic browser signal;
 // it does not spoof a visitor or guarantee that Google will process the hit.
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH,headless:!headed,args:['--no-sandbox','--disable-dev-shm-usage']});
 let collect=false, testEventCollect=false;
 try{
  const ctx=await browser.newContext({serviceWorkers:'block'});
  const page=await ctx.newPage();
  await page.route('**/*',route=>{
   const u=new URL(route.request().url());
   if (u.protocol==='https:' && (['scm-news.ru','www.googletagmanager.com','www.google-analytics.com','region1.google-analytics.com'].includes(u.hostname) || (['www.google.com','region1.google.com'].includes(u.hostname) && ['/g/collect','/ccm/collect'].includes(u.pathname))))return route.continue();
   return route.abort();
  });
  page.on('response',response=>{
   const u=new URL(response.url());
   if ((['www.google-analytics.com','region1.google-analytics.com','www.google.com','region1.google.com'].includes(u.hostname)) && u.pathname==='/g/collect' && response.status()>=200 && response.status()<300){
    collect=true;
    if(isTestEvent(response.request(),eventName))testEventCollect=true;
   }
  });
  await page.goto('https://scm-news.ru/',{waitUntil:'domcontentloaded',timeout:45000});
  if(headed){
   const signals=await page.evaluate(()=>({ua:navigator.userAgent,brands:(navigator.userAgentData?.brands||[]).map(x=>x.brand)}));
   if(hasHeadlessSignal(signals.ua,signals.brands)) throw Error('headed browser exposes headless signal');
  }
  await page.locator('[data-choice="yes"]').click();
  await page.waitForFunction(()=>typeof window.gtag==='function',{timeout:20000});
  if(clickTest){
   // Open a real site link. Cancel navigation at window bubble, after the
   // production document click handler, so the queued GA4 request can finish.
   await page.locator('details.resource-directory > summary').click();
   await page.evaluate(()=>window.addEventListener('click',event=>event.preventDefault(),{once:true}));
   await page.locator(CLICK_SELECTOR).click();
  } else {
   // Separate names make the debug and ordinary-path tests distinguishable.
   await page.evaluate(({name,debugMode})=>{
    if(debugMode) window.gtag('event',name,{debug_mode:true});
    else window.gtag('event',name);
   },{name:eventName,debugMode:debug});
  }
  await page.waitForTimeout(12000);
  console.log('::notice title=GA4 browser::test_queued=true; collect_http_success_observed='+collect+'; test_event_http_success_observed='+testEventCollect+'; expected_stream_only=true; debug_mode='+debug+'; headed='+headed+'; yandex_blocked=true; project_test_click='+clickTest);
  if(!testEventCollect) throw Error('synthetic event delivery not confirmed');
 } finally {await browser.close();}
})().catch(()=>{console.error('::error title=GA4 browser::browser_test_failed_or_uncertain; do_not_retry_blindly');process.exitCode=1;});
