'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
function page(name) { return fs.readFileSync(`scm-platform/${name}.html`, 'utf8'); }
function extract(source,name) {
  const inline=source.match(new RegExp(`^    function ${name}\\([^\\n]*\\) \\{[^\\n]*\\}\\s*$`,'m'));
  const match=inline || source.match(new RegExp(`^    function ${name}\\([^\\n]*\\) \\{[\\s\\S]*?\\n    \\}`,'m'));
  assert.ok(match,name); return match[0];
}
function storage(initial) {
  const data=new Map(Object.entries(initial)), writes=[];
  return {data,writes,getItem:k=>data.get(k)??null,setItem:(k,v)=>{writes.push(['set',k]);data.set(k,v)},removeItem:k=>{writes.push(['remove',k]);data.delete(k)}};
}
test('multi-key deletion is disabled and does not touch stored records', () => {
  const src=page('audit-registry');
  const localStorage=storage({scm_checklists_default:'{"old":["x"]}',audit_registry_default:'[{"id":"1"}]',checklist_old_default:'old',checklist_current_form_default:'current'});
  const messages=[],ctx={localStorage,alert:s=>messages.push(s)};vm.createContext(ctx);
  vm.runInContext(extract(src,'deleteAll'),ctx);ctx.deleteAll();
  assert.deepEqual(localStorage.writes,[]);assert.match(messages[0],/приостановлено/);
  assert.match(src,/id="deleteAllBtn" class="danger" disabled/);
  assert.match(src,/deleteBtn.disabled = true/);
  assert.match(src,/не полная резервная копия/);
});

test('audit deletion rejects stale snapshot, duplicate ID and branch changes', () => {
  const src=page('audit-registry'), snapshot='[{"id":"a"},{"id":"b"}]';
  const localStorage=storage({audit_registry_default:snapshot,scm_current_branch:'default',scm_checklists_default:'keep'});
  let messages=[],refresh=0,approve=true;
  const ctx={localStorage,alert:s=>messages.push(s),confirm:()=>approve,getCurrentBranch:()=>localStorage.getItem('scm_current_branch')||'default',renderAudits:()=>refresh++};
  vm.createContext(ctx);vm.runInContext(extract(src,'deleteAudit'),ctx);
  ctx.deleteAudit('a','default',snapshot);assert.equal(localStorage.getItem('audit_registry_default'),'[{"id":"b"}]');assert.equal(refresh,1);assert.equal(localStorage.getItem('scm_checklists_default'),'keep');
  localStorage.data.set('audit_registry_default',snapshot);localStorage.writes.length=0;
  approve=false;ctx.deleteAudit('a','default',snapshot);approve=true;assert.equal(localStorage.writes.length,0);
  localStorage.data.set('audit_registry_default','[{"id":"a","changed":true}]');ctx.deleteAudit('a','default',snapshot);assert.equal(localStorage.writes.length,0);assert.match(messages.at(-1),/изменились/);
  const dup='[{"id":"a"},{"id":"a"}]';localStorage.data.set('audit_registry_default',dup);ctx.deleteAudit('a','default',dup);assert.equal(localStorage.writes.length,0);
  ctx.deleteAudit('', 'default',dup);assert.equal(localStorage.writes.length,0);
  localStorage.data.set('audit_registry_default',snapshot);localStorage.data.set('scm_current_branch','other');ctx.deleteAudit('a','default',snapshot);assert.equal(localStorage.writes.length,0);
  localStorage.data.set('scm_current_branch','default');localStorage.setItem=()=>{throw new Error('quota')};ctx.deleteAudit('a','default',snapshot);assert.equal(localStorage.getItem('audit_registry_default'),snapshot);assert.match(messages.at(-1),/Проверьте реестр/);
});

test('checklist export includes hidden answers without writing storage', () => {
  const src=page('checklists'), key='checklist_current_form_default';
  const localStorage=storage({[key]:JSON.stringify({hidden:{status:'yes',fact:'42'},visible:{status:'no',fact:'1'}})});
  let downloaded;
  const nodes={status_visible:{value:'yes'},fact_visible:{value:'2'}};
  const ctx={localStorage,document:{getElementById:id=>nodes[id]||null,createElement:()=>({click(){}})},Blob:class {constructor(parts){downloaded=JSON.parse(parts[0]);}},URL:{createObjectURL:()=> 'blob:preview'},Date};
  vm.createContext(ctx); vm.runInContext('let currentBranchId="default",customItems={},templates=[]; function getAllItems(){return {hidden:{},visible:{}};}\n'+extract(src,'exportData'),ctx);
  ctx.exportData();
  assert.equal(downloaded.currentFormState.hidden.fact,'42');
  assert.equal(downloaded.currentFormState.visible.fact,'2');
  assert.deepEqual(localStorage.writes,[]);
});

test('checklist and registry imports fail closed without opening or writing files', () => {
  for (const [name,fn,button] of [['checklists','importData','importChecklistsBtn'],['audit-registry','importRegistry','importRegistryBtn']]) {
    const src=page(name), localStorage=storage({audit_registry_default:'old',checklist_current_form_default:'form'}), messages=[];
    const ctx={localStorage,alert:s=>messages.push(s),FileReader:class {constructor(){throw new Error('must not read file');}}};
    vm.createContext(ctx);vm.runInContext(extract(src,fn),ctx);ctx[fn]('{"audits":[]}');
    assert.match(messages.at(-1),/приостановлен/);assert.deepEqual(localStorage.writes,[]);
    assert.equal(localStorage.getItem('audit_registry_default'),'old');
    assert.equal(localStorage.getItem('checklist_current_form_default'),'form');
    assert.match(src,new RegExp(`id="${button}" disabled`));
  }
});

test('loading audit asks before replacing visible answers and registry link is handled', () => {
  const src=page('auditor'), localStorage=storage({audit_registry_default:JSON.stringify([{id:'1',type:'Плановый',statuses:{a:'yes'},facts:{a:'2'}}])});
  const nodes={status_a:{value:'no'},fact_a:{value:'5'}}; let approve=false;
  const ctx={localStorage,confirm:()=>approve,alert:()=>{},document:{getElementById:id=>nodes[id]||null,querySelectorAll:()=>[{value:'Плановый'}]},getAllItems:()=>({a:{}}),saveCurrentFormState:()=>{throw Error('must not save on cancellation')},updateAllScores:()=>{}};
  vm.createContext(ctx);vm.runInContext('let currentBranchId="default";\n'+extract(src,'loadAuditById'),ctx);
  ctx.loadAuditById('1'); assert.equal(nodes.status_a.value,'no'); assert.deepEqual(localStorage.writes,[]);
  approve=true; let saves=0; ctx.saveCurrentFormState=()=>saves++; ctx.loadAuditById('1');
  assert.equal(nodes.status_a.value,'yes'); assert.equal(nodes.fact_a.value,'2'); assert.equal(saves,1);
  assert.match(src,/new URLSearchParams\(window\.location\.search\)\.get\('load'\)/);
});

test('checklist reports distinguish marks from verified compliance and keep unknown dates unknown',()=>{
 const registry=page('audit-registry'),report=page('report-generator');
 const localStorage=storage({scm_checklists_default:JSON.stringify({sample:['A','B'],empty:[]}),checklist_last_modified_sample_default:'not-a-date'});
 const ctx={localStorage,SCMData:{loadChecklist:()=>({sample_0:true})},Date};vm.createContext(ctx);
 vm.runInContext('let currentBranchId="default";\n'+['getChecklistResults','checklistDate','checklistPercent'].map(n=>extract(registry,n)).join('\n'),ctx);
 const rows=ctx.getChecklistResults();assert.equal(rows[0].totalPercent,50);assert.equal(rows[1].totalPercent,null);assert.equal(rows[1].date,null);
 assert.match(ctx.checklistDate(rows[0].date),/некорректное/);assert.equal(ctx.checklistDate(null),'Не указана');assert.match(ctx.checklistPercent(null),/не определена/);
 const rctx={};vm.createContext(rctx);vm.runInContext(extract(report,'escapeHtml')+'\n'+extract(report,'renderChecklistReport')+'\n'+extract(report,'renderAuditReport'),rctx);
 const html=rctx.renderChecklistReport('sample',['A','B'],{sample_0:true});
 assert.match(html,/50% \(1\/2\)/);assert.match(html,/Отмечено пользователем/);assert.match(html,/Не отмечено/);assert.doesNotMatch(html,/❌ Не выполнено/);assert.match(html,/не подтверждают выполнение/);
 assert.match(rctx.renderChecklistReport('empty',[],{}),/Не определена: нет пунктов \(0\/0\)/);
 assert.match(rctx.renderAuditReport({date:'2025-01-01',type:'x',sectionScores:{},nonConformances:[]}),/не подтверждает их отсутствие/);
});
