'use strict';
(function (root) {
  function parse(values, count) {
    if (!Array.isArray(values) || values.length !== count) return null;
    const result = values.map(value => {
      if (typeof value !== 'string') return NaN;
      const s = value.trim();
      if (!/^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(s)) return NaN;
      const n = Number(s);
      if (n === 0 && /[1-9]/.test(s.split(/[eE]/)[0])) return NaN;
      return n;
    });
    return result.every(Number.isFinite) ? result : null;
  }
  function turnover(values) {
    const v = parse(values, 3);
    if (!v || v[0] < 0 || v[1] <= 0 || !Number.isSafeInteger(v[2]) || v[2] <= 0) return null;
    const ratio = v[0] / v[1];
    if (!Number.isFinite(ratio) || (v[0] > 0 && ratio === 0)) return null;
    return ratio;
  }
  function turnoverDays(values) {
    const ratio = turnover(values);
    if (ratio === null) return null;
    if (ratio === 0) return { ratio, days: null };
    const days = Number(values[2]) / ratio;
    if (!Number.isFinite(days) || days <= 0) return null;
    return { ratio, days };
  }
  // Canonical positive decimal, used only when two parsed values collapse to the same float.
  function decimalKey(value) {
    const parts = value.trim().replace(/^\+/, '').toLowerCase().split('e');
    const mantissa = parts[0].split('.');
    let digits = (mantissa[0] + (mantissa[1] || '')).replace(/^0+/, '');
    const trailing = (digits.match(/0+$/) || [''])[0].length;
    digits = digits.slice(0, digits.length - trailing);
    const exponent = Number(parts[1] || 0) - (mantissa[1] || '').length + trailing;
    return `${digits}e${exponent}`;
  }
  function fillRate(values, mode) {
    const v = parse(values, 2);
    if (!v || v[0] <= 0 || v[1] < 0 || v[1] > v[0] || !['fulfilled', 'shortage'].includes(mode)) return null;
    if (v[1] === v[0] && decimalKey(values[0]) !== decimalKey(values[1])) return null;
    const supplied = mode === 'fulfilled' ? v[1] : v[0] - v[1];
    const fraction = supplied / v[0];
    const result = fraction * 100;
    if (!Number.isFinite(result) || (supplied > 0 && (fraction === 0 || result === 0))) return null;
    // Reject a falsely perfect result if floating-point arithmetic loses a real shortage.
    if ((mode === 'shortage' && v[1] > 0 && (supplied === v[0] || result === 100)) ||
        (mode === 'fulfilled' && v[1] < v[0] && result === 100)) return null;
    return result;
  }
  function formatFillRate(result) {
    if (!Number.isFinite(result) || result < 0 || result > 100) return null;
    if (result > 0 && result < 0.005) return result.toExponential(2);
    if (result < 100 && Number(result.toFixed(2)) === 100) return String(result);
    return result.toFixed(2);
  }
  const api = Object.freeze({ turnover, turnoverDays, fillRate, formatFillRate });
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.SCMInventoryMetrics = api;
})(typeof window !== 'undefined' ? window : null);
