'use strict';
const test=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');
test('added public analytics guides have no user input controls and require consent loader',()=>{
 const loader=fs.readFileSync('js/analytics-consent.js','utf8');
 for(const p of ['scm-problems.html','scm-network-operations.html','scm-warehouse-equipment.html']){
  const h=fs.readFileSync(p,'utf8');
  assert.ok(loader.includes(`'/${p}'`));
  assert.match(h,/src="js\/analytics-consent\.js"/);
  assert.doesNotMatch(h,/<(?:form|input|textarea|select)\b|\bcontenteditable\s*=/i);
 }
});

test('analytics documentation distinguishes the current choice, its limits and the separate event handler',()=>{
 const readme=fs.readFileSync('README.md','utf8');
 assert.match(readme,/`js\/analytics-consent\.js`/);
 assert.match(readme,/отказ в одной вкладке не останавливает события в другой/);
 assert.match(readme,/при искусственной ошибке записи/);
 assert.match(readme,/не расширять сбор/);
 assert.match(readme,/`js\/visitor-events\.js` подключён/);
 assert.match(readme,/`js\/contact-goals\.js` \*\*не подключён к страницам и отключён\*\*/);
 assert.doesNotMatch(readme,/управление согласием здесь не реализовано/);
});
