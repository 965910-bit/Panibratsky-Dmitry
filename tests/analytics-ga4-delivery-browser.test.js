'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const {isTestEvent}=require('../scripts/analytics_ga4_delivery_browser.cjs');
const req=(url,body='')=>({url:()=>url,postData:()=>body});
test('distinguishes synthetic event from unrelated collect response',()=>{
 assert.equal(isTestEvent(req('https://www.google-analytics.com/g/collect?en=page_view')),false);
 assert.equal(isTestEvent(req('https://www.google-analytics.com/g/collect?en=scm_delivery_test')),true);
 assert.equal(isTestEvent(req('https://region1.google-analytics.com/g/collect','en=page_view\nen=scm_delivery_test&foo=1')),true);
 assert.equal(isTestEvent(req('https://elsewhere.example/g/collect?en=scm_delivery_test')),false);
 assert.equal(isTestEvent(req('https://www.google-analytics.com/g/collect?en=scm_delivery_test_fake')),false);
});
