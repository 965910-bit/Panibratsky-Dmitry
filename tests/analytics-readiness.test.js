'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('js/contact-goals.js', 'utf8');
function setupContact(enabled, ym) {
  const listeners = {};
  const window = {ym};
  const document = {addEventListener: (type, fn) => {listeners[type] = fn;}};
  let script = source;
  if (enabled) {
    assert.equal((script.match(/const CONTACT_GOALS_ENABLED = false;/g) || []).length, 1);
    script = script.replace('const CONTACT_GOALS_ENABLED = false;', 'const CONTACT_GOALS_ENABLED = true;');
  }
  vm.runInNewContext(script, {window, document});
  return listeners;
}
function contactClick(handler, key) {
  let prevented = false;
  const link = {getAttribute: name => {assert.equal(name, 'data-contact-goal'); return key;},
    get href() {throw Error('URL must not be read');}, get textContent() {throw Error('text must not be read');}};
  handler({target:{closest:selector => {assert.equal(selector, 'a[data-contact-goal]'); return link;}},
    preventDefault() { prevented = true; }});
  assert.equal(prevented, false);
}
test('contact goals are disabled by default and do not register click handlers or send data', () => {
  let calls = 0;
  assert.deepEqual(setupContact(false, () => {calls++;}), {});
  assert.equal(calls, 0);
});
test('prepared goals, when explicitly enabled for testing, send only fixed identifiers without reading link data', () => {
  const sent = [];
  const {click} = setupContact(true, (...args) => sent.push(args));
  for (const key of ['phone', 'email', 'profile', '__proto__', 'constructor', 'private@example.test']) contactClick(click, key);
  assert.deepEqual(sent, [
    [108401876, 'reachGoal', 'contact_phone_click'],
    [108401876, 'reachGoal', 'contact_email_click'],
    [108401876, 'reachGoal', 'setka_profile_click']
  ]);
  assert.doesNotMatch(JSON.stringify(sent), /private@example|mailto:|tel:/);
  click({target:null}); click({target:{closest:()=>null}});
  click({defaultPrevented:true, target:{closest:()=>{throw Error('cancelled click');}}});
  click({button:2, target:{closest:()=>{throw Error('non-primary click');}}});
  assert.equal(sent.length, 3);
  for (const ym of [undefined, () => {throw Error('blocked');}]) contactClick(setupContact(true, ym).click, 'phone');
});
test('prepared script is not loaded and only intended public pages mark contact links', () => {
  for (const page of ['index.html','career.html','contact.html']) {
    const html = fs.readFileSync(page, 'utf8');
    assert.doesNotMatch(html, /src="js\/contact-goals\.js"/, page);
    const links = [...html.matchAll(/<a\b[^>]*data-contact-goal="([^"]+)"[^>]*>/g)];
    for (const [tag, href] of html.matchAll(/<a\b[^>]*href="((?:tel|mailto):[^"]+)"[^>]*>/g)) {
      assert.ok(tag.includes(`data-contact-goal="${href.startsWith('tel:') ? 'phone' : 'email'}"`), page);
    }
    assert.ok(links.length, page);
    for (const [, key] of links) assert.ok(['phone','email','profile'].includes(key));
    for (const [tag, key] of links) {
      const href = tag.match(/href="([^"]+)"/)[1];
      assert.ok(key === 'phone' ? href.startsWith('tel:') : key === 'email' ? href.startsWith('mailto:') : href === 'https://set.ki/EYUBwz5', page);
    }
  }
  const sitemap = fs.readFileSync('sitemap.xml', 'utf8');
  for (const [, url] of sitemap.matchAll(/<loc>([^<]+)<\/loc>/g)) {
    const path = new URL(url).pathname.slice(1) || 'index.html';
    assert.doesNotMatch(fs.readFileSync(path, 'utf8'), /src="js\/contact-goals\.js"/, path);
  }
});

test('news navigation and footer remain present without inline analytics senders', () => {
  const trends = fs.readFileSync('trends.html','utf8');
  assert.match(trends, /id="nav-menu"/);
  assert.match(trends, /class="footer-column"/);
  assert.doesNotMatch(trends, /\b(?:window\.)?(?:ym|gtag)\s*\(/);
  assert.doesNotMatch(trends, /\btrackLegacyNavigation\b/);
});
