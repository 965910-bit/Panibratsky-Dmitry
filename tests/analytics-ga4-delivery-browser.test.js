'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const {isTestEvent,hasHeadlessSignal,EVENTS,CLICK_OPERATION,CLICK_SELECTOR}=require('../scripts/analytics_ga4_delivery_browser.cjs');
const req=(url,body='')=>({url:()=>url,postData:()=>body});
const base='https://www.google-analytics.com/g/collect?tid=G-DM41FJYWX0';
test('matches the exact test event and the expected GA4 stream only',()=>{
 assert.equal(isTestEvent(req(base+'&en=page_view')),false);
 assert.equal(isTestEvent(req(base+'&en=scm_delivery_test')),true);
 assert.equal(isTestEvent(req('https://region1.google-analytics.com/g/collect?tid=G-DM41FJYWX0','en=page_view\nen=scm_delivery_test&foo=1')),true);
 assert.equal(isTestEvent(req('https://elsewhere.example/g/collect?tid=G-DM41FJYWX0&en=scm_delivery_test')),false);
 assert.equal(isTestEvent(req(base+'&en=scm_delivery_test_fake')),false);
 assert.equal(isTestEvent(req('https://www.google-analytics.com/g/collect?tid=G-WRONG&en=scm_delivery_test')),false);
 assert.equal(isTestEvent(req(base+'&en='+EVENTS.ga4_standard_delivery_test),EVENTS.ga4_standard_delivery_test),true);
 assert.equal(isTestEvent(req(base+'&en='+EVENTS.ga4_standard_delivery_test)),false);
 assert.equal(isTestEvent(req(base+'&en='+EVENTS.ga4_headed_delivery_test),EVENTS.ga4_headed_delivery_test),true);
 assert.equal(isTestEvent(req(base+'&en=interest_problems'),EVENTS[CLICK_OPERATION]),true);
 assert.equal(isTestEvent(req(base+'&en=arbitrary_goal'),'arbitrary_goal'),false);
});
test('the real click diagnostic uses one fixed internal link and non-key candidate',()=>{
 assert.equal(CLICK_OPERATION,'ga4_project_click_test');
 assert.equal(EVENTS[CLICK_OPERATION],'interest_problems');
 assert.equal(CLICK_SELECTOR,'details.resource-directory a[href="scm-problems.html"]');
});
test('the headed diagnostic refuses headless-identifying browser signals',()=>{
 assert.equal(hasHeadlessSignal('Mozilla Chrome/123',['Chromium','Google Chrome']),false);
 assert.equal(hasHeadlessSignal('Mozilla HeadlessChrome/123',['Chromium']),true);
 assert.equal(hasHeadlessSignal('Mozilla Chrome/123',['HeadlessChrome']),true);
});
