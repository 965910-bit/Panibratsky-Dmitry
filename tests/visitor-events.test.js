'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const install = require('../js/visitor-events.js');
function setup() {
  const callbacks = {}; const calls = [];
  const doc = {addEventListener: (type, fn) => callbacks[type] = fn};
  install(doc, {ym: (...x) => calls.push(['ym', ...x]), gtag: (...x) => calls.push(['gtag', ...x])}, {href:'https://scm-news.ru/career.html', hostname:'scm-news.ru', origin:'https://scm-news.ru'});
  function click(href, options={}) {
    const link = href ? {getAttribute: () => href} : null;
    callbacks.click({button: options.button ?? 0, defaultPrevented: !!options.prevented, target: {closest: selector => selector === '#print-checklist' ? (options.print ? {} : null) : link}});
  }
  return {calls, click};
}
test('fixed allowlisted events are sent without input or url', () => {
  const {click, calls} = setup();
  click('mailto:dmitry@example.com?subject=private');
  assert.deepEqual(calls, [['ym',108401876,'reachGoal','contact_email_click'], ['gtag','event','contact_email_click']]);
  calls.length=0; click('/scm-review-questions.html?secret=hello');
  assert.deepEqual(calls, [['ym',108401876,'reachGoal','interest_checklist'], ['gtag','event','interest_checklist']]);
});
test('classifies approved actions while avoiding existing PDF handler', () => {
  const {click, calls} = setup();
  for (const [href, expected] of [['tel:+79825810787','contact_phone_click'],['https://surgut.hh.ru/resume/33d5f7abff115bad460039ed1f7166544f5263','resume_click_hh'],['https://t.me/LogisticaandSupplyChain','channel_telegram_click'],['https://set.ki/EYUBwz5','setka_profile_click'],['https://m.tenchat.ru/u/3CguEuQy','tenchat_profile_click'],['https://setka.ru/communities/01a15b2e-dfa8-7b4d-9059-6b74529f0ac3','setka_community_click'],['https://setka.ru/communities/01a19c5c-b9c8-7a87-b08c-60a87d8f6049/','setka_channel_click'],['/scm-academy.html','interest_academy'],['/expertise.html#corporate-training','corporate_training_click'],['/#book','interest_book']]) {
    calls.length=0; click(href); assert.equal(calls[0][3], expected);
  }
  calls.length=0; click('/documents/gerasimov-presentation.pdf'); click('https://other.example/'); click('#contact');
  assert.equal(calls.length,0);
  click(null, {print:true}); assert.equal(calls[0][3], 'checklist_print_click');
});
test('ignored events do not block clicks or fire goals', () => {
  const {click, calls} = setup(); click('/career.html',{button:2}); click('/career.html',{prevented:true});
  assert.equal(calls.length,0);
});
test('browser deployment registers one set of handlers', () => {
  const listeners=[]; const window={document:{addEventListener(type){listeners.push(type);}},location:{href:'https://scm-news.ru/'}};
  vm.runInNewContext(fs.readFileSync('js/visitor-events.js','utf8'),{window,URL});
  assert.deepEqual(listeners,['click','submit','change']);
});

test('invalid, unrelated and deceptive links never become events', () => {
  const {click, calls} = setup();
  for (const href of ['https://surgut.hh.ru.evil.example/resume/33d5f7abff115bad460039ed1f7166544f5263',
    'https://m.tenchat.ru/u/3CguEuQy-other', 'https://m.tenchat.ru.evil.example/u/3CguEuQy', 'https://t.me/another_channel', 'https://dzen.ru/id/other', 'javascript:alert(1)',
    '/vizitka.html', '/scm-review-questions.html.evil', 'https://elsewhere.example/career.html']) click(href);
  assert.deepEqual(calls, []);
});
test('counter failure is isolated; event handlers never cancel navigation', () => {
  let handler, calls=[];
  install({addEventListener: (type, fn) => { if (type === 'click') handler=fn; }}, {ym() {throw new Error('blocked');}, gtag: (...x) => calls.push(x)}, {href:'https://scm-news.ru/',hostname:'scm-news.ru',origin:'https://scm-news.ru'});
  const link = {getAttribute: () => '/career.html'};
  const event = {button:0,target:{closest: q => q==='a[href]' ? link : null},preventDefault(){throw new Error('must not cancel navigation');}};
  assert.doesNotThrow(() => handler(event));
  assert.deepEqual(calls,[['event','interest_career']]);
});
test('sitemap pages use consent tracking except explicit privacy-preserving exceptions', () => {
  const urls=[...fs.readFileSync('sitemap.xml','utf8').matchAll(/<loc>([^<]+)<\/loc>/g)];
  const pages=new Set(urls.map(m=>new URL(m[1]).pathname.slice(1) || 'index.html'));
  for (const filename of fs.readdirSync('.').filter(f => f.endsWith('.html'))) {
    const html=fs.readFileSync(filename,'utf8');
    const count=(name)=>html.split('src="js/'+name+'.js"').length - 1;
    const untracked = ['kontur-360.html','rop-calculator.html','demurrage-calculator.html','auditor.html','scm-search-console.html','scm-search-console-privacy.html','scm-search-console-terms.html'];
    const tracked = pages.has(filename) && !untracked.includes(filename);
    assert.equal(count('analytics-consent'),tracked ? 1 : 0,filename);
    assert.equal(count('visitor-events'),tracked ? 1 : 0,filename);
    if (filename === 'kontur-360.html') {
      assert.ok(pages.has(filename), 'product remains in the sitemap');
      assert.match(html, /script-src 'none'/);
    }
    if (pages.has(filename)) assert.doesNotMatch(html,/mc\.yandex\.ru\/metrika\/tag\.js|googletagmanager\.com\/gtag\/js|mc\.yandex\.ru\/watch\//);
  }
});

 test('tool attempts and diagnostic start send fixed events without inputs', () => {
  const callbacks={}, calls=[]; const doc={addEventListener:(type,fn)=>callbacks[type]=fn};
  install(doc,{ym:(...args)=>calls.push(args)}, {href:'https://scm-news.ru/inventory-turnover-calculator.html',hostname:'scm-news.ru'});
  callbacks.submit({target:{matches:s=>s==='form[data-inventory-tool]'}});
  assert.deepEqual(calls, [[108401876,'reachGoal','calculator_calculate']]);
  const diagnostic={}, events=[];
  install({addEventListener:(type,fn)=>diagnostic[type]=fn},{ym:(...args)=>events.push(args)}, {href:'https://scm-news.ru/scm-diagnostic.html',hostname:'scm-news.ru'});
  const target={closest:s=>s==='#scm-checklist select' ? {} : null, get value(){throw Error('must not read answer')}};
  diagnostic.change({target}); diagnostic.change({target});
  assert.deepEqual(events, [[108401876,'reachGoal','diagnostic_start']]);
 });
 test('calculator button records only an attempt', () => {
  let handler; const calls=[];
  install({addEventListener:(type,fn)=>{if(type==='click') handler=fn;}},{ym:(...args)=>calls.push(args)}, {href:'https://scm-news.ru/calculators.html',hostname:'scm-news.ru'});
  handler({button:0,target:{closest:s=>s==='button.calculate-btn'?{}:null}});
  assert.deepEqual(calls,[[108401876,'reachGoal','calculator_calculate']]);
 });

test('home provides distinct user channels used by the tracker', () => {
  const html=fs.readFileSync('index.html','utf8');
  for (const url of ['https://m.tenchat.ru/u/3CguEuQy','https://setka.ru/communities/01a15b2e-dfa8-7b4d-9059-6b74529f0ac3','https://setka.ru/communities/01a19c5c-b9c8-7a87-b08c-60a87d8f6049']) {
    assert.equal(html.split('href="'+url+'"').length - 1, 1, url);
  }
});

 test('future excerpt links send only the two fixed identifiers for same-origin URLs', () => {
  let handler; const calls=[];
  install({addEventListener:(type,fn)=>{if(type==='click') handler=fn;}},{ym:(...args)=>calls.push(args)}, {href:'https://scm-news.ru/',hostname:'scm-news.ru',origin:'https://scm-news.ru'});
  function click(href,goal) {
    const link={getAttribute:name=>name==='href'?href:name==='data-excerpt-goal'?goal:null};
    handler({button:0,target:{closest:selector=>selector==='a[href]'?link:null}});
  }
  click('/documents/future-book.pdf','book_excerpt_click');
  click('/documents/future-workbook.pdf','workbook_excerpt_click');
  click('https://evil.example/file','book_excerpt_click');
  click('/unrelated.pdf','not_an_approved_goal');
  click('/documents/gerasimov-presentation.pdf','book_excerpt_click');
  assert.deepEqual(calls,[[108401876,'reachGoal','book_excerpt_click'],[108401876,'reachGoal','workbook_excerpt_click']]);
 });

test('book interest has a working link to the existing book section', () => {
  const html=fs.readFileSync('index.html','utf8');
  assert.match(html, /<a href="\/#book">Об авторской книге/);
  assert.match(html, /id="book"/);
  const {click,calls}=setup();
  click('/#book');
  assert.equal(calls[0][3], 'interest_book');
});
