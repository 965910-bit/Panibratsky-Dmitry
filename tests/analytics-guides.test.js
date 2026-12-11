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
