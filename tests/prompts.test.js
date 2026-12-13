'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('prompts.html', 'utf8');
const script = html.match(/<script>\s*(function escapePrompt[\s\S]*?)<\/script>/)[1];
const prompts = JSON.parse(fs.readFileSync('data/prompts.json', 'utf8'));
function environment(fetch) {
  const els = {};
  for (const id of ['promptSearch', 'filterTier', 'filterRole', 'filterDiff', 'promptStatus', 'promptCount', 'promptMore', 'promptRetry', 'promptTbody', 'promptModalContent', 'promptModal', 'promptModalClose']) {
    els[id] = { value: '', textContent: '', innerHTML: '', hidden: true, classList: { add() {}, remove() {}, contains() { return false; } }, addEventListener() {}, setAttribute() {}, contains() { return false; }, focus() {} };
  }
  const ctx = { fetch, document: { getElementById: id => els[id], addEventListener() {} }, navigator: {}, console, Number };
  vm.createContext(ctx); vm.runInContext(script, ctx);
  return { ctx, els };
}
test('catalogue data is complete, unique and page keeps a static preview', () => {
  assert.equal(prompts.length, 3035);
  assert.equal(new Set(prompts.map(p => p.id)).size, 3035);
  assert.equal(prompts[0].id, 1); assert.equal(prompts.at(-1).id, 3035);
  assert.ok(Buffer.byteLength(html) < 500000);
  assert.equal((html.match(/onclick="openPrompt\(\d+\)"/g) || []).length, 30);
});
test('CI also runs the real-browser and no-JavaScript Prompt Hub regression', () => {
  const workflow = fs.readFileSync('.github/workflows/site-tests.yml', 'utf8');
  assert.match(workflow, /node --test tests\/prompts-browser\.test\.cjs/);
});
test('five useful examples are real catalogue templates available in static HTML', () => {
  const examples = html.match(/<section class="prompt-examples"[\s\S]*?<\/section>/)[0];
  const articles = [...examples.matchAll(/<article class="prompt-example" data-example-id="(\d+)">\s*<h3>(.*?)<\/h3>[\s\S]*?<blockquote>(.*?)<\/blockquote>\s*<\/article>/g)];
  assert.equal(articles.length, 5);
  for (const [, id, title, template] of articles) {
    const item = prompts.find(p => p.id === Number(id));
    assert.ok(item, `unknown example ${id}`);
    assert.equal(title, item.name);
    assert.equal(template, item.template);
  }
  assert.doesNotMatch(examples, /<script|<noscript|\bhidden\b/i);
  assert.match(examples, /20 × 7 \+ 60 = 200/);
  assert.match(examples, /это не размер заказа/);
  assert.match(html, /<noscript><p>Пять примеров выше доступны без JavaScript/);
  assert.match(html, /<link rel="canonical" href="https:\/\/scm-news\.ru\/prompts\.html">/);
});
test('reviewed examples contain specific inputs, checks and limits', () => {
  const ids = [1, 2, 3, 4, 5, 47, 126, 154, 202, 319, 320, 337, 372, 661];
  const reviewed = ids.map(id => prompts.find(item => item.id === id));
  assert.ok(reviewed.every(Boolean), 'reviewed prompts must retain their stable IDs');
  assert.equal(new Set(reviewed.map(item => item.template)).size, ids.length);
  for (const item of reviewed) {
    assert.doesNotMatch(item.name, /^Промпт_\d+_/);
    assert.match(item.template, /\[[^\]]+\]/);
    assert.match(item.template, /не выдумывай/i);
    assert.match(item.template, /провер/i);
    assert.match(item.data, /без персональных данных и коммерческой тайны/i);
    assert.notEqual(item.example, 'Вход: описание ситуации → Выход: структурированный результат');
  }
  const byId = id => prompts.find(item => item.id === id);
  assert.equal(byId(319).output_format, 'json');
  assert.match(byId(320).template, /Уровень сервиса цикла не равен/);
  assert.match(byId(372).template, /При нулевой сумме факта проценты не определены/);
  assert.match(byId(661).template, /Порог не определяет размер заказа/);
});
test('load, filter, paginate and open a prompt', async () => {
  const { ctx, els } = environment(async () => ({ ok: true, json: async () => prompts }));
  await ctx.filterPrompts();
  assert.match(els.promptCount.textContent, /30 из 3035/); assert.equal(els.promptMore.hidden, false);
  els.promptSearch.value = prompts[0].name;
  await ctx.filterPrompts(); assert.match(els.promptTbody.innerHTML, /prompt-1/);
  await ctx.openPrompt(3035); assert.match(els.promptModalContent.innerHTML, /3035/);
});
test('search finds generated names, categories, tasks and numeric IDs with normal spaces', async () => {
  const { ctx, els } = environment(async () => ({ ok: true, json: async () => prompts }));
  for (const [query, id] of [
    ['  КЛИЕНТСКИЙ   ПУТЬ  ', 6],
    ['ABC XYZ', 2],
    ['транспортная логистика', 3],
    ['провести аудит scm процессов', 1],
    ['точка заказа и позиция запаса', 661],
    ['страховой запас при постоянном сроке поставки', 320],
    ['ротация партий по FIFO и FEFO', 319],
    ['оценка прогноза спроса', 372],
    ['3035', 3035],
  ]) {
    els.promptSearch.value = query;
    await ctx.filterPrompts();
    assert.match(els.promptTbody.innerHTML, new RegExp(`id="prompt-${id}"`), query);
  }
  els.filterTier.value = 'L4'; els.promptSearch.value = prompts[0].name;
  await ctx.filterPrompts(); assert.equal(els.promptTbody.innerHTML, '');
});
test('reviewed reorder-point prompt opens with its safety caveat', async () => {
  const { ctx, els } = environment(async () => ({ ok: true, json: async () => prompts }));
  els.promptSearch.value = 'точка заказа и позиция запаса';
  await ctx.filterPrompts();
  assert.match(els.promptTbody.innerHTML, /id="prompt-661"/);
  await ctx.openPrompt(661);
  assert.match(els.promptModalContent.innerHTML, /Точка заказа и позиция запаса/);
  assert.match(els.promptModalContent.innerHTML, /Порог не определяет размер заказа/);
  assert.match(els.promptModalContent.innerHTML, /без персональных данных и коммерческой тайны/);
});
test('failed fetch retains preview, exposes retry, and successful retry clears error', async () => {
  let calls = 0;
  const { ctx, els } = environment(async () => { if (!calls++) throw Error('offline'); return { ok: true, json: async () => prompts }; });
  els.promptTbody.innerHTML = 'static preview';
  await ctx.filterPrompts(); assert.equal(els.promptTbody.innerHTML, 'static preview'); assert.match(els.promptStatus.textContent, /Не удалось/);
  assert.equal(els.promptRetry.hidden, false);
  await ctx.filterPrompts(); assert.match(els.promptCount.textContent, /3035/);
  assert.equal(els.promptRetry.hidden, true); assert.equal(els.promptStatus.textContent, '');
  assert.equal(calls, 2);
  assert.match(html, /<button type="button" id="promptRetry" hidden>/);
  assert.match(script, /getElementById\('promptRetry'\)\.addEventListener\('click', filterPrompts\)/);
});

test('prompt dialog supports keyboard focus, escape, return focus and unavailable clipboard', async () => {
  const handlers = {}, attrs = {}, classes = new Set();
  let ctx, closeButton, copyButton;
  const opener = {isConnected:true, focus() {ctx.document.activeElement=this;}};
  const search = {focus() {ctx.document.activeElement=this;}};
  closeButton = {focus() {ctx.document.activeElement=this;}};
  copyButton = {focus() {ctx.document.activeElement=this;}};
  const modal = {classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),contains:x=>classes.has(x)},
    setAttribute:(k,v)=>{attrs[k]=v;}, contains:x=>x===closeButton||x===copyButton,
    querySelectorAll:()=>[closeButton,copyButton]};
  const nodes = {promptModal:modal,promptModalClose:closeButton,promptSearch:search,
    promptStatus:{textContent:''},promptRetry:{hidden:true},promptModalContent:{innerHTML:''}};
  const document = {activeElement:opener,body:{},getElementById:id=>nodes[id],addEventListener:(name,fn)=>{handlers[name]=fn;}};
  ctx={document,navigator:{},fetch:async()=>({ok:true,json:async()=>prompts}),console,Number};
  vm.createContext(ctx); vm.runInContext(script,ctx);
  await ctx.openPrompt(1);
  assert.equal(attrs['aria-hidden'],'false'); assert.equal(document.activeElement,closeButton);
  let prevented=false;
  handlers.keydown({key:'Tab',shiftKey:true,preventDefault(){prevented=true;}});
  assert.equal(prevented,true);assert.equal(document.activeElement,copyButton);
  prevented=false;handlers.keydown({key:'Tab',shiftKey:false,preventDefault(){prevented=true;}});
  assert.equal(prevented,true);assert.equal(document.activeElement,closeButton);
  const copy={innerText:''};assert.doesNotThrow(()=>ctx.copyPromptTemplate(1,copy));assert.match(copy.innerText,/Не удалось/);
  handlers.keydown({key:'Escape',preventDefault(){}});
  assert.equal(attrs['aria-hidden'],'true');assert.equal(document.activeElement,opener);
});
