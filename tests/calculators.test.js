const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const html = fs.readFileSync('calculators.html', 'utf8');
const scripts = [...html.matchAll(/<script(?![^>]*(?:src|application\/ld\+json))[^>]*>([\s\S]*?)<\/script>/gi)];
const elements = new Map();
function element(id) {
  if (!elements.has(id)) elements.set(id, { value: '', textContent: '', style: {} });
  return elements.get(id);
}
let alerts = [];
const context = { document: { getElementById: element, addEventListener() {} }, alert: text => alerts.push(text), console, Number, Math, SCMInventory: require('../js/inventory-models.js'), SCMInventoryMetrics: require('../js/inventory-metrics.js'), SCMTransportEstimate: require('../js/transport-estimate.js') };
vm.createContext(context);
for (const match of scripts) vm.runInContext(match[1], context);
function set(id, value) { element(id).value = String(value); }
set('ss-max-demand', 120); set('ss-avg-demand', 100); set('ss-lead-time', 7);
context.calculateSafetyStock();
assert.strictEqual(element('safety-stock-value').textContent, '140 единиц');
assert.match(element('safety-stock-explanation').textContent, /не гарантирует/);
set('ss-max-demand', 90); alerts = []; context.calculateSafetyStock(); assert.strictEqual(alerts.length, 1);
set('rop-demand', 100); set('rop-lead-time', 5); set('rop-safety-stock', 0); alerts = [];
context.calculateReorderPoint(); assert.strictEqual(alerts.length, 0); assert.strictEqual(element('rop-value').textContent, '500 единиц');
set('fill-total-demand', 100); set('fill-stockouts', 0); context.calculateFillRate();
assert.strictEqual(element('fill-rate-value').textContent, '100.00%');
set('transp-distance', 500); set('transp-rate', 15); set('transp-additional', 2000); context.calculateTransportCost();
assert.match(element('transport-cost-explanation').textContent, /9500|9,500|9 500/);
set('eoq-demand', -1); set('eoq-order-cost', 500); set('eoq-holding-cost', 20); alerts = [];
context.calculateEOQ(); assert.strictEqual(alerts.length, 1);
// The two standalone tools reject invalid or unrepresentable inputs instead of
// silently calculating with defaults that differ from what the visitor entered.
const standalone = require('../js/standalone-calculators.js');
assert.deepStrictEqual(standalone.reorderPoint({demand:25,sigma:6,lead:7,service:1.65}),
  {ok:true,safety:27,reorder:202,leadDemand:175});
assert.deepStrictEqual(standalone.demurrage({trucks:6,hours:2.5,rate:2500,days:22}),
  {ok:true,day:37500,month:825000,year:9900000});
for (const [field, value] of [['demand',-1],['demand',NaN],['sigma',-1],['lead',0],['lead',1.5],['service',1.7]]) {
  assert.strictEqual(standalone.reorderPoint({...{demand:25,sigma:6,lead:7,service:1.65},[field]:value}).field, field);
}
for (const [field, value] of [['trucks',-1],['trucks',0.5],['hours',NaN],['hours',-1],['rate',-1],['days',0],['days',32],['days',1.5]]) {
  assert.strictEqual(standalone.demurrage({...{trucks:6,hours:2.5,rate:2500,days:22},[field]:value}).field, field);
}
assert.strictEqual(standalone.reorderPoint({demand:1e308,sigma:6,lead:7,service:1.65}).ok, false);
assert.strictEqual(standalone.demurrage({trucks:6,hours:1e308,rate:2500,days:22}).ok, false);
assert.deepStrictEqual(standalone.demurrage({trucks:0,hours:2.25,rate:0.05,days:1}),
  {ok:true,day:0,month:0,year:0});
console.log('Calculator scenarios passed');
