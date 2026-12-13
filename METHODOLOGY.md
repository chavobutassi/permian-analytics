# Methodology, sources and limitations

This document describes what Permian Analytics measures, where each number comes
from, how it is processed, and what it cannot tell. The technical data contract
(retries, caches, exit codes, file formats) is in
[DATA_ENGINEERING.md](DATA_ENGINEERING.md). Every published column is defined in
the [data dictionary](https://chavobutassi.github.io/permian-analytics/data/data-dictionary.csv).

## 1. Scope

- **Area:** the Permian Basin as defined by the U.S. Energy Information
  Administration (EIA) for its regional series (West Texas and southeastern New
  Mexico). Some series cover Permian *formations* instead of the region (§2.1).
- **Unit of observation:** one calendar month for the whole basin. There is no
  well-, lease-, county- or operator-level data in the analytics, except the
  separate FracFocus wells map (§2.4).
- **Period:** January 2014 to the last month of the current EIA forecast. EIA
  forecast months are kept apart from actual data and labelled.
- **Comparison:** the Vaca Muerta formation (Neuquén basin, Argentina), monthly,
  from operator-reported well-level production aggregated to the formation.
- **Multi-basin module:** four more EIA STEO regions (Bakken, Eagle Ford,
  Haynesville, Appalachia), monthly, on the same series as the Permian (§6b).

## 2. Sources

### 2.1 U.S. EIA Short-Term Energy Outlook (STEO)

Seventeen monthly series, downloaded from the [EIA API v2](https://www.eia.gov/opendata/)
(`steo` route) on every weekly run. Names and units are the EIA's, as returned by
the API and recorded per run in `data/processed/_metadata.json`.

| EIA series | Column | EIA name | Unit (as reported by the EIA API) |
|---|---|---|---|
| COPRPM | crude_oil_prod | Crude Oil Production: Permian | million barrels per day |
| COPRPUS | us_crude_prod | U.S. Crude Oil Production | million barrels per day |
| TOPRPM | tight_oil_prod | Tight oil production from Permian formations | million barrels per day |
| SNGPRPM | shale_gas_prod | Shale natural gas production from Permian formations | billion cubic feet per day |
| NGMPPM | gas_marketed_prod | Natural Gas Permian Marketed Production | billion cubic feet per day |
| RIGSPM | active_rigs | Permian Active Rigs | none reported (count) |
| NWDPM | new_wells_drilled | Permian New Wells Drilled | none reported (wells per month) |
| NWCPM | new_wells_completed | Permian New Wells Completed | none reported (wells per month) |
| NWRPM | wells_drilled_per_rig | Permian New Wells Drilled Per Rig | none reported (wells per rig) |
| DUCSPM | ducs | Permian Drilled but Uncompleted Wells | none reported (wells) |
| CONWPM | newwell_oil_prod | Permian New-wells Oil Production, One-year Trend | thousand barrels per day |
| CONWRPM | newwell_oil_per_rig | Permian New-wells Oil Production Per Rig, One-year Trend | thousand barrels per day |
| COEOPPM | existing_oil_change | Permian Existing Oil Production Change, One-year Trend | thousand barrels per day |
| NGNWPM | newwell_gas_prod | Permian New-wells Gas Production, One-year Trend | million cubic feet per day |
| NGNWRPM | newwell_gas_per_rig | Permian New-wells Gas Production Per Rig, One-year Trend | million cubic feet per day |
| NGEOPPM | existing_gas_change | Permian Existing Gas Production Change, One-year Trend | million cubic feet per day |
| WTIPUUS | wti | West Texas Intermediate Crude Oil Price | dollars per barrel |

The STEO is a monthly EIA publication of estimates and forecasts. Its values for
recent months are model estimates, and each release can revise past months.
Terms: EIA publications are in the public domain; the EIA asks for an
acknowledgment with the publication date
([Copyrights and reuse](https://www.eia.gov/about/copyrights_reuse.php)).

### 2.1b EIA STEO regional series for other U.S. shale basins

The multi-basin module reads, for Bakken (`BK`), Eagle Ford (`EF`), Haynesville
(`HA`) and Appalachia (`AP`), the same twelve regional series used for the Permian:
the series ID is the prefix followed by the region code.

| Prefix | Indicator (column in `basins_monthly.csv`) | Unit (as reported by the EIA) |
|---|---|---|
| COPR | oil_mbd | million barrels per day |
| NGMP | gas_bcfd | billion cubic feet per day |
| RIGS | rigs | none reported (rigs) |
| NWD | wells_drilled | none reported (wells per month) |
| NWC | wells_completed | none reported (wells per month) |
| DUCS | ducs | none reported (wells) |
| CONW | newwell_oil_kbd | thousand barrels per day |
| CONWR | newwell_oil_per_rig_kbd | thousand barrels per day (per rig) |
| COEOP | existing_oil_change_kbd | thousand barrels per day |
| NGNW | newwell_gas_mmcfd | million cubic feet per day |
| NGNWR | newwell_gas_per_rig_mmcfd | million cubic feet per day (per rig) |
| NGEOP | existing_gas_change_mmcfd | million cubic feet per day |

Formation series exist only for some basins, and are kept apart:

| Basin | Tight oil (formation) | Shale gas (formation, dry) |
|---|---|---|
| Permian | TOPRPM | SNGPRPM |
| Bakken | TOPRBK | SNGPRBK |
| Eagle Ford | TOPREF | SNGPREF |
| Haynesville | not published | SNGPRHA |
| Appalachia | not published | not published for the region; Marcellus (SNGPRMC) and Utica (SNGPRUA) are separate formation series, not summed here |

U.S. totals: COPRPUS (crude, already in `permian.csv`) and NGMPPUS (marketed gas).

Access: the EIA API v2 when an API key is available, with the same code as the
Permian ETL; otherwise the EIA public bulk file `https://api.eia.gov/bulk/STEO.zip`,
which contains the same STEO release. The access path and the release date are
recorded in `data/processed/basins.json`. Availability verified against the
December 2026 STEO release: every regional series above covers January 2014 to
November 2026 (production also has EIA forecast months to December 2027).

The regions are EIA definitions (groups of counties), not geological outlines;
the locations given on the page are descriptive only.

### 2.2 Secretaría de Energía de la Nación (Argentina)

Operator-reported monthly production per well (Capítulo IV), from the open data
portal [datos.energia.gob.ar](http://datos.energia.gob.ar/), as processed by
[Vaca Muerta Analytics](https://github.com/chavobutassi/vaca-muerta-analytics):
filtered to the Vaca Muerta formation (plus unconventional wells without a
formation) and summed by month. This project reads two of its published files
(`01_vm_produccion_mensual.csv`, `06_vm_nuevos_pozos.csv`) and their metadata.

### 2.3 Dallas Fed Energy Survey

The breakeven price used as a reference line in the dashboard (US$ 67 per barrel,
first quarter 2026) is the survey average for a new Permian well, entered by hand
in `intelligence_config.json` and updated once a year. It is a reference, not a
series, and it is not part of the open datasets.

### 2.4 FracFocus

The wells map and the 3D diorama use a one-time snapshot of the public FracFocus
chemical-disclosure registry (26 counties, wells with coordinates). It is not
refreshed automatically, is not used in any indicator, and is not republished as
open data.

## 3. Processing

1. **Extraction.** One API request per series. Only transient errors are retried.
   A successful response is cached for 20 hours.
2. **Response validation.** The schema is checked: monthly periods, numeric
   values and only the requested series. Conflicting duplicates are rejected, and
   so are truncated pages and more than one declared unit per series.
3. **Join and derivation.** The series are joined by month, and two columns are derived:
   - `completion_ratio` = new_wells_completed ÷ new_wells_drilled, rounded to 3 decimals;
   - `net_oil_change` = newwell_oil_prod + existing_oil_change (thousand barrels per day).
4. **Month classification (`data_status`).**
   - `forecast`: months after the last month with active rigs. The EIA publishes no
     rig forecast, so this is where its forecast starts.
   - `estimate`: the 3 most recent non-forecast months. This is a conservative
     convention of this project, not an EIA label: survey-based monthly reports lag
     about two months, and the STEO fills those months with estimates.
   - `actual`: all earlier months.
5. **Quality checks.** Fourteen checks run before anything is published. If one
   fails, nothing new is published and the last good data stay live.
   1. One record per month.
   2. Continuous monthly calendar.
   3. Key series present.
   4. No gaps in the actual series.
   5. Plausible ranges and units.
   6. Plausible Permian share of U.S. crude.
   7. The identity net = new wells + base change.
   8. Freshness.
   9. Forecast separated from actuals.
   10. Schema and types.
   11. Temporal consistency.
   12. No extreme recent monthly jumps (robust z).
   13. Source units unchanged against a recorded reference.
   14. Revisions against the previously published version.
6. **Lineage.** Every run records a data fingerprint and per-series lineage: series,
   name, unit, rows, period, attempts and payload hash. Failed runs are recorded too.

## 4. Indicators

These are the indicators shown in the dashboard, computed from actual and
estimate months.

| Indicator | Definition |
|---|---|
| Month-on-month, year-on-year change | (x_t ÷ x_ref − 1) × 100, against the previous month or the same month a year earlier |
| Permian share of U.S. crude | crude_oil_prod ÷ us_crude_prod × 100 |
| Output per rig | crude_oil_prod × 1,000 ÷ active_rigs (thousand barrels per day per rig): a ratio of totals, not what one extra rig adds |
| New wells vs. base decline | net_oil_change = new-well additions + existing-well change |
| DUC cover | ducs ÷ new_wells_completed (months of completions at the current pace) |
| WTI vs. breakeven | WTI − survey breakeven (US$ per barrel) |

## 5. Energy Intelligence

A rule-based reading of the data (`intelligence.py`, settings in
`intelligence_config.json`). It makes three kinds of statement, each labelled:

- **Arithmetic:** identities between series.
- **Association:** lagged correlations reported with r, n and period, since
  2022, never presented as cause.
- **Data caveats:** for example, an unusual month that is still an EIA estimate.

There are 19 alert rules of four types: threshold, consecutive run, historical
percentile, and z-score of the monthly change against the previous 36 changes.
For each rule the module reports how often it held in history (since 2014). That
figure is a historical frequency, not a probability.

The module uses no EIA forecast months and produces no forecasts. Thresholds are
choices of this project, not EIA values.

## 6. International comparison

`international.py` puts both basins in common units:

- **Oil:** thousand barrels per day. Vaca Muerta m³ × 6.2898 ÷ days in the month.
- **Gas:** billion cubic feet per day. Vaca Muerta thousand m³ × 35.3147 ft³/m³.

On top of those it computes 12-month averages and sums, year-on-year growth, an
index to the 2019 average (= 100), 5-year compound growth, and two ratios:

- 12-month output per well brought online;
- year-on-year change in output per well brought online.

The Vaca Muerta input goes through 12 checks before use. If a check fails or the
source is unavailable, the previous comparison is kept.

The two sources define oil, gas and new wells differently:

| Measure | Permian (EIA) | Vaca Muerta (Secretaría de Energía) |
|---|---|---|
| Oil | Crude including lease condensate | Reported oil |
| Gas | Marketed gas | Reported gas production |
| New wells | Wells completed | Wells by their first month with reported production, used from 2012 only |

These definitions are shown side by side and not reconciled. Rig counts exist
only for the Permian and producing-well counts only for Vaca Muerta, so neither
is compared.

## 6b. Multi-basin analytics (U.S. shale basins)

`basins.py` builds one monthly table for five basins (Permian as reference,
Bakken, Eagle Ford, Haynesville, Appalachia):

- **Same series, units and months.** Twelve regional indicators per basin (§2.1b),
  same names and units, January 2014 onwards. A series the EIA does not publish
  for a basin stays empty, with the reason; it is never set to zero.
- **No second download of the Permian.** Its values come from `permian.csv`. The
  module also reads the Permian crude series from its own source and checks that
  both agree, so all basins come from one STEO release.
- **Status per basin.** `forecast` after the basin's last month with rig data;
  `estimate` for the three latest actual months; `actual` before.
- **Derived indicators** (arithmetic only): oil + gas in barrels of oil equivalent
  (6,000 cubic feet = 1 barrel, an energy convention), gas share, year-on-year
  growth, index to the 2019 average, shares of U.S. output (COPRPUS, NGMPPUS) and
  of the five-basin total, wells drilled per rig, DUC cover (DUCs ÷ the 12-month
  average of completions) and net monthly change (new-well + existing-well trends).
- **Rankings.** One common month for all basins (the latest month that is not a
  forecast for any of them), with the rank twelve months earlier. Oil growth and
  oil per rig need at least 0.1 M b/d of crude; gas growth and gas per rig need at
  least 1 Bcf/d of marketed gas. Excluded basins are listed with the reason.
- **Checks (9).** Blocking: every series present, expected units, no negative
  production or activity, five-basin sum below the U.S. total. Warnings: Permian
  values match between `permian.csv` and the source (same release), no gaps inside
  a series, same last actual month, coverage from 2014, month-on-month changes
  above 30%. On a blocking failure the previous output is kept.

Basins are not equivalent: Haynesville and Appalachia are mostly gas and the
Bakken and Permian mostly oil, so oil-based measures say little about gas basins
and the reverse. The page shows both products and the gas share for each basin.

## 7. Publication and reproducibility

- The website and the open datasets are rebuilt by a weekly GitHub Actions
  workflow. A run with no new data changes no file (outputs are deterministic).
- Each open dataset carries its data fingerprint, last update and SHA-256
  checksum (`catalog.json`).
- Each archived release (see [CITING.md](CITING.md)) contains the code and the
  data exactly as published on the release date, in `docs/data/` and
  `data/processed/`.
- Re-running the pipeline later downloads the **current** STEO release. It
  reproduces the method, not an earlier data vintage. To work with the values
  of a past release, use the archived files.

## 7b. Weekly Energy Report

`weekly_report.py` composes a report from the outputs above; it adds no data and no
model. Rules:

- **Comparisons.** Each figure shows the latest actual month, the month before
  (m/m) and the same month a year earlier (y/y). Percent changes are omitted where
  the base can be near zero (net oil change, WTI margin).
- **Statements.** Only Energy Intelligence statements, which list their evidence, and
  arithmetic on the data. No forecasts and no causes.
- **Missing data.** Gaps are listed and shown as n/a, never filled. The detection
  covers series ending before the latest actual month, missing values, unevaluable
  alert rules, check warnings and failures, unpublished or stale ETL runs, version
  mismatches, and Vaca Muerta outages or warnings.
- **Publication.** A report is published only when the inputs changed. LinkedIn texts
  are drafts for human review and are never posted automatically.

## 8. Limitations

1. **Estimates, not measurements.** STEO regional values are EIA model estimates.
   The EIA revises past months with each monthly release, and recent months are
   the most uncertain.
2. **Different scopes.** Regional series (crude, marketed gas) and formation
   series (tight oil, shale gas) do not measure the same thing.
3. **Trend series.** Series that the EIA labels "One-year Trend" are trend
   estimates, not direct monthly measurements.
4. **No forecasts for activity.** Rigs, wells and DUCs have no forecast months.
   The forecast months for production and price are the EIA's, not this project's.
5. **National price.** WTI is a U.S. benchmark, not a Permian price. The
   breakeven is a survey average, and individual operators differ.
6. **Basin level only.** Without well-level data there are no decline curves,
   water cut or gas-oil ratio. Those need Texas Railroad Commission and New
   Mexico OCD data, and are planned.
7. **Association is not cause.** Correlations and alert frequencies describe the
   past; they do not explain it or predict the future.
8. **Comparison caveats.** Definitions differ between the two sources (§6).
   Recent Vaca Muerta months are provisional (late or amended operator reports).
   Spikes are reported, not adjusted. For example, January 2024 shows 266 wells
   brought online against a median of 35 in the surrounding months.
9. **Multi-basin scope.** The five EIA regions do not add up to the U.S. total
   and are not geological basin outlines. Indicators are not all available for
   every basin (formation series in particular), and growth and per-rig rankings
   exclude basins with a small base. Barrel-of-oil-equivalent totals are an energy
   convention, not a measure of value.
10. **Project conventions.** The `estimate` and `provisional` flags, thresholds
   and rules are choices of this project, documented in the configuration files.
11. **FracFocus coverage.** The wells map covers only wells whose operators
    disclosed the fracturing job, in 26 counties. It is not a census of
    Permian wells.
