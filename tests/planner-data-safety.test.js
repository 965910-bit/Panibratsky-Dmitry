'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const page=fs.readFileSync('scm-platform/planner.html','utf8');
function fn(name){const m=page.match(new RegExp(`^    function ${name}\\([^\\n]*\\) \\{[\\s\\S]*?\\n    \\}`, 'm'));assert.ok(m,name);return m[0]}
test('daily save preserves other stores and refuses stale snapshots',()=>{
 const map=new Map([['daily_planner_default_2025-01-01','old'],['tasks_registry_default','registry'],['scm_planner_tasks_v5_default','planner']]),alerts=[];
 let writes=[];const localStorage={getItem:k=>map.get(k)??null,setItem:(k,v)=>{writes.push(k);map.set(k,v)}};
 const ctx={localStorage,alert:s=>alerts.push(s),getStorageKey:()=> 'daily_planner_default_2025-01-01',getCurrentBranch:()=> 'default'};vm.createContext(ctx);
 vm.runInContext(`let currentBranchId='default',dayData={memo:'new'},daySnapshot='old',daySnapshotKey='daily_planner_default_2025-01-01',daySnapshotBranch='default',dayWriteBlocked=false;\n`+fn('saveDayData'),ctx);
 assert.equal(ctx.saveDayData(),true);assert.deepEqual(writes,['daily_planner_default_2025-01-01']);assert.equal(map.get('tasks_registry_default'),'registry');assert.equal(map.get('scm_planner_tasks_v5_default'),'planner');
 const external='external';map.set('daily_planner_default_2025-01-01',external);assert.equal(ctx.saveDayData(),false);assert.equal(map.get('daily_planner_default_2025-01-01'),external);assert.match(alerts.at(-1),/Сохранение отменено/);
 assert.equal(ctx.saveDayData(),false);assert.match(alerts.at(-1),/заблокировано/);assert.equal(writes.length,1);
});
test('storage failure blocks further writes and cross-branch writes are rejected',()=>{
 let attempts=0,branch='default';const alerts=[];
 const ctx={localStorage:{getItem:()=>null,setItem:()=>{attempts++;throw Error('quota')}},alert:s=>alerts.push(s),getStorageKey:()=> 'day',getCurrentBranch:()=>branch};vm.createContext(ctx);
 vm.runInContext(`let currentBranchId='default',dayData={},daySnapshot=null,daySnapshotKey='day',daySnapshotBranch='default',dayWriteBlocked=false;\n`+fn('saveDayData'),ctx);
 assert.equal(ctx.saveDayData(),false);assert.equal(ctx.saveDayData(),false);assert.equal(attempts,1);assert.match(alerts[0],/Не удалось подтвердить/);
 const ctx2={...ctx,localStorage:{getItem:()=>null,setItem:()=>attempts++}};vm.createContext(ctx2);branch='other';vm.runInContext(`let currentBranchId='default',dayData={},daySnapshot=null,daySnapshotKey='day',daySnapshotBranch='default',dayWriteBlocked=false;\n`+fn('saveDayData'),ctx2);assert.equal(ctx2.saveDayData(),false);assert.equal(attempts,1);
});
test('status sync and unsupported universal KPI thresholds are disabled',()=>{
 assert.match(page,/id="syncWithRegistryBtn" disabled/);assert.doesNotMatch(page,/target: (?:96|95|5|0\.8)/);
 assert.doesNotMatch(page,/savePlannerTasks\(plannerTasks, currentBranchId\)/);
 assert.match(page,/Сохранённые значения без автоматической оценки/);
});
