/* Calculations stay in the browser; invalid inputs never produce a substituted result. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root && root.document) {
    root.document.addEventListener('DOMContentLoaded', () => api.mount(root.document));
  }
})(typeof window === 'object' ? window : globalThis, function () {
  'use strict';

  const services = [1.28, 1.65, 2.05, 2.33];
  const nonnegative = value => Number.isFinite(value) && value >= 0;
  const whole = value => Number.isSafeInteger(value);
  const fail = (field, message) => ({ ok: false, field, message });
  const tooLarge = values => values.some(value => !Number.isFinite(value) || value > Number.MAX_SAFE_INTEGER);

  function reorderPoint({ demand, sigma, lead, service }) {
    if (!nonnegative(demand)) return fail('demand', 'Укажите неотрицательный средний спрос.');
    if (!nonnegative(sigma)) return fail('sigma', 'Укажите неотрицательное стандартное отклонение.');
    if (!whole(lead) || lead < 1) return fail('lead', 'Срок поставки должен быть целым числом не менее одного дня.');
    if (!services.includes(service)) return fail('service', 'Выберите доступный уровень сервиса.');
    const leadDemand = demand * lead;
    const safety = service * sigma * Math.sqrt(lead);
    const reorder = leadDemand + safety;
    if (tooLarge([leadDemand, safety, reorder])) {
      return fail(null, 'Результат слишком велик для точного расчёта. Уменьшите значения.');
    }
    return { ok: true, safety: Math.ceil(safety), reorder: Math.ceil(reorder), leadDemand: Math.round(leadDemand) };
  }

  function demurrage({ trucks, hours, rate, days }) {
    if (!whole(trucks) || trucks < 0) return fail('trucks', 'Количество машин должно быть неотрицательным целым числом.');
    if (!nonnegative(hours)) return fail('hours', 'Укажите неотрицательное число часов простоя.');
    if (!nonnegative(rate)) return fail('rate', 'Укажите неотрицательную ставку часа простоя.');
    if (!whole(days) || days < 1 || days > 31) return fail('days', 'Число рабочих дней в месяце должно быть целым числом от 1 до 31.');
    const day = trucks * hours * rate;
    const month = day * days;
    const year = month * 12;
    if (tooLarge([day, month, year])) {
      return fail(null, 'Результат слишком велик для точного расчёта. Уменьшите значения.');
    }
    return { ok: true, day: Math.round(day), month: Math.round(month), year: Math.round(year) };
  }

  function mount(doc) {
    const container = doc.querySelector('[data-standalone-calculator]');
    if (!container) return;
    const kind = container.getAttribute('data-standalone-calculator');
    const config = kind === 'rop'
      ? { ids: ['demand', 'sigma', 'lead', 'service'], outputs: ['ss', 'rop', 'ltDemand'], calculate: reorderPoint }
      : kind === 'demurrage'
        ? { ids: ['trucks', 'hours', 'rate', 'days'], outputs: ['dayCost', 'monthCost', 'yearCost'], calculate: demurrage }
        : null;
    if (!config) return;
    const fields = Object.fromEntries(config.ids.map(id => [id, doc.getElementById(id)]));
    const outputs = config.outputs.map(id => doc.getElementById(id));
    const error = doc.getElementById('calc-error');
    if (!error || Object.values(fields).some(field => !field) || outputs.some(output => !output)) return;
    const format = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 0 });

    function update() {
      const input = Object.fromEntries(config.ids.map(id => [id,
        id === 'service' ? Number(fields[id].value) : fields[id].valueAsNumber]));
      const result = config.calculate(input);
      Object.values(fields).forEach(field => field.removeAttribute('aria-invalid'));
      if (!result.ok) {
        outputs.forEach(output => { output.textContent = '—'; });
        if (result.field) fields[result.field].setAttribute('aria-invalid', 'true');
        error.textContent = result.message;
        error.hidden = false;
        return;
      }
      error.hidden = true;
      error.textContent = '';
      const numbers = kind === 'rop'
        ? [result.safety, result.reorder, result.leadDemand]
        : [result.day, result.month, result.year];
      const suffix = kind === 'rop' ? ' шт.' : ' ₽';
      outputs.forEach((output, index) => { output.textContent = format.format(numbers[index]) + suffix; });
    }
    Object.values(fields).forEach(field => {
      field.addEventListener('input', update);
      if (field.tagName === 'SELECT') field.addEventListener('change', update);
    });
    update();
  }

  return { reorderPoint, demurrage, mount };
});
