/* Indicator registry — single source of truth for formula, unit, period, source and status of every number on analytics.html.
   status:  observed = EIA actual (historical) series, as published; recent months can be revised
            derived  = computed here from observed series only
            estimate = EIA model estimate, or computed here from one (not directly measured)
            scenario = user-adjustable assumption or proxy, not a measurement
   cover:   'af' actual + EIA forecast months exist · 'a' actual months only · 'w' follows the selected window */
window.INDICATOR_STATUS = {
  observed: { label: 'Observed', hint: 'EIA actual series, as published' },
  derived:  { label: 'Derived',  hint: 'Calculated here from observed series' },
  estimate: { label: 'Estimate', hint: 'EIA model estimate, or calculated from one' },
  scenario: { label: 'Scenario', hint: 'Adjustable assumption or proxy' }
};
(function () {
  var EIA = 'EIA STEO (API v2)';
  var DPR = 'EIA STEO / Drilling Productivity Report method';
  window.INDICATORS = [
    /* ---- source series ---- */
    { id: 'crude_oil_prod', group: 'Source series', name: 'Crude oil production, Permian', formula: 'EIA series COPRPM', unit: 'M bbl/d', cover: 'af', source: EIA, status: 'observed' },
    { id: 'tight_oil_prod', group: 'Source series', name: 'Tight oil production, Permian formations', formula: 'EIA series TOPRPM', unit: 'M bbl/d', cover: 'a', source: EIA, status: 'observed' },
    { id: 'shale_gas_prod', group: 'Source series', name: 'Shale gas production, Permian formations', formula: 'EIA series SNGPRPM', unit: 'Bcf/d', cover: 'a', source: EIA, status: 'observed' },
    { id: 'us_crude_prod', group: 'Source series', name: 'U.S. crude oil production', formula: 'EIA series COPRPUS', unit: 'M bbl/d', cover: 'af', source: EIA, status: 'observed' },
    { id: 'active_rigs', group: 'Source series', name: 'Active rigs, Permian', formula: 'EIA series RIGSPM (monthly average)', unit: 'rigs', cover: 'a', source: EIA, status: 'observed' },
    { id: 'wti', group: 'Source series', name: 'WTI spot price (national)', formula: 'EIA series WTIPUUS', unit: 'US$/bbl', cover: 'af', source: EIA, status: 'observed', note: 'National benchmark, not the Permian realised price.' },
    { id: 'newwell_oil_prod', group: 'Source series', name: 'New-well oil production', formula: 'EIA series CONWPM', unit: 'k bbl/d', cover: 'a', source: DPR, status: 'estimate', note: 'EIA estimate of production from newly drilled wells; not directly measured.' },
    { id: 'existing_oil_change', group: 'Source series', name: 'Legacy (base) oil production change', formula: 'EIA series COEOPPM', unit: 'k bbl/d per month', cover: 'a', source: DPR, status: 'estimate', note: 'EIA estimate: month-to-month change from existing wells, excluding new wells. Negative when legacy wells decline.' },
    { id: 'newwell_oil_per_rig', group: 'Source series', name: 'New-well oil production per rig (EIA)', formula: 'EIA series CONWRPM = estimated new-well production ÷ rig count lagged two months', unit: 'k bbl/d per rig', cover: 'a', source: DPR, status: 'estimate', note: 'A fixed-ratio indicator; EIA states it is not production per completed well.' },
    { id: 'ducs', group: 'Source series', name: 'Drilled but uncompleted wells (DUC)', formula: 'EIA series DUCSPM', unit: 'wells', cover: 'a', source: DPR, status: 'estimate', note: 'EIA estimates DUC inventory; it is not a direct count.' },
    { id: 'new_wells_drilled', group: 'Source series', name: 'New wells drilled', formula: 'EIA series NWDPM', unit: 'wells/month', cover: 'a', source: DPR, status: 'estimate' },
    { id: 'new_wells_completed', group: 'Source series', name: 'New wells completed', formula: 'EIA series NWCPM', unit: 'wells/month', cover: 'a', source: DPR, status: 'estimate' },
    { id: 'net_oil_change', group: 'Source series', name: 'Net oil change (EIA decomposition)', formula: 'newwell_oil_prod + existing_oil_change', unit: 'k bbl/d per month', cover: 'a', source: DPR, status: 'estimate', note: 'Sum of two EIA estimates.' },

    /* ---- historical production ---- */
    { id: 'mom', group: 'Historical production', name: 'Month-on-month change', formula: '(x_t ÷ x_(t−1) − 1) · 100', unit: '%', cover: 'af', source: 'Calculated from the series above', status: 'derived' },
    { id: 'yoy', group: 'Historical production', name: 'Year-on-year change', formula: '(x_t ÷ x_(t−12) − 1) · 100', unit: '%', cover: 'af', source: 'Calculated from the series above', status: 'derived' },
    { id: 'roll12', group: 'Historical production', name: '12-month trailing average', formula: 'mean(x_(t−11) … x_t); blank unless all 12 actual months exist', unit: 'as series', cover: 'a', source: 'Calculated', status: 'derived' },
    { id: 'cagr', group: 'Historical production', name: 'Compound annual growth, selected window', formula: '((x_end ÷ x_start)^(12 ÷ months) − 1) · 100, months = end − start in months', unit: '% per year', cover: 'w', source: 'Calculated', status: 'derived' },
    { id: 'volume', group: 'Historical production', name: 'Cumulative volume per calendar year', formula: 'Σ rate_m · days_m over the actual months of the year', unit: 'M bbl (oil) · Bcf (gas)', cover: 'a', source: 'Calculated', status: 'derived', note: 'Years with fewer than 12 actual months are marked partial.' },

    /* ---- productivity per rig ---- */
    { id: 'perrig', group: 'Productivity per rig', name: 'Basin output per active rig', formula: 'crude_oil_prod · 1000 ÷ active_rigs', unit: 'k bbl/d per rig', cover: 'a', source: 'Calculated', status: 'derived', note: 'Ratio of totals. It is not the output of one extra rig.' },
    { id: 'index100', group: 'Productivity per rig', name: 'Indexed comparison', formula: '(x_t ÷ x_start) · 100, start = first month of the window', unit: 'index', cover: 'w', source: 'Calculated', status: 'derived' },

    /* ---- rigs vs production ---- */
    { id: 'lagcorr', group: 'Rigs and production', name: 'Lagged correlation (Pearson r)', formula: 'r of YoY(lead)_(t−L) against YoY(follow)_t, L = 0…12, months inside the window', unit: 'r (−1 to 1)', cover: 'w', source: 'Calculated', status: 'derived', note: 'Association only. YoY windows overlap, so the effective number of independent observations is roughly n ÷ 12. No significance test is shown.' },
    { id: 'slope', group: 'Rigs and production', name: 'Regression slope', formula: 'Σ(x−x̄)(y−ȳ) ÷ Σ(x−x̄)², on YoY % pairs', unit: 'pp of y per pp of x', cover: 'w', source: 'Calculated', status: 'derived', note: 'Describes the fitted line, not a causal effect.' },

    /* ---- decline and incremental production ---- */
    { id: 'decline', group: 'Decline and incremental production', name: 'Base decline rate', formula: '−existing_oil_change_t ÷ (crude_oil_prod_(t−1) · 1000) · 100', unit: '% of prior-month output', cover: 'a', source: 'Calculated from EIA estimate', status: 'estimate', note: 'Basin-level legacy decline, not a well-level decline curve.' },
    { id: 'decline_ann', group: 'Decline and incremental production', name: 'Annual equivalent of monthly decline', formula: '(1 − (1 − m ÷ 100)^12) · 100', unit: '% per year', cover: 'a', source: 'Calculated from EIA estimate', status: 'estimate', note: 'Assumes the same monthly rate for 12 months. An illustration, not a forecast.' },
    { id: 'replacement', group: 'Decline and incremental production', name: 'Replacement ratio', formula: 'newwell_oil_prod ÷ |existing_oil_change|', unit: 'ratio', cover: 'a', source: 'Calculated from EIA estimates', status: 'estimate', note: 'Above 1: new wells add more than legacy wells lose, in EIA’s decomposition.' },
    { id: 'dcrude', group: 'Decline and incremental production', name: 'Observed monthly change in crude output', formula: '(crude_oil_prod_t − crude_oil_prod_(t−1)) · 1000', unit: 'k bbl/d', cover: 'a', source: 'Calculated', status: 'derived' },
    { id: 'dcrude12', group: 'Decline and incremental production', name: 'Observed 12-month incremental output', formula: '(crude_oil_prod_t − crude_oil_prod_(t−12)) · 1000', unit: 'k bbl/d', cover: 'a', source: 'Calculated', status: 'derived' },
    { id: 'resid', group: 'Decline and incremental production', name: 'Decomposition residual', formula: 'net_oil_change_t − (crude_oil_prod_t − crude_oil_prod_(t−1)) · 1000', unit: 'k bbl/d', cover: 'a', source: 'Calculated from EIA estimate', status: 'estimate', note: 'Shows how far EIA’s decomposition is from the change in the reported series. It does not close exactly.' },

    /* ---- DUC inventory ---- */
    { id: 'cover', group: 'DUC inventory', name: 'DUC cover', formula: 'ducs ÷ new_wells_completed', unit: 'months of completions', cover: 'a', source: 'Calculated from EIA estimates', status: 'estimate' },
    { id: 'dducs', group: 'DUC inventory', name: 'Monthly change in DUC inventory', formula: 'ducs_t − ducs_(t−1)', unit: 'wells', cover: 'a', source: 'Calculated from EIA estimate', status: 'estimate', note: 'Matches drilled − completed within ±1 well (rounding); checked live in the validation panel.' },

    /* ---- petroleum economics ---- */
    { id: 'breakeven', group: 'Petroleum economics', name: 'New-well breakeven (scenario input)', formula: 'Set by the slider. Default $67 = Dallas Fed Energy Survey, Q1 2026 average', unit: 'US$/bbl', cover: 'w', source: 'Dallas Fed Energy Survey (survey average; firms differ)', status: 'scenario', note: 'One current value, not a historical series.' },
    { id: 'margin', group: 'Petroleum economics', name: 'WTI margin over breakeven', formula: 'wti − breakeven', unit: 'US$/bbl', cover: 'af', source: 'Calculated', status: 'scenario' },
    { id: 'above', group: 'Petroleum economics', name: 'Share of months with positive margin', formula: 'months(wti > breakeven) ÷ actual months in window · 100', unit: '%', cover: 'w', source: 'Calculated', status: 'scenario' },
    { id: 'gross', group: 'Petroleum economics', name: 'Indicative gross value of crude output at WTI', formula: 'crude_oil_prod · days · wti ÷ 1000', unit: 'US$ billion per month', cover: 'af', source: 'Calculated', status: 'scenario', note: 'Proxy only: ignores price differentials, hedges, royalties, costs and non-crude revenue.' }
  ];
})();
