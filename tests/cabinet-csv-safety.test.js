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
 assert.match(page,/Отдельные импорты разделов работают независимо и также заменяют данные/);
});
