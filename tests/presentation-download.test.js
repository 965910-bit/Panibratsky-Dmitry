'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('js/presentation-download.js','utf8');

test('paused download script registers no listeners or calls even when analytics globals exist',()=>{
 const calls=[], listeners=[];
 const document={addEventListener:(...args)=>listeners.push(args)};
 const window={ym:(...args)=>calls.push(args),gtag:(...args)=>calls.push(args)};
 assert.doesNotThrow(()=>vm.runInNewContext(source,{window,document}));
 assert.deepEqual(listeners,[]);
 assert.deepEqual(calls,[]);
});

test('home and career keep the public PDF link without loading the tracker',()=>{
 for (const filename of ['index.html','career.html']) {
  const html=fs.readFileSync(filename,'utf8');
  assert.match(html,/<a\b[^>]*href="documents\/gerasimov-presentation\.pdf"[^>]*download[^>]*data-presentation-download/,filename);
  assert.doesNotMatch(html,/<script\b[^>]*src=["'][^"']*js\/presentation-download\.js/i,filename);
 }
 const pdf=fs.readFileSync('documents/gerasimov-presentation.pdf');assert.equal(pdf.subarray(0,5).toString(),'%PDF-');
});

test('career page retains a photographic sharing preview',()=>{
 const html=fs.readFileSync('career.html','utf8');
 assert.match(html,/<meta property="og:url" content="https:\/\/scm-news\.ru\/career\.html">/);
 assert.match(html,/<meta property="og:image" content="https:\/\/scm-news\.ru\/images\/gerasimov-career-share\.jpg">/);
 assert.equal(fs.readFileSync('images/gerasimov-career-share.jpg').subarray(0,3).toString('hex'),'ffd8ff');
 assert.doesNotMatch(html,/fonts\.googleapis\.com|fonts\.gstatic\.com/);
});
