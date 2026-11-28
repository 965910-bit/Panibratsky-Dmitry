'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const install=require('../js/reading-catalog-search.js');
test('catalog search filters locally, restores sections and reveals deep links',()=>{
 const handlers={}, winHandlers={};
 const first={open:false,hidden:false},second={open:true,hidden:false};
 const a={id:'book-1',textContent:'Gwynne Richards склад',hidden:false,closest:()=>first,scrollIntoView(){this.scrolled=true}};
 const b={id:'book-2',textContent:'Иван Ёлкин транспорт',hidden:false,closest:()=>second,scrollIntoView(){this.scrolled=true}};
 first.querySelectorAll=()=>[a];second.querySelectorAll=()=>[b];
 const input={value:'',addEventListener:(type,fn)=>handlers[type]=fn};
 const control={hidden:true},status={},empty={};
 const ids={'catalog-search-control':control,'catalog-search-input':input,'catalog-search-status':status,'catalog-search-empty':empty,'book-1':a,'book-2':b};
 const doc={getElementById:id=>ids[id],querySelectorAll:s=>s==='#catalog details'?[first,second]:[a,b]};
 const win={location:{hash:'#book-1'},addEventListener:(type,fn)=>winHandlers[type]=fn};
 install(doc,win);assert.equal(control.hidden,false);assert.equal(first.open,true);assert.equal(a.scrolled,true);
 input.value='ЕЛКИН ТРАНСПОРТ';handlers.input();assert.equal(a.hidden,true);assert.equal(b.hidden,false);assert.equal(first.hidden,true);assert.match(status.textContent,/1 из 2/);
 input.value='<img src=x>';handlers.input();assert.equal(empty.hidden,false);
 win.location.hash='#book-1';winHandlers.hashchange();assert.equal(input.value,'');assert.equal(a.hidden,false);assert.equal(first.open,true);assert.equal(second.open,true);
 input.value='richards';handlers.input();assert.equal(b.hidden,true);input.value='';handlers.input();assert.equal(b.hidden,false);assert.equal(second.open,true);
 input.value='2';handlers.input();assert.equal(a.hidden,true);assert.equal(b.hidden,false);
 const code=fs.readFileSync('js/reading-catalog-search.js','utf8');assert.doesNotMatch(code,/innerHTML|fetch\(|localStorage|sessionStorage|XMLHttpRequest|\.ym\(|\.gtag\(/);
});
test('progressive catalog search is wired without changing the original entries',()=>{
 const html=fs.readFileSync('scm-reading-practice.html','utf8');
 assert.match(html,/id="catalog-search-control" hidden/);assert.match(html,/for="catalog-search-input"/);assert.match(html,/js\/reading-catalog-search\.js/);
 assert.equal([...html.matchAll(/id="book-\d+"/g)].length,144);
});
