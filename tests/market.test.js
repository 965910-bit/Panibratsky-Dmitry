'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { validateMarketData, hiringWeeks, loadMarketCard } = require('../js/market');
const now = Date.parse('2026-11-16T12:00:00Z');
function data(overrides = {}) {
  return { schema_version: 1, source: 'hh.ru API', queries: ['склад'], date_from: '2026-10-17',
    total_vacancies: 10, salary_sample_size: 2, salary_stats: { avg: 50000 },
    top_skills: [], avg_salary_by_region: {}, updated_at: '2026-11-16T10:00:00Z', ...overrides };
}
test('rejects old examples, malformed samples and future dates', () => {
  assert.equal(validateMarketData({ current: data() }, now), null);
  assert.equal(validateMarketData(data({ salary_sample_size: 11 }), now), null);
  assert.equal(validateMarketData(data({ updated_at: '2026-11-17T00:00:00Z' }), now), null);
  assert.equal(validateMarketData(data({ salary_sample_size: 0, salary_stats: { avg: 0 } }), now), null);
  assert.ok(validateMarketData(data({ salary_sample_size: 0, salary_stats: { avg: null } }), now));
  assert.equal(validateMarketData(data(), now).stale, false);
  assert.equal(validateMarketData(data({ updated_at: '2026-11-01T10:00:00Z' }), now).stale, true);
});
test('hiring calculator uses user-supplied rate and rejects invalid inputs', () => {
  assert.equal(hiringWeeks(10, 3), 4);
  assert.equal(hiringWeeks(1, 0.5), 2);
  for (const [count, rate] of [[0, 1], [1, 0], [1.5, 1], [1, Infinity], [100001, 1]]) assert.equal(hiringWeeks(count, rate), null);
});
test('failed or historical data displays unavailable status', async () => {
  const target = { replaceChildren(...nodes) { this.nodes = nodes; } };
  global.document = { getElementById: () => target, createElement: tag => ({ tag, textContent: '', className: '' }) };
  try {
    assert.equal(await loadMarketCard('x', 'x', async () => ({ ok: true, json: async () => ({ current: data() }) })), false);
    assert.match(target.nodes[0].textContent, /недоступна/);
    assert.equal(await loadMarketCard('x', 'x', async () => { throw Error('offline'); }), false);
    assert.match(target.nodes[0].textContent, /недоступна/);
  } finally { delete global.document; }
});
test('region filtering and sorting operate on region averages only', () => {
  const { filterRegions } = require('../js/market');
  const rows = { 'Москва': 90000, 'Мурманск': 60000, 'Сургут': 110000, 'Пусто': null };
  assert.deepEqual(filterRegions(rows, 'М', 'name').map(x => x[0]), ['Москва', 'Мурманск']);
  assert.deepEqual(filterRegions(rows).map(x => x[0]), ['Сургут', 'Москва', 'Мурманск']);
  assert.deepEqual(filterRegions(rows, 'нет'), []);
});
test('timeline is bounded relative to the snapshot date, not today', () => {
  const { filterTimeline } = require('../js/market');
  const rows = [{date:'2026-11-01',count:2},{date:'2026-11-10',count:3},{date:'2026-11-16',count:1},{date:'2026-11-17',count:99}];
  assert.deepEqual(filterTimeline(rows, Date.parse('2026-11-16T12:00:00Z'), 7).map(x=>x.date), ['2026-11-10','2026-11-16']);
});

test('trend comparisons need comparable actual snapshots near each target', () => {
  const { trendComparison } = require('../js/market');
  const current = data({total_vacancies: 120, updated_at: '2026-11-16T12:00:00Z'});
  const snapshots = [{updated_at:'2026-11-09T12:00:00Z', total_vacancies:100, queries:['склад']},
    {updated_at:'2026-10-17T12:00:00Z', total_vacancies:150, queries:['склад']},
    {updated_at:'2026-11-15T12:00:00Z', total_vacancies:1, queries:['склад']}];
  assert.equal(trendComparison(current, snapshots, 7).delta, 20);
  assert.equal(trendComparison(current, snapshots, 7).percent, 20);
  assert.equal(trendComparison(current, snapshots, 30).delta, -30);
  assert.equal(trendComparison(current, [], 7), null);
  assert.equal(trendComparison({...current, queries:['доставка']}, snapshots, 7), null);
  assert.equal(trendComparison(current, [{...snapshots[0], total_vacancies:0}], 7), null);
});
