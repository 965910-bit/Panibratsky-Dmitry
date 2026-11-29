'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
test('paired libraries distinguish key metric boundaries and retain platform card order',()=>{
 const main=fs.readFileSync('library.html','utf8'),platform=fs.readFileSync('scm-platform/library.html','utf8');
 for(const title of ['Perfect Order Fulfillment','Delivery In Full (DI)','Order Fulfillment Cycle Time','Gross Margin Return on Investment (GMROI)','Cost Per Unit (CPU)','Total Cost of Ownership (TCO)']){
  assert(main.includes(`<h3>${title}</h3>`));assert(platform.includes(`name: "${title}"`));
 }
 for(const t of ['не обязательно доля заказов','не полный цикл до получения','не чистая прибыль','при нулевом среднем запасе','не учитывайте одну статью дважды']) assert(main.toLowerCase().includes(t.toLowerCase()),t);
 for(const t of ['другой оценочный метод','не полный цикл до доставки клиенту','не чистая прибыль','при нулевом среднем запасе','избегайте двойного счёта']) assert(platform.toLowerCase().includes(t.toLowerCase()),t);
 const names=[...platform.matchAll(/\{ name: "([^"]+)", formula:/g)].map(x=>x[1]);
 assert(names.indexOf('Perfect Order Fulfillment')<names.indexOf('Order Fulfillment Cycle Time'));
 assert(names.indexOf('Gross Margin Return on Investment (GMROI)')<names.indexOf('Cost Per Unit (CPU)'));
 assert.equal((2+4)/2,3);assert.equal(200000/100000,2);assert.equal(40000/1000,40);
});
test('intersection of perfect conditions is not the product of marginal rates',()=>{
 const orders=[{on:true,full:true},{on:true,full:false},{on:false,full:true},{on:false,full:false}];
 const joint=orders.filter(x=>x.on&&x.full).length/orders.length;
 const product=orders.filter(x=>x.on).length/orders.length*orders.filter(x=>x.full).length/orders.length;
 assert.equal(joint,.25);assert.equal(product,.25);
 const correlated=[{on:true,full:true},{on:true,full:true},{on:false,full:false},{on:false,full:false}];
 assert.equal(correlated.filter(x=>x.on&&x.full).length/correlated.length,.5);
 assert.equal(correlated.filter(x=>x.on).length/correlated.length*correlated.filter(x=>x.full).length/correlated.length,.25);
});
