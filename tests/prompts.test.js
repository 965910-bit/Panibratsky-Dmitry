'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('prompts.html', 'utf8');
const script = html.match(/<script>\s*(function escapePrompt[\s\S]*?)<\/script>/)[1];
const prompts = JSON.parse(fs.readFileSync('data/prompts.json', 'utf8'));
const reviewed = prompts.filter(p => p.editorial_status === 'reviewed');
const drafts = prompts.filter(p => p.editorial_status === 'draft');
const byId = id => prompts.find(p => p.id === id);

function environment(fetch, navigator = {}) {
  const els = {};
  for (const id of ['promptSearch', 'filterQuality', 'filterRole', 'filterDiff', 'promptStatus', 'promptCount', 'promptMore', 'promptRetry', 'promptTbody', 'promptModalContent', 'promptModal', 'promptModalClose', 'promptCopyStatus']) {
    els[id] = { value: '', textContent: '', innerHTML: '', hidden: true, disabled: false,
      classList: { add() {}, remove() {}, contains() { return false; } }, addEventListener() {}, setAttribute() {}, contains() { return false; }, focus() {} };
  }
  els.filterQuality.value = 'reviewed';
  const ctx = { fetch, document: { getElementById: id => els[id], addEventListener() {} }, navigator, location: {hash: ''}, console, Number, setTimeout() {} };
  vm.createContext(ctx); vm.runInContext(script, ctx);
  return { ctx, els };
}

test('catalogue preserves all stable IDs while separating the substantive collection from the archive', () => {
  assert.equal(prompts.length, 3035);
  assert.deepEqual(prompts.map(p => p.id), Array.from({length:3035}, (_, i) => i + 1));
  assert.equal(reviewed.length, 102); assert.equal(drafts.length, 2933);
  assert.equal(new Set(reviewed.map(p => p.category)).size, 14);
  assert.ok(new Set(reviewed.map(p => p.subcategory)).size >= 80);
  assert.equal(new Set(reviewed.map(p => p.template)).size, reviewed.length);
  assert.ok(new Set(drafts.map(p => p.template)).size < drafts.length, 'duplicate drafts remain in the labelled archive, not the default collection');
  assert.ok(Buffer.byteLength(html) < 500000);
  assert.match(html, /102 содержательно проработанных сценария/);
  assert.match(html, /2933 записи старого каталога/);
  assert.match(html, /эта страница не отправляет запросы в ИИ/i);
  assert.match(html, /<option value="reviewed" selected>/);
  assert.match(html, /href="calculators.html"/);
  assert.match(fs.readFileSync('tools.html', 'utf8'), /href="prompts.html"/);
});

test('reviewed prompts have task-specific inputs, checks and boundaries, not just renamed boilerplate', () => {
  for (const item of reviewed) {
    assert.doesNotMatch(item.name, /^Промпт_\d+_/);
    assert.match(item.template, /\[[^\]]+\]/, item.name);
    assert.match(item.template, /не выдумывай/i, item.name);
    assert.match(item.template, /провер/i, item.name);
    assert.match(item.data, /без персональных данных и коммерческой тайны/i, item.name);
    assert.notEqual(item.example, 'Вход: описание ситуации → Выход: структурированный результат');
    assert.ok(item.template.length >= 400, item.name);
    assert.ok(['table', 'markdown', 'json'].includes(item.output_format), item.name);
  }
  const domainChecks = [
    [34, /валюты и налоговые базы/i], [44, /уровень сервиса цикла не равен fill rate/i],
    [58, /нулевом количестве отправлений/i], [67, /не задавай произвольные пороги/i],
    [71, /профильный специалист/i], [105, /не выводи размер партии только из порога/i],
    [118, /D > 0, S > 0 и H > 0[\s\S]*√\(2DS\/H\)/],
    [168, /нулевом времени показатель не определён/i], [193, /проверку владельцу договора и юристу/i],
    [203, /нулевой сумме факта показатель не определён/i], [436, /не смешивай валюты и налоговые базы/i],
    [790, /просроченные и заблокированные партии/i],
  ];
  for (const [id, expression] of domainChecks) assert.match(byId(id).template, expression, `prompt ${id}`);
  assert.equal(byId(319).output_format, 'json');
  assert.match(byId(320).template, /Уровень сервиса цикла не равен/);
  assert.match(byId(372).template, /При нулевой сумме факта проценты не определены/);
  assert.match(byId(661).template, /Порог не определяет размер заказа/);
});

test('archived records do not claim fabricated data, duration, role or difficulty and format matches their text', () => {
  for (const item of drafts) {
    assert.match(item.name, /^Промпт_\d+_/);
    assert.match(item.what, /Черновая заготовка/);
    assert.equal(item.time, 'Не оценено');
    assert.equal(item.tier, ''); assert.equal(item.role, ''); assert.equal(item.difficulty, '');
    assert.match(item.data, /не определены/i);
    assert.equal(item.output_format, item.template.match(/формате\s+(markdown|table|json|yaml|code)\b/i)[1].toLowerCase());
  }
});

test('five complete reviewed examples and correct worked calculations remain available without JavaScript', () => {
  const examples = html.match(/<section class="prompt-examples"[\s\S]*?<\/section>/)[0];
  const articles = [...examples.matchAll(/<article class="prompt-example" data-example-id="(\d+)">\s*<h3>(.*?)<\/h3>[\s\S]*?<blockquote>(.*?)<\/blockquote>\s*<\/article>/g)];
  assert.equal(articles.length, 5);
  for (const [, id, title, template] of articles) {
    const item = byId(Number(id));
    assert.equal(item.editorial_status, 'reviewed');
    assert.equal(title, item.name); assert.equal(template, item.template);
  }
  assert.doesNotMatch(examples, /<script|<noscript|\bhidden\b/i);
  assert.match(examples, /20 × 7 \+ 60 = 200/);
  assert.match(examples, /это не размер заказа/);
  assert.match(examples, /√\(2 × 1200 × 500 \/ 100\) ≈ 109,5/);
  assert.match(html, /<noscript><p>Пять примеров выше доступны без JavaScript/);
  assert.match(html, /<link rel="canonical" href="https:\/\/scm-news\.ru\/prompts\.html">/);
  const initialRows = [...html.matchAll(/onclick="openPrompt\((\d+)\)"/g)].map(m => Number(m[1]));
  assert.deepEqual(initialRows, reviewed.slice(0, 30).map(p => p.id));
  assert.ok(initialRows.every(id => byId(id).editorial_status === 'reviewed'));
});

test('default search and pagination only use substantive prompts, including high stable IDs', async () => {
  const { ctx, els } = environment(async () => ({ ok: true, json: async () => prompts }));
  await ctx.filterPrompts();
  assert.match(els.promptCount.textContent, /30 из 102/); assert.equal(els.promptMore.hidden, false);
  assert.doesNotMatch(els.promptTbody.innerHTML, /Промпт_6_/);
  ctx.promptLimit += 30; ctx.renderPromptRows();
  assert.match(els.promptCount.textContent, /60 из 102/);
  for (const [query, id] of [
    ['ABC XYZ', 2], ['транспортная логистика', 3], ['провести аудит scm процессов', 1],
    ['точка заказа и позиция запаса', 661], ['страховой запас при постоянном сроке поставки', 320],
    ['ротация партий по FIFO и FEFO', 319], ['оценка прогноза спроса', 372],
    ['EOQ', 118], ['436', 436], ['790', 790],
  ]) {
    els.promptSearch.value = query;
    await ctx.filterPrompts();
    assert.match(els.promptTbody.innerHTML, new RegExp(`id="prompt-${id}"`), query);
  }
  els.promptSearch.value = '3035'; await ctx.filterPrompts();
  assert.match(els.promptCount.textContent, /0 из 0/);
  assert.match(els.promptTbody.innerHTML, /Ничего не найдено/);
  els.promptSearch.value = 'точка заказа и позиция запаса';
  await ctx.filterPrompts(); await ctx.openPrompt(661);
  assert.match(els.promptModalContent.innerHTML, /Проработанный сценарий/);
  assert.match(els.promptModalContent.innerHTML, /Порог не определяет размер заказа/);
});

test('archive is opt-in, clears inapplicable filters and recommends a reviewed topic without breaking direct links', async () => {
  const { ctx, els } = environment(async () => ({ ok: true, json: async () => prompts }));
  await ctx.filterPrompts();
  els.filterRole.value = 'Critic'; els.filterDiff.value = 'High';
  els.filterQuality.value = 'draft';
  ctx.changePromptCollection(); await ctx.filterPrompts();
  assert.equal(els.filterRole.value, ''); assert.equal(els.filterDiff.value, '');
  assert.equal(els.filterRole.disabled, true); assert.equal(els.filterDiff.disabled, true);
  assert.match(els.promptCount.textContent, /30 из 2933/);
  els.promptSearch.value = 'клиентский путь'; await ctx.filterPrompts();
  assert.match(els.promptTbody.innerHTML, /id="prompt-6"/);
  assert.match(els.promptTbody.innerHTML, /Черновик/);
  await ctx.openPrompt(6);
  assert.match(els.promptModalContent.innerHTML, /Архивная заготовка, не проработана/);
  assert.match(els.promptModalContent.innerHTML, /openPrompt\(52\)/);
  await ctx.openPrompt(3035);
  assert.match(els.promptModalContent.innerHTML, /3035/);
  assert.match(els.promptModalContent.innerHTML, /Архивная заготовка/);
  els.filterQuality.value = 'reviewed'; ctx.changePromptCollection(); await ctx.filterPrompts();
  assert.equal(els.filterRole.disabled, false); assert.equal(els.filterDiff.disabled, false);
});

test('failed load keeps the static preview, retry succeeds and restores a direct archive link', async () => {
  let calls = 0;
  const { ctx, els } = environment(async () => { if (!calls++) throw Error('offline'); return { ok:true, json:async () => prompts }; });
  els.promptTbody.innerHTML = 'reviewed static preview';
  ctx.location.hash = '#prompt-3035';
  await ctx.filterPrompts();
  assert.equal(els.promptTbody.innerHTML, 'reviewed static preview');
  assert.match(els.promptStatus.textContent, /Не удалось/); assert.equal(els.promptRetry.hidden, false);
  await ctx.retryPrompts();
  assert.match(els.promptCount.textContent, /102/); assert.equal(els.promptRetry.hidden, true);
  assert.equal(els.promptStatus.textContent, ''); assert.equal(calls, 2);
  assert.match(els.promptModalContent.innerHTML, /Архивная заготовка/);
  assert.match(els.promptModalContent.innerHTML, /3035/);
  assert.match(script, /getElementById\('promptRetry'\)\.addEventListener\('click', retryPrompts\)/);
});

test('catalogue strings are escaped and copying uses the exact template', async () => {
  let copied;
  const { ctx, els } = environment(async () => ({ok:true,json:async()=>prompts}), {clipboard:{writeText:async value => {copied=value;}}});
  await ctx.filterPrompts();
  ctx.PROMPTS.push({...reviewed[0], id:999999, name:'<img src=x onerror=alert(1)>', template:'<script>alert(1)</script>'});
  els.promptSearch.value = '999999'; await ctx.filterPrompts();
  assert.doesNotMatch(els.promptTbody.innerHTML, /<img src=x/);
  assert.match(els.promptTbody.innerHTML, /&lt;img/);
  await ctx.openPrompt(999999);
  assert.doesNotMatch(els.promptModalContent.innerHTML, /<script>alert/);
  assert.match(els.promptModalContent.innerHTML, /&lt;script&gt;/);
  const button = {innerText:''}; ctx.copyPromptTemplate(661, button);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(copied, byId(661).template); assert.match(button.innerText, /Скопировано/);
  assert.match(els.promptCopyStatus.textContent, /Скопировано/);
});

test('dialog traps keyboard focus, returns it on Escape and handles unavailable clipboard', async () => {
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
    promptStatus:{textContent:''},promptRetry:{hidden:true},promptModalContent:{innerHTML:''},promptCopyStatus:{textContent:''}};
  const document = {activeElement:opener,body:{},getElementById:id=>nodes[id],addEventListener:(name,fn)=>{handlers[name]=fn;}};
  ctx={document,navigator:{},fetch:async()=>({ok:true,json:async()=>prompts}),console,Number};
  vm.createContext(ctx); vm.runInContext(script,ctx);
  await ctx.openPrompt(1);
  assert.equal(attrs['aria-hidden'],'false'); assert.equal(document.activeElement,closeButton);
  let prevented=false;
  handlers.keydown({key:'Tab',shiftKey:true,preventDefault(){prevented=true;}});
  assert.equal(prevented,true); assert.equal(document.activeElement,copyButton);
  prevented=false; handlers.keydown({key:'Tab',shiftKey:false,preventDefault(){prevented=true;}});
  assert.equal(prevented,true); assert.equal(document.activeElement,closeButton);
  const copy={innerText:''}; assert.doesNotThrow(()=>ctx.copyPromptTemplate(1,copy)); assert.match(copy.innerText,/Не удалось/);
  handlers.keydown({key:'Escape',preventDefault(){}});
  assert.equal(attrs['aria-hidden'],'true'); assert.equal(document.activeElement,opener);
});

test('CI runs real-browser Prompt Hub regression', () => {
  const workflow = fs.readFileSync('.github/workflows/site-tests.yml', 'utf8');
  assert.match(workflow, /node --test tests\/prompts-browser\.test\.cjs/);
});
