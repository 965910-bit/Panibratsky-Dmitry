'use strict';
const test=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');
test('related reading links resolve to real catalog groups and metrics',()=>{
 const catalog=fs.readFileSync('scm-topic-catalog.html','utf8');
 for(const [page, groups] of [['scm-knowledge.html',['group-2']],['scm-metrics.html',['group-10']],['scm-network-operations.html',['group-6','group-8']]]){
  const html=fs.readFileSync(page,'utf8');
  for(const group of groups){assert.ok(html.includes(`href="scm-topic-catalog.html#${group}"`));assert.ok(catalog.includes(`id="${group}"`));}
 }
 assert.ok(fs.existsSync('scm-metrics.html'));
});
