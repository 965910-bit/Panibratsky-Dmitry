'use strict';
const test=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');

test('paused legacy loader has no side effects regardless of old choice or storage failure',()=>{
 const loader=fs.readFileSync('js/analytics-consent.js','utf8');
 for (const choice of [null,'yes','no','unexpected']) for (const blocked of [false,true]) {
  const effects=[]; const data=new Map(choice===null?[]:[['scm_analytics_choice_v1',choice]]);
  const operation=(name,fn)=>(...args)=>{effects.push(name);if(blocked) throw Error('synthetic storage failure');return fn(...args);};
  const localStorage={getItem:operation('read',key=>data.get(key)??null),
    setItem:operation('write',(key,value)=>data.set(key,value)),removeItem:operation('remove',key=>data.delete(key))};
  const ym=()=>effects.push('ym'), gtag=()=>effects.push('gtag');
  const window={ym,gtag,dataLayer:[]};
  const document={createElement:()=>{effects.push('createElement');return {};},
    head:{appendChild:()=>effects.push('appendHead')},body:{append:()=>effects.push('appendBody')}};
  assert.doesNotThrow(()=>vm.runInNewContext(loader,{window,document,localStorage,location:{reload:()=>effects.push('reload')}}));
  assert.deepEqual(effects,[],`${choice}/${blocked}`);
  assert.equal(data.get('scm_analytics_choice_v1')??null,choice);
  assert.equal(window.ym,ym);assert.equal(window.gtag,gtag);assert.deepEqual(window.dataLayer,[]);
 }
});

test('public analytics guides have no user input controls or active analytics loaders',()=>{
 for(const page of ['scm-problems.html','scm-network-operations.html','scm-warehouse-equipment.html']){
  const html=fs.readFileSync(page,'utf8');
  assert.doesNotMatch(html,/<script\b[^>]*src=["'][^"']*js\/(?:analytics-consent|visitor-events)\.js/i,page);
  assert.doesNotMatch(html,/<(?:form|input|textarea|select)\b|\bcontenteditable\s*=/i,page);
 }
});

test('analytics documentation distinguishes the candidate pause from old tabs and restart',()=>{
 const readme=fs.readFileSync('README.md','utf8');
 assert.match(readme,/временная пауза аналитики/i);
 assert.match(readme,/`js\/analytics-consent\.js`/);
 assert.match(readme,/`js\/visitor-events\.js`/);
 assert.match(readme,/отказ в одной вкладке не останавливал события в другой/);
 assert.match(readme,/искусственной ошибке записи/);
 assert.match(readme,/не является безопасным возобновлением/);
 assert.match(readme,/прежний выбор не читается и не изменяется/);
 assert.match(readme,/не расширять сбор/i);
 assert.match(readme,/analytics-ga4-delivery-test\.yml/);
 assert.match(readme,/может отправить тестовые события в реальный GA4/);
 assert.match(readme,/расписания отчётов GA4/);
 assert.doesNotMatch(readme,/Firebase и динамические аналитические теги остаются внешними/);
});
