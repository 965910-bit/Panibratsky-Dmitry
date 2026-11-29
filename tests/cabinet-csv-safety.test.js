'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const page=fs.readFileSync('cabinet.html','utf8');
function fn(name) {
 const m=page.match(new RegExp(`^    function ${name}\\([^\\n]*\\) \\{[\\s\\S]*?\\n    \\}`, 'm'));assert.ok(m,name);return m[0];
}
test('cabinet CSV encodes all cells as text and correctly quotes commas, quotes and newlines',()=>{
 const ctx={};vm.createContext(ctx);vm.runInContext(fn('csvTextCell')+'\n'+fn('csvForViewing'),ctx);
 for(const text of ['=1+1','+123','-123','@SUM(A1:A2)','\t=2','\r=2','\n=2','＝1+1','  =2']) assert.equal(ctx.csvTextCell(text),`"'${text}"`);
 assert.equal(ctx.csvTextCell('A",=1\r\nB'),`"'A"",=1\r\nB"`);
 assert.equal(ctx.csvTextCell(null),`"'"`);
 assert.equal(ctx.csvForViewing([['a','b'],['x,y','z']]),`"'a","'b"\r\n"'x,y","'z"`);
 assert.equal((page.match(/const csv = csvForViewing\(csvRows\)/g)||[]).length,4);
 assert.match(page,/не открывайте недоверенные данные как формулы/);
});
test('email subscriber CSV preserves invalid timestamp instead of throwing',()=>{
 let result;const ctx={getData:()=>[{email:'a',timestamp:'bad date',source:'"=x'}],STORAGE:{subscribers:'subscribers'},downloadFile:(name,content)=>result={name,content}};
 vm.createContext(ctx);vm.runInContext(fn('csvTextCell')+'\n'+fn('csvForViewing')+'\n'+fn('exportSubscribersCSV'),ctx);ctx.exportSubscribersCSV();
 assert.equal(result.name,'subscribers.csv');assert.match(result.content,/bad date/);assert.match(result.content,/""=x/);
});
test('multi-key import is paused and export is not advertised as full backup',()=>{
 assert.match(page,/id="importAllBtn" class="secondary" disabled/);
 assert.doesNotMatch(page,/getElementById\('importFile'\)/);
 assert.match(page,/не полную резервную копию сайта/);
 assert.match(page,/Отдельные импорты разделов заменяют данные после проверки структуры и подтверждения/);
});
test('single-section import validates, confirms and rejects changed snapshots without dropping fields',()=>{
 const keys={subscribers:'subscribers',maxChannels:'channels',maxSubscribers:'maxSubs',manualNews:'news'};
 const map=new Map([['subscribers','[{"email":"old"}]'],['channels','[{"name":"old"}]'],['maxSubs','[{"userId":"old"}]'],['news','[{"title":"old"}]']]);
 let reader,alerts=[],writes=0,approve=true,rendered=0;
 class Reader{constructor(){reader=this}readAsText(file){this.file=file}}
 const storage={getItem:k=>map.get(k)??null,setItem:(k,v)=>{writes++;map.set(k,v)}};
 const ctx={STORAGE:keys,localStorage:storage,FileReader:Reader,alert:s=>alerts.push(s),confirm:()=>approve};vm.createContext(ctx);vm.runInContext(fn('importSection'),ctx);
 const run=(key,payload)=>{ctx.importSection({size:20},key,'Раздел',()=>rendered++);reader.onload({target:{result:payload}})};
 for(const key of Object.values(keys)){
  const initial=map.get(key);
  run(key,'[null]');assert.equal(map.get(key),initial);
  run(key,'{}');assert.equal(map.get(key),initial);
  approve=false;run(key,'[]');approve=true;assert.equal(map.get(key),initial);
  assert.equal(writes,0);
 }
 run(keys.manualNews,'[{"title":{"evil":true}}]');assert.equal(writes,0);
 run(keys.maxChannels,'[{"name":"A","subscribers":{},"url":"x"}]');assert.equal(writes,0);
 ctx.importSection({size:20},keys.subscribers,'Раздел',()=>rendered++);map.set('subscribers','[{"email":"updated"}]');reader.onload({target:{result:'[]'}});assert.equal(writes,0);assert.match(alerts.at(-1),/изменился/);
 run(keys.subscribers,'[{"email":"new","timestamp":"2020-01-01","extra":"preserved"}]');
 assert.equal(writes,1);assert.equal(JSON.parse(map.get('subscribers'))[0].extra,'preserved');assert.equal(rendered,1);
 const before=reader;ctx.importSection({size:6*1024*1024},keys.subscribers,'Раздел',()=>{});assert.equal(reader,before);
 ctx.importSection({size:20},keys.manualNews,'Новости',()=>{});reader.onerror();assert.equal(writes,1);
 storage.setItem=()=>{throw Error('quota')};run(keys.manualNews,'[]');assert.match(alerts.at(-1),/Проверьте раздел/);assert.equal(map.get(keys.manualNews),'[{"title":"old"}]');
});
test('remote refresh requires consent, validates, and rejects changed local snapshot',async()=>{
 const key='subscribers',data=new Map([[key,'[{"email":"old"}]']]),alerts=[];
 let approvals=[],fetches=0,writes=0,rendered=0,resolveFetch,mode='ok';
 const ctx={BACKEND_URL:'https://example.test/api',localStorage:{getItem:k=>data.get(k)??null,setItem:(k,v)=>{writes++;data.set(k,v)}},alert:s=>alerts.push(s),confirm:()=>approvals.shift(),fetch:async(_url,options)=>{fetches++;assert.equal(options.credentials,'omit');if(mode==='pending')return new Promise(resolve=>{resolveFetch=resolve});if(mode==='error')throw Error('network');return {ok:true,json:async()=>mode==='bad'?[null]:[{email:'new@example.com',timestamp:'2020',ignored:'x'}]}}};
 vm.createContext(ctx);const remote=page.match(/^    async function syncRemoteSection\([^\n]*\) \{[\s\S]*?\n    \}/m);assert.ok(remote);vm.runInContext('const remoteRequests = new Set();\n'+remote[0],ctx);
 const run=()=>ctx.syncRemoteSection('subscribers',key,'подписчики',()=>rendered++);
 approvals=[false];await run();assert.equal(fetches,0);assert.equal(writes,0);
 approvals=[true];mode='bad';await run();assert.equal(writes,0);assert.match(alerts.at(-1),/проверить/);
 approvals=[true,false];mode='ok';await run();assert.equal(writes,0);
 approvals=[true,true];mode='pending';const p=run();data.set(key,'[{"email":"edited"}]');resolveFetch({ok:true,json:async()=>[{email:'new@example.com'}]});await p;assert.equal(writes,0);assert.match(alerts.at(-1),/изменился/);
 approvals=[true,true];mode='ok';await run();assert.equal(writes,1);assert.equal(rendered,1);assert.equal(JSON.parse(data.get(key))[0].email,'new@example.com');assert.equal(JSON.parse(data.get(key))[0].ignored,undefined);
 approvals=[true];mode='error';await run();assert.equal(writes,1);assert.match(alerts.at(-1),/Проверьте локальный раздел/);
});
test('remote response validates leads and double requests are suppressed',async()=>{
 const data=new Map([['leads','[{"name":"old"}]']]),alerts=[];let resolveFetch,writes=0,fetches=0;
 const ctx={BACKEND_URL:'https://example.test/api',localStorage:{getItem:k=>data.get(k)??null,setItem:(k,v)=>{writes++;data.set(k,v)}},alert:s=>alerts.push(s),confirm:()=>true,fetch:()=>{fetches++;return new Promise(resolve=>resolveFetch=resolve)}};
 vm.createContext(ctx);vm.runInContext('const remoteRequests = new Set();\n'+page.match(/^    async function syncRemoteSection\([^\n]*\) \{[\s\S]*?\n    \}/m)[0],ctx);
 const first=ctx.syncRemoteSection('leads','leads','заявки',()=>{});await ctx.syncRemoteSection('leads','leads','заявки',()=>{});assert.equal(fetches,1);
 resolveFetch({ok:true,json:async()=>[{name:'x',status:{}}]});await first;assert.equal(writes,0);assert.equal(data.get('leads'),'[{"name":"old"}]');
});
