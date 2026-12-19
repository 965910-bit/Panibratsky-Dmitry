'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs');
const page=fs.readFileSync('cabinet.html','utf8');
const sw=fs.readFileSync('cabinet-sw.js','utf8');
const manifest=JSON.parse(fs.readFileSync('cabinet-manifest.json','utf8'));

test('cabinet runs no dynamic code and writes only escaped HTML',()=>{
 assert.doesNotMatch(page,/\beval\s*\(/);
 assert.doesNotMatch(page,/new\s+Function\s*\(/);
 assert.doesNotMatch(page,/document\.write\s*\(/);
 assert.match(page,/function escapeHtml\(/);
 // every list-cell interpolation goes through escapeHtml (XSS guard)
 assert.match(page,/escapeHtml\(a\.title\)/);
 assert.match(page,/escapeHtml\(a\.lead/);
 assert.match(page,/escapeHtml\(a\.id\)/);
});

test('cabinet talks to no third-party endpoints',()=>{
 assert.doesNotMatch(page,/https?:\/\//);
 assert.doesNotMatch(page,/script\.google\.com|api\.telegram|fonts\.googleapis/);
});

test('cabinet stores data in localStorage with a corrupt-payload guard',()=>{
 assert.match(page,/const K_SESSION = 'scmCabinetSession'/);
 assert.match(page,/const K_ARTICLES = 'scmCabinetArticles'/);
 // non-array payload must never be trusted: the store reseeds instead
 assert.match(page,/if \(Array\.isArray\(list\)\) return list;/);
 assert.match(page,/corrupt payload/);
});

test('manifest and worker keep the install path local and safe',()=>{
 assert.equal(manifest.start_url,'/cabinet.html');
 assert.equal(manifest.display,'standalone');
 assert.ok(manifest.icons.some(i=>i.sizes==='192x192'),'192 icon');
 assert.ok(manifest.icons.some(i=>i.sizes==='512x512'),'512 icon');
 // network-first worker: cache is an offline fallback, never a live answer
 assert.match(sw,/if \(request\.method !== 'GET'\) return;/);
 assert.match(sw,/url\.origin !== self\.location\.origin\) return;/);
 assert.match(sw,/const response = await fetch\(request\)/);
 // the legacy tombstone worker stays intact for old visitors
 const tomb=fs.readFileSync('sw.js','utf8');
 assert.match(tomb,/unregister/);
 assert.doesNotMatch(tomb,/respondWith/);
});

test('cabinet seeds demo editors locally and never exfiltrates them',()=>{
 assert.match(page,/redactor@scm-news\.ru/);
 assert.match(page,/glavny@scm-news\.ru/);
 assert.doesNotMatch(page,/fetch\(['"]https?:/);
});
