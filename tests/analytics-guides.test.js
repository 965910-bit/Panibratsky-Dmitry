'use strict';
const test=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');
test('added public analytics guides have no user input controls and require consent loader',()=>{
 const loader=fs.readFileSync('js/analytics-consent.js','utf8');
 for(const p of ['scm-problems.html','scm-network-operations.html','scm-warehouse-equipment.html']){
  const h=fs.readFileSync(p,'utf8');
  assert.ok(loader.includes(`"/${p}"`));
  assert.match(h,/src="js\/analytics-consent\.js"/);
  assert.doesNotMatch(h,/<(?:form|input|textarea|select)\b|\bcontenteditable\s*=/i);
 }
});

test('GA4 allowlist exactly covers the script-enabled sitemap pages and the home alias',()=>{
 const loader=fs.readFileSync('js/analytics-consent.js','utf8');
 const raw=loader.match(/const gaPages = new Set\((\[[^\n]+\])\);/);
 assert.ok(raw);
 const actual=new Set(JSON.parse(raw[1]));
 const expected=new Set([...fs.readFileSync('sitemap.xml','utf8').matchAll(/<loc>([^<]+)<\/loc>/g)]
   // Sitemap inclusion does not imply consent tracking. The standalone
   // calculators intentionally retain local-only calculation scripts.
   .map(([,url])=>new URL(url).pathname).filter(p=>!['/kontur-360.html','/rop-calculator.html','/demurrage-calculator.html','/auditor.html','/scm-search-console.html','/scm-search-console-privacy.html','/scm-search-console-terms.html'].includes(p)));
 expected.add('/index.html');
 assert.deepEqual([...actual].sort(),[...expected].sort());
 for(const pathname of expected) {
  const file=pathname==='/'?'index.html':pathname.slice(1);
  assert.match(fs.readFileSync(file,'utf8'),/src="js\/analytics-consent\.js"/,file);
 }
});
