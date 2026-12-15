/* One explicitly defined W/M scenario. No network requests, analytics or storage. */
(function (root, factory) {
  'use strict';
  const calculator = factory();
  if (typeof module === 'object' && module.exports) module.exports = calculator;
  else calculator.install(root.document);
})(typeof window !== 'undefined' ? window : globalThis, function () {
  'use strict';

  const limit = 1000000;
  const decimal = /^(?:\d+(?:[.,]\d{1,6})?|[.,]\d{1,6})$/;
  const fields = [
    ['mass', 'массу брутто', false],
    ['volume', 'объём', false],
    ['minimum', 'договорный минимум', true],
    ['rate', 'ставку', false],
    ['extra', 'дополнительные сборы', true]
  ];

  function calculate(input) {
    const values = {};
    for (const [name, label, zeroAllowed] of fields) {
      const raw = typeof input[name] === 'string' ? input[name].trim() : '';
      if (name === 'extra' && raw === '') {
        values.extra = null;
        continue;
      }
      const value = decimal.test(raw) ? Number(raw.replace(',', '.')) : NaN;
      if (!Number.isFinite(value) || value > limit || (zeroAllowed ? value < 0 : value <= 0)) {
        return {errorField: name, error: `Проверьте ${label}: ${zeroAllowed ? 'неотрицательное' : 'положительное'} число не больше 1 000 000, до шести знаков после запятой или точки.`};
      }
      values[name] = value;
    }
    // This is a numerical tariff convention, not a physical conversion of m³ to tonnes.
    const byMass = values.mass / 1000;
    const byVolume = values.volume;
    const base = Math.max(byMass, byVolume, values.minimum);
    const freight = base * values.rate;
    return {byMass, byVolume, base, freight, extra: values.extra,
      knownComponents: values.extra === null ? null : freight + values.extra};
  }

  function number(value, digits) {
    const rounded = new Intl.NumberFormat('ru-RU', {maximumFractionDigits: digits}).format(value);
    if (value > 0 && Number(rounded.replace(/\s/g, '').replace(',', '.')) === 0) {
      return 'менее ' + new Intl.NumberFormat('ru-RU', {maximumFractionDigits: digits}).format(10 ** -digits);
    }
    return rounded;
  }

  function install(document) {
    if (!document) return;
    const form = document.getElementById('lcl-wm-form');
    const output = document.getElementById('lcl-wm-output');
    if (!form || !output) return;
    const button = form.querySelector('button[type="submit"]');
    if (!button || !fields.every(([name]) => form.elements[name])) return;
    form.addEventListener('input', function (event) {
      output.textContent = '';
      if (event.target && event.target.removeAttribute) event.target.removeAttribute('aria-invalid');
    });
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      for (const [name] of fields) form.elements[name].removeAttribute('aria-invalid');
      const input = {};
      for (const [name] of fields) input[name] = form.elements[name].value;
      const result = calculate(input);
      if (result.error) {
        output.textContent = result.error;
        form.elements[result.errorField].setAttribute('aria-invalid', 'true');
        form.elements[result.errorField].focus();
        return;
      }
      const base = `По массе: ${number(result.byMass, 6)}; по объёму: ${number(result.byVolume, 6)}; база с минимумом: ${number(result.base, 6)} W/M. Фрахт: примерно ${number(result.freight, 2)} денежных единиц.`;
      const extra = result.extra === null
        ? ' Известные дополнительные сборы не указаны; полная стоимость неизвестна.'
        : ` Введённые сборы: примерно ${number(result.extra, 2)}; сумма введённых компонентов: примерно ${number(result.knownComponents, 2)} денежных единиц. Прочие сборы и налоги могут быть неизвестны.`;
      output.textContent = base + extra + ' Округление только для отображения; условия перевозчика проверяют отдельно.';
    });
    // Hide the form until its submit handler exists: without JS the examples remain available.
    button.disabled = false;
    form.hidden = false;
  }

  return {calculate, install};
});
