'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function page(name) { return fs.readFileSync(`scm-platform/${name}.html`, 'utf8'); }
function extract(source, name) {
  const oneLine = source.match(new RegExp(`^    function ${name}\\([^\\n]*\\) \\{[^\\n]*\\}\\s*$`, 'm'));
  if (oneLine) return oneLine[0];
  const m = source.match(new RegExp(`^    function ${name}\\([^\\n]*\\) \\{[\\s\\S]*?\\n    \\}`, 'm'));
  assert.ok(m, name); return m[0];
}
function storage(initial = {}) {
  const data = new Map(Object.entries(initial)), writes = [];
  return {data, writes, getItem: k => data.get(k) ?? null, setItem: (k, v) => {writes.push(k); data.set(k, v);}};
}
function harness(source, functions, initial = {}) {
  const nodes = new Map(), localStorage = storage(initial), alerts = [];
  const document = {getElementById: id => nodes.get(id) || null, querySelector: () => ({value:'Плановый'})};
  const ctx = {document, localStorage, alert: s => alerts.push(s), confirm: () => true, Date, Math};
  vm.createContext(ctx);
  vm.runInContext(`let currentBranchId = 'default'; const masterItems = {a:{section:'one',text:'Встроенный',inputType:'number',target:100,condition:'greater',recommend:'≥100'}, b:{section:'two',text:'Скрытый',inputType:'none'}, c:{section:'one',text:'Пользовательский',inputType:'number',target:10,condition:'less'}}; let customItems = {}; let sectionTitles = {one:'Первая',two:'Вторая'};\n` + functions.map(f => extract(source, f)).join('\n'),ctx);
  return {ctx, nodes, localStorage, alerts};
}

test('both forms are initially unassessed, disable scoring and task creation, preserve filtered answers', () => {
  for (const [name, prefix] of [['auditor','audit'],['checklists','checklist']]) {
    const source = page(name);
    assert.match(source, /value="unknown" selected>Не оценено/);
    assert.doesNotMatch(source, /function isFactCompliant|function computeSectionProgress|addTaskToRegistry/);
    assert.match(source, /Автоматические оценки и создание поручений приостановлены/);
    assert.match(source, /customItems = saved \? JSON\.parse\(saved\) : \{\}/);
    const saved = JSON.stringify({b:{status:'yes',fact:''},a:{status:'yes',fact:'99'}});
    const key=`${prefix}_current_form_default`;
    const {ctx,nodes,localStorage}=harness(source,['getAllItems','saveCurrentFormState','loadCurrentFormState','updateAllScores'],{[key]:saved});
    nodes.set('status_a',{value:'unknown'}); nodes.set('fact_a',{value:''});
    ctx.loadCurrentFormState(); assert.equal(nodes.get('fact_a').value,'99');
    ctx.updateAllScores(); assert.deepEqual(localStorage.writes, []);
    nodes.get('fact_a').value='0'; ctx.saveCurrentFormState();
    const state=JSON.parse(localStorage.getItem(key));
    assert.equal(state.a.fact,'0'); assert.equal(state.b.status,'yes');
    assert.deepEqual(localStorage.writes,[key]);
  }
  assert.match(page('checklists'), /id="createTasksFromPendingBtn" disabled/);
  assert.match(page('auditor'), /id="calculateBtn" disabled/);
});

test('new audit stores only manual answers and never writes tasks or old audit records', () => {
  const source = page('auditor');
  const old = {id:'old',type:'Плановый',totalPercent:89,nonConformances:[{text:'old'}]};
  const key='audit_registry_default';
  const {ctx,nodes,localStorage,alerts}=harness(source,['getAllItems','saveAuditToRegistry'],{[key]:JSON.stringify([old]),tasks_registry_default:'[{"id":"old"}]',planner_tasks_default:'{"old":[]}' });
  nodes.set('status_a',{value:'yes'}); nodes.set('fact_a',{value:'0'});
  nodes.set('status_c',{value:'no'}); nodes.set('fact_c',{value:'200'});
  ctx.saveAuditToRegistry(true);
  const audits=JSON.parse(localStorage.getItem(key)), entry=audits[1];
  assert.deepEqual(audits[0],old);
  assert.equal(entry.method,'manual-responses-v1'); assert.equal(entry.totalPercent,null);
  assert.deepEqual(entry.sectionScores,{}); assert.deepEqual(entry.nonConformances,[]);
  assert.deepEqual(entry.statuses,{a:'yes',c:'no'}); assert.equal(entry.facts.a,'0');
  assert.equal(entry.itemTexts.a,'Встроенный');
  assert.deepEqual(localStorage.writes,[key]); assert.match(alerts[0],/без автоматической оценки/);
  assert.equal(localStorage.getItem('tasks_registry_default'),'[{"id":"old"}]');
});

test('pending print is limited to explicit no, escapes user text, never evaluates numeric facts', () => {
  const source=page('checklists');
  const {ctx,nodes,localStorage}=harness(source,['getAllItems','printPending','createTasksFromPending']);
  nodes.set('status_a',{value:'yes'}); nodes.set('fact_a',{value:'1'});
  nodes.set('status_b',{value:'unknown'}); nodes.set('status_c',{value:'no'});
  vm.runInContext(`masterItems.c.text = '<script>alert(1)</script>';`,ctx);
  let output=''; ctx.escapeHtml = value=>String(value??'').replace(/[&<>"']/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
  ctx.window={open:()=>({document:{write: s => output=s,close:()=>{}},print:()=>{}})};
  ctx.printPending(); ctx.createTasksFromPending();
  assert.match(output,/&lt;script&gt;/); assert.doesNotMatch(output,/<script>/);
  assert.doesNotMatch(output,/Встроенный|Скрытый/); assert.deepEqual(localStorage.writes,[]);
  assert.match(source,/class="print-category-btn"[^>]*disabled/);
});

test('audit reports distinguish new unscored responses from legacy estimates', () => {
  const source=page('report-generator');
  const ctx={escapeHtml: value=>String(value??'').replace(/</g,'&lt;')}; vm.createContext(ctx);
  vm.runInContext(extract(source,'renderAuditReport'),ctx);
  const data={method:'manual-responses-v1',type:'Плановый',date:'2026-11-17T00:00:00Z',statuses:{a:'yes'},facts:{a:'0'},itemTexts:{a:'<img>'}};
  const report=ctx.renderAuditReport(data);
  assert.match(report,/Ручные ответы/); assert.match(report,/&lt;img>/); assert.doesNotMatch(report,/null%|уровень зрелости/i);
  const legacy=ctx.renderAuditReport({date:data.date,type:'Плановый',totalPercent:90,sectionScores:{},nonConformances:[]});
  assert.match(legacy,/Историческая оценка/); assert.match(legacy,/90%/);
  for (const name of ['dashboard','audit-registry']) {
    assert.match(page(name),/manual-responses-v1/); assert.match(page(name),/не проверено|непроверенная оценка/);
  }
  assert.doesNotMatch(page('dashboard'), /getLatestNonConformances\(\)\.forEach/);
});

test('paused checklist import preserves hidden answers and custom items', () => {
  const source=page('checklists'), key='checklist_current_form_default';
  const saved=JSON.stringify({b:{status:'yes',fact:''}});
  const {ctx,localStorage}=harness(source,['importData'],{[key]:saved});
  ctx.importData(JSON.stringify({customItems:{custom_1:{text:'Свое'}},currentFormState:{b:{status:'no'}}}));
  assert.equal(localStorage.getItem(key),saved);assert.deepEqual(localStorage.writes,[]);
});

test('inline application scripts parse', () => {
  for (const name of ['auditor','checklists','audit-registry','report-generator','dashboard']) {
    const scripts=[...page(name).matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/g)].map(m=>m[1]).filter(Boolean);
    assert.ok(scripts.length); for (const script of scripts) new vm.Script(script, {filename:name});
  }
});

test('meeting protocol blocks uninitialized edit and view saves without writing records or tasks', () => {
  const source=fs.readFileSync('scm-platform/meeting-protocol.htm','utf8');
  const list=page('meetings-list');
  assert.match(list,/viewBtn\.onclick.*meeting-protocol\.htm\?view=/);
  assert.match(source,/protocolForm'\)\.hidden = true/);
  assert.match(source,/branchSelector'\)\.disabled = true/);
  assert.match(list,/editBtn\.onclick.*meeting-protocol\.htm\?edit=/);
  assert.match(source,/type="button" class="delete-issue btn-icon"/);
  assert.match(source,/type="button" class="delete-decision btn-icon"/);
  for(const search of ['?edit=old','?view=old','?edit=']) {
    const localStorage=storage({meeting_protocols_default:'[{"id":"old"}]',tasks_registry_default:'[{"id":"old"}]'}),alerts=[];
    const ctx={window:{location:{search}},URLSearchParams,localStorage,alert:s=>alerts.push(s)};vm.createContext(ctx);
    vm.runInContext('let protocolSaveLocked=false, protocolEditContext=null;\n'+extract(source,'saveEditedProtocol')+'\n'+extract(source,'saveProtocol'),ctx);
    ctx.saveProtocol();assert.deepEqual(localStorage.writes,[]);assert.match(alerts[0],/не изменены/);
  }
});

test('meeting creation locks after success or partial failure and never silently retries', () => {
  const source=fs.readFileSync('scm-platform/meeting-protocol.htm','utf8');
  for (const fail of [false,true]) {
    const nodes=new Map(), alerts=[], localStorage=storage({tasks_registry_default:'[]'}); let calls=0;
    const document={getElementById:id=>{if(!nodes.has(id))nodes.set(id,{value:'',disabled:false});return nodes.get(id);}};
    const ctx={document,localStorage,URLSearchParams,window:{location:{search:''}},alert:x=>alerts.push(x),Date,Math,addTaskToRegistry:()=>{calls++;if(fail)throw Error('quota');}};
    vm.createContext(ctx);vm.runInContext("let protocolSaveLocked=false,currentBranchId='default',meetingType='operational',criticalIssues=[],decisions=[{decided:'Решение',assignee:'',dueDate:''}];\n"+extract(source,'saveProtocol'),ctx);
    ctx.saveProtocol();ctx.saveProtocol();
    assert.equal(calls,1);assert.equal(JSON.parse(localStorage.getItem('meeting_protocols_default')).length,1);
    assert.equal(nodes.get('saveProtocolBtn').disabled,true);
    assert.match(alerts[0],fail?/могли уже записаться/:/Протокол сохранён/);
    assert.equal(alerts.length,1);
  }
});

test('meeting edit updates one protocol only and refuses a stale registry', () => {
  const source=fs.readFileSync('scm-platform/meeting-protocol.htm','utf8');
  for(const stale of [false,true]) {
    const original=JSON.stringify([{id:'saved',type:'operational',date:'2025-01-01',createdAt:'old',extra:'keep'}]);
    const changed=JSON.stringify([{id:'saved',date:'2025-01-01',extra:'other'}]);
    const localStorage=storage({meeting_protocols_default:stale?changed:original,tasks_registry_default:'[{"id":"task"}]',scm_planner_tasks_v5_default:'{"old":[]}'});
    const nodes=new Map([['meetingDate',{value:'2025-01-02'}],['agenda',{value:'new'}]]),alerts=[];
    const document={getElementById:id=>{if(!nodes.has(id))nodes.set(id,{value:'',disabled:false});return nodes.get(id);}};
    const ctx={localStorage,document,alert:x=>alerts.push(x),confirm:()=>true,getCurrentBranch:()=>'default',Date};vm.createContext(ctx);
    ctx.snapshot=original;
    vm.runInContext("let protocolSaveLocked=false,protocolEditContext={id:'saved',branchId:'default',raw:snapshot},meetingType='operational',criticalIssues=[],decisions=[];\n"+extract(source,'saveEditedProtocol'),ctx);
    ctx.saveEditedProtocol(new URLSearchParams('edit=saved'));
    if(stale){assert.deepEqual(localStorage.writes,[]);assert.equal(localStorage.getItem('meeting_protocols_default'),changed);assert.match(alerts[0],/изменились/);}
    else {const rows=JSON.parse(localStorage.getItem('meeting_protocols_default'));assert.equal(rows.length,1);assert.equal(rows[0].id,'saved');assert.equal(rows[0].createdAt,'old');assert.equal(rows[0].extra,'keep');assert.equal(rows[0].agenda,'new');assert.deepEqual(localStorage.writes,['meeting_protocols_default']);}
    assert.equal(localStorage.getItem('tasks_registry_default'),'[{"id":"task"}]');assert.equal(localStorage.getItem('scm_planner_tasks_v5_default'),'{"old":[]}');
  }
});

test('protocol email composes form values and decisions as text and excludes live registry', () => {
  const source=fs.readFileSync('scm-platform/meeting-protocol.htm','utf8');
  const values={meetingDate:'2025-01-02',meetingTime:'10:00',agenda:'<script>alert(1)</script>',chairperson:'А',salesForecast:'42'};
  const document={getElementById:id=>({value:values[id]||''})};const ctx={document};vm.createContext(ctx);
  vm.runInContext("let meetingType='sop',criticalIssues=[],decisions=[{decided:'Решение & проверка',assignee:'Б'}];\n"+extract(source,'buildProtocolEmailText'),ctx);
  const text=ctx.buildProtocolEmailText();assert.match(text,/2025-01-02/);assert.match(text,/<script>alert\(1\)<\/script>/);assert.match(text,/Прогноз продаж: 42/);assert.match(text,/Решение & проверка/);
  assert.match(source,/encodeURIComponent\(buildProtocolEmailText\(\)\)/);assert.match(source,/Проверьте адресата и конфиденциальные данные/);
  assert.match(source,/if \(!printWindow\) \{ alert\('Окно печати заблокировано/);
});
