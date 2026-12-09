/* Permian Analytics — calculation core (pure functions, no DOM).
   Used by analytics.html and by validate_analytics.py (via Node) so every number can be checked offline.
   Conventions: series are arrays aligned to monthly periods; missing values are null; percentages are in % (not fractions). */
(function (root) {
  'use strict';
  var PA = {};
  var isNum = PA.isNum = function (v) { return typeof v === 'number' && isFinite(v); };

  /* Calendar */
  PA.daysInMonth = function (period) { var y = +period.slice(0, 4), m = +period.slice(5, 7); return new Date(Date.UTC(y, m, 0)).getUTCDate(); };

  /* Changes: pct(a, base) = (a / base − 1) · 100 */
  PA.pct = function (a, b) { return isNum(a) && isNum(b) && b !== 0 ? (a / b - 1) * 100 : null; };
  PA.mom = function (v, i) { return i >= 1 ? PA.pct(v[i], v[i - 1]) : null; };
  PA.yoy = function (v, i) { return i >= 12 ? PA.pct(v[i], v[i - 12]) : null; };
  PA.yoyArr = function (v) { return v.map(function (_, i) { return PA.yoy(v, i); }); };
  PA.diff = function (v, i) { return i >= 1 && isNum(v[i]) && isNum(v[i - 1]) ? v[i] - v[i - 1] : null; };

  /* Trailing mean over n months; null unless all n values exist */
  PA.rolling = function (v, i, n) {
    if (i < n - 1) return null;
    var s = 0;
    for (var k = i - n + 1; k <= i; k++) { if (!isNum(v[k])) return null; s += v[k]; }
    return s / n;
  };
  PA.mean = function (a) { var s = 0, n = 0; a.forEach(function (x) { if (isNum(x)) { s += x; n++; } }); return n ? s / n : null; };
  PA.sum = function (a) { var s = 0, n = 0; a.forEach(function (x) { if (isNum(x)) { s += x; n++; } }); return n ? s : null; };

  /* Compound annual growth between two levels separated by `months` months: ((b/a)^(12/months) − 1) · 100 */
  PA.cagr = function (a, b, months) {
    if (!isNum(a) || !isNum(b) || a <= 0 || b <= 0 || months <= 0) return null;
    return (Math.pow(b / a, 12 / months) - 1) * 100;
  };

  /* Pearson correlation and least-squares line (needs >= 3 pairs and variance in both) */
  PA.pearson = function (xs, ys) {
    var n = xs.length; if (n < 3) return null;
    var mx = PA.mean(xs), my = PA.mean(ys), sxx = 0, syy = 0, sxy = 0;
    for (var i = 0; i < n; i++) { var dx = xs[i] - mx, dy = ys[i] - my; sxx += dx * dx; syy += dy * dy; sxy += dx * dy; }
    return sxx > 0 && syy > 0 ? sxy / Math.sqrt(sxx * syy) : null;
  };
  PA.linreg = function (xs, ys) {
    var n = xs.length; if (n < 3) return null;
    var mx = PA.mean(xs), my = PA.mean(ys), sxx = 0, sxy = 0;
    for (var i = 0; i < n; i++) { sxx += (xs[i] - mx) * (xs[i] - mx); sxy += (xs[i] - mx) * (ys[i] - my); }
    if (sxx <= 0) return null;
    var slope = sxy / sxx;
    return { slope: slope, intercept: my - slope * mx, r: PA.pearson(xs, ys), n: n };
  };

  /* Paired YoY observations: lead at t−L against follow at t, for t in [i0, i1] (indices into the full arrays) */
  PA.pairs = function (leadYoY, followYoY, L, i0, i1) {
    var x = [], y = [], idx = [];
    for (var i = Math.max(i0, 12 + L); i <= i1; i++) {
      var a = leadYoY[i - L], b = followYoY[i];
      if (isNum(a) && isNum(b)) { x.push(a); y.push(b); idx.push(i); }
    }
    return { x: x, y: y, idx: idx };
  };
  /* r for each lag 0..maxLag; entries with fewer than minN pairs are null */
  PA.lagProfile = function (leadYoY, followYoY, i0, i1, maxLag, minN) {
    var out = [];
    for (var L = 0; L <= maxLag; L++) {
      var p = PA.pairs(leadYoY, followYoY, L, i0, i1);
      out.push({ lag: L, n: p.x.length, r: p.x.length >= minN ? PA.pearson(p.x, p.y) : null });
    }
    return out;
  };

  /* Basin base decline, % of prior-month output: −existing_oil_change[k bbl/d] / (crude[t−1][M bbl/d] · 1000) · 100.
     existing_oil_change is EIA's month-to-month change from legacy wells (negative when legacy wells decline). */
  PA.declinePct = function (existingChange, prevCrudeMbd) {
    return isNum(existingChange) && isNum(prevCrudeMbd) && prevCrudeMbd > 0 ? -existingChange / (prevCrudeMbd * 1000) * 100 : null;
  };
  /* Constant-rate annual equivalent of a monthly decline m%: (1 − (1 − m/100)^12) · 100  (illustration, not a forecast) */
  PA.annualize = function (mPct) { return isNum(mPct) ? 100 * (1 - Math.pow(1 - mPct / 100, 12)) : null; };

  /* Volume from a daily rate: rate · days */
  PA.volume = function (rate, days) { return isNum(rate) ? rate * days : null; };
  /* Indicative gross value at WTI, US$ billion per month: crude[M bbl/d] · 1e6 · days · WTI / 1e9 */
  PA.grossValueB = function (crudeMbd, wti, days) { return isNum(crudeMbd) && isNum(wti) ? crudeMbd * days * wti / 1000 : null; };

  if (typeof module !== 'undefined' && module.exports) module.exports = PA; else root.PA = PA;
})(typeof window !== 'undefined' ? window : this);
