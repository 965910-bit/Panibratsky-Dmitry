'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {calculate, install} = require('../js/lcl-wm-calculator.js');

const cargo = {mass: '1800', volume: '3,6', minimum: '2', rate: '60', extra: ''};

test('W/M compares tariff units, respects the explicit minimum and does not invent missing fees', () => {
  assert.deepEqual(calculate(cargo), {byMass: 1.8, byVolume: 3.6, base: 3.6, freight: 216, extra: null, knownComponents: null});
  assert.equal(calculate({...cargo, extra: '70'}).knownComponents, 286);
  assert.deepEqual(calculate({mass: '900', volume: '0.4', minimum: '2', rate: '60', extra: '0'}),
    {byMass: 0.9, byVolume: 0.4, base: 2, freight: 120, extra: 0, knownComponents: 120});
  const massBased = calculate({mass: '4500', volume: '1,5', minimum: '0', rate: '10', extra: ''});
  assert.equal(massBased.base, 4.5);
  assert.equal(massBased.freight, 45);
  const tie = calculate({mass: '1000', volume: '1', minimum: '1', rate: '9', extra: ''});
  assert.equal(tie.base, 1);
  assert.equal(tie.freight, 9);
});

test('missing terms, invalid numbers and unreasonably large inputs are rejected by field', () => {
  for (const [field, value] of [
    ['mass', ''], ['mass', '0'], ['mass', '-1'], ['volume', '0'], ['volume', '1e2'],
    ['minimum', ''], ['minimum', '-0.1'], ['rate', ''], ['rate', '0'],
    ['extra', '-1'], ['extra', '1,2345678'], ['extra', '1.000.000'],
    ['mass', '1000000.000001'], ['volume', 'Infinity'], ['rate', '<script>'], ['rate', '1,2.3']
  ]) {
    assert.equal(calculate({...cargo, [field]: value}).errorField, field, `${field}: ${value}`);
  }
  assert.equal(calculate({...cargo, mass: '1000000', minimum: '0', extra: '0'}).base, 1000);
  assert.equal(calculate({...cargo, volume: ' .000001 '}).error, undefined);
  assert.equal(calculate({...cargo, extra: '   '}).knownComponents, null);
});

test('calculation uses the full input precision rather than display rounding', () => {
  const result = calculate({mass: '1234.567', volume: '0.1', minimum: '0', rate: '100', extra: '0.05'});
  assert.ok(Math.abs(result.byMass - 1.234567) < 1e-12);
  assert.ok(Math.abs(result.freight - 123.4567) < 1e-10);
  assert.ok(Math.abs(result.knownComponents - 123.5067) < 1e-10);
});

test('form enhancement does not store or transmit values and missing DOM is safe', () => {
  assert.doesNotThrow(() => install(null));
  assert.doesNotThrow(() => install({getElementById: () => null}));
  const source = fs.readFileSync('js/lcl-wm-calculator.js', 'utf8');
  assert.doesNotMatch(source, /innerHTML|fetch\s*\(|XMLHttpRequest|localStorage|sessionStorage|document\.cookie|\.ym\(|\.gtag\(/);
  const page = fs.readFileSync('scm-reading-practice.html', 'utf8');
  assert.match(page, /<form id="lcl-wm-form" class="panel" hidden novalidate/);
  assert.match(page, /<button type="submit" disabled>Рассчитать W\/M<\/button>/);
  assert.match(page, /<script src="js\/lcl-wm-calculator.js" defer><\/script>/);
});
