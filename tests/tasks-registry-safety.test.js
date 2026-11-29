'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const src=fs.readFileSync('scm-platform/tasks-registry.html','utf8');
function fn(name){const m=src.match(new RegExp(`^    function ${name}\\([^\\n]*\\) \\{[\\s\\S]*?\\n    \\}`, 'm'));assert.ok(m,name);return m[0]}
function setup(){
 const map=new Map(),alerts=[],nodes=new Map(),localStorage={getItem:k=>map.get(k)??null,setItem:(k,v)=>map.set(k,v)};
 const document={getElementById:id=>{if(!nodes.has(id))nodes.set(id,{value:'',style:{},innerText:''});return nodes.get(id)}};
 const ctx={localStorage,alert:s=>alerts.push(s),document,Date,Math};vm.createContext(ctx);
 vm.runInContext(`let currentBranchId='default',allTasks=[],loadedSnapshot=null,loadedBranchId=null,editId=null,modalBranchId=null,modalSnapshot=null; function renderTasks(){} function getStorageKey(){return 'tasks_registry_'+currentBranchId;} function getCurrentBranch(){return localStorage.getItem('scm_current_branch')||'default';} function setBranch(b){currentBranchId=b;}\n`+['loadTasks','commitTasks','addTask','updateTask','deleteTask','openEditModal','saveModal'].map(fn).join('\n')+"\nfunction closeModal(){document.getElementById('taskModal').style.display='none';editId=null;modalBranchId=null;modalSnapshot=null;}",ctx);
 return {ctx,map,alerts,nodes,localStorage};
}
test('task registry CRUD preserves planner, rejects stale or ambiguous state',()=>{
 const {ctx,map,alerts}=setup(),key='tasks_registry_default';
 const tasks=[{id:'a',text:'old',status:'new',assignee:'a',extra:123}];map.set(key,JSON.stringify(tasks));map.set('scm_planner_tasks_v5_default','{"backlog":[{"source":"registry","note":"keep"}]}');ctx.loadTasks();
 assert.equal(ctx.updateTask('a',{text:'updated',status:'progress'}),true);assert.equal(JSON.parse(map.get(key))[0].extra,123);assert.match(map.get('scm_planner_tasks_v5_default'),/keep/);
 const changed='[{"id":"a","text":"external"}]';map.set(key,changed);assert.equal(ctx.deleteTask('a'),false);assert.equal(map.get(key),changed);assert.match(alerts.at(-1),/изменились/);
 const dup='[{"id":"a"},{"id":"a"}]';map.set(key,dup);ctx.loadTasks();assert.equal(ctx.deleteTask('a'),false);assert.equal(map.get(key),dup);ctx.openEditModal('a');assert.match(alerts.at(-1),/повторяется/);
 map.set(key,JSON.stringify(tasks));ctx.loadTasks();assert.equal(ctx.addTask({text:'new'}),true);assert.equal(JSON.parse(map.get(key)).length,2);assert.match(map.get('scm_planner_tasks_v5_default'),/keep/);
});
test('form opened in one branch cannot save after switching to another',()=>{
 const {ctx,map,alerts,nodes}=setup();map.set('tasks_registry_default','[{"id":"a","text":"old","status":"new"}]');map.set('tasks_registry_other','[{"id":"a","text":"other","status":"new"}]');ctx.loadTasks();ctx.openEditModal('a');nodes.get('taskText').value='edit';
 map.set('scm_current_branch','other');ctx.setBranch('other');ctx.loadTasks();ctx.saveModal();assert.match(alerts.at(-1),/подразделение|Подразделение/);assert.equal(map.get('tasks_registry_other'),'[{"id":"a","text":"other","status":"new"}]');
});
