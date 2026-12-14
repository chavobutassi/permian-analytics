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
- **Unit of observation:** one calendar month for the whole basin, except the
  separate FracFocus wells map (§2.4) and the well-level module (§2.6, §6d),
  which works with individual New Mexico wells and Texas single-well leases.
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

### 2.5 Environmental sources (Environment page)

Used only by `environment.py` and `environment.html` (§6c). Each source keeps its
own terms; what this project republishes is listed per source.

| Source | What is used | Licence / terms | Republished here |
|---|---|---|---|
| [TexNet Earthquake Catalog](https://catalog.texnet.beg.utexas.edu/), Bureau of Economic Geology, UT Austin | Earthquakes since 2017, ML ≥ 1.5, through the catalog's CSV download (one file per year) | No licence stated. The catalog disclaimer says the Bureau does not warrant the data, reserves the publication rights, and asks that the source be referenced when the data are used in other data sets or maps | Monthly counts (`permian-seismicity-monthly`) and a map of ML ≥ 3.0 events on the page, with the citation. The event list is **not** redistributed |
| [World Bank GFMR (formerly GGFR)](https://www.worldbank.org/en/programs/gasflaringreduction/global-flaring-data), flare volume estimates by flare location, 2012–2025 | Annual flared volume per location (VIIRS, NOAA and the Payne Institute) | CC BY 4.0, the licence of the World Bank Data Catalog entry *Global Gas Flaring Database* (dataset 0037743). The 2012–2025 workbook carries no licence statement of its own; the catalog licence is assumed and should be re-checked when the file changes. Attribution: *Flare gas volumes — NOAA, the Payne Institute at the Colorado School of Mines, World Bank/GFMR* | Annual sums inside the Permian outline (`permian-gas-flaring-annual`) and a 0.1° grid on the page |
| Monthly VIIRS Nightfire (Earth Observation Group, Payne Institute) | **Not used** | Requires a VIIRS Nightfire Data Use License since 10 January 2025 | — |
| [EPA GHGRP, Subpart W](https://www.epa.gov/ghgreporting), through [Envirofacts](https://www.epa.gov/enviro/greenhouse-gas-restful-data-service) | Tables `EF_W_EMISSIONS_SOURCE_GHG` (onshore petroleum and natural gas production) and `EF_W_FACILITY_OVERVIEW` (Permian) | U.S. Government work, public domain | Sums by basin and year (`ghgrp-methane-basins-annual`) and by emission source for the Permian (`permian-methane-sources-annual`) |
| [Railroad Commission of Texas, public GIS](https://gis.rrc.texas.gov/server/rest/services/rrc_public/RRC_Public_Viewer_Srvs/MapServer/4), layer *Injection/Disposal* | Well locations (API number and point) | Public information; no licence statement on the service | Counts per 0.1° cell and per sub-basin on the page only |
| [EIA, Permian Basin boundary, structure and tectonic features](https://www.eia.gov/maps/oil-naturalgas.php) (December 2017) | Basin outline and five sub-basins (Delaware, Midland, Central Basin Platform, Val Verde, Ozona Arch), stored in `data/reference/permian_boundary.json` with the SHA-256 of the EIA zip | U.S. Government work, public domain | The outline is drawn on the maps |

Not integrated yet: monthly injection volumes (RRC UIC database, H-10 reports),
which the RRC distributes as fixed-width files through its file-transfer portal
(the same portal serves the PDQ production dump used in §6d, so it can be
downloaded unattended, but the UIC files are not integrated yet); New Mexico
injection data (OCD).

### 2.6 Well-level sources (Well production page)

Used only by `well_analytics.py` and `well-production.html` (§6d).

| Source | What is used | Licence / terms | Republished here |
|---|---|---|---|
| [New Mexico OCD](https://www.emnrd.nm.gov/ocd/ocd-data/), C-115 operator monthly reports, through [GO-TECH](https://gotech.nmt.edu/gotech/) (Petroleum Recovery Research Center, New Mexico Tech) | `PermianBasin.zip` (every well of Eddy, Lea, Chaves and Roosevelt counties: API, name, operator, OGRID, pool, county, location, status, spud date, last report, annual oil, gas and water of the last three years) and the monthly history of each sampled well (`single_1.aspx`: oil, gas, water, days produced, by pool) | No licence stated. GO-TECH says its data come from the OCD, are updated monthly and are "the best we can produce, but not legally binding"; for complete statewide records it refers users to the OCD FTP server | Monthly series and indicators of the sampled wells, rankings and a 0.1° grid, with the citation |
| OCD FTP server (`OCDWCVolumes`, `OCDCoreData`, XML, refreshed on the first Monday of each month) and the EMNRD Water Data Act API | **Not used.** The FTP server (anonymous, port 21) could not be reached from the environment where the module was built and tested; the API requires a registered account | — | — |
| [Texas RRC, Production Data Query dump](https://www.rrc.texas.gov/resource-center/research/data-sets-available-for-download/) (`PDQ_DSV.zip`, `}`-delimited, [manual](https://www.rrc.texas.gov/media/50ypu2cg/pdq-dump-user-manual.pdf)) | `GP_DISTRICT`, `GP_DATE_RANGE_CYCLE`, `OG_WELL_COMPLETION` and `OG_LEASE_CYCLE` for districts 08, 8A and 7C, 2015 onwards: oil, casinghead gas and condensate by lease and month, operator, field | Offered free of charge; public information, no licence statement. Production is reported by lease; there are no water volumes | Monthly series and indicators of the sampled single-well oil leases, rankings and a 0.1° grid |
| [Texas RRC public GIS](https://gis.rrc.texas.gov/server/rest/services/rrc_public/RRC_Public_Viewer_Srvs/MapServer/1), layer *Well Locations* | NAD83 surface location by API number | Public information; no licence statement | Coordinates of the sampled wells |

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

## 6c. Environmental intelligence (Environment page)

`environment.py` builds three indicators and one context layer for the Permian
Basin, each from its own source (§2.5), each in its own unit.

- **Area.** The EIA Permian Basin outline (165,330 km²) and its five sub-basins.
  Earthquakes, flare locations and injection/disposal wells are assigned by
  point-in-polygon on their published coordinates. This geological outline is not
  the EIA STEO *Permian region* (a list of counties) used for production; ratios
  that combine the two are labelled *indicative*.
- **Seismicity.** Earthquakes per month by local magnitude (ML ≥ 2.0, 3.0, 4.0) and
  sub-basin, largest magnitude, share of events not yet reviewed (`final`), rolling
  12-month totals, the last 12 complete months against the previous 12, and the
  events of ML ≥ 4.0 in the last 90 days. The month in progress is marked `partial`.
  Because TexNet added stations from 2017, counts at ML ≥ 2.0 are not comparable
  across all years; ML ≥ 3.0 is the safer basis for long comparisons.
- **Injection context.** Locations of injection and disposal wells in Texas (RRC),
  counted per 0.1° cell and per sub-basin and shown next to the earthquake counts.
  No ratio, correlation coefficient or model links the two: without volumes,
  depths, pressures or dates, such a number would suggest more than the data
  can support.
- **Flaring.** Annual flared volume (million m³) inside the outline and by sub-basin,
  number of locations with flaring, share of oil fields, share of all U.S. flaring
  in the same file, and two indicative ratios: m³ flared per barrel of oil, and
  flared gas as a percentage of marketed gas (both volumes of gas, converted at
  35.3147 ft³/m³). Production is the EIA STEO Permian annual average, for complete
  years only.
- **Methane.** Reported CH4, CO2 and N2O (metric tons of each gas, **never added
  into CO2 equivalent**) for the onshore production segment, 2015 onwards (earlier
  years carry no basin): Permian totals, facilities, share of and rank among all
  basins, emission sources grouped by 40 CFR 98.236 paragraph, and a coverage
  indicator: oil reported by the facilities ÷ EIA STEO Permian oil.
- **Alerts.** Rule-based, with the threshold, the evidence and a statement of what
  the signal does not mean: earthquake counts up ≥ 25% (watch) or ≥ 50% (alert) in
  the last 12 months (only when either period has ≥ 20 events); any ML ≥ 4.0 in the
  last 90 days; share of unreviewed events; flared volume up ≥ 15% year on year;
  flaring intensity above its five-year median; reported methane up ≥ 15%; age of
  the methane data. Thresholds are in `environment_config.json`.
- **Correlation is not causation.** The page shows earthquakes and wells in the same
  map and table so that readers can see where they coincide. It never attributes an
  earthquake to a well, an operator or an activity. Many factors that matter
  (injection volumes and depth, pressure, faults, geology) are not in these data.
- **Components and checks.** Each source is a separate component with its own checks
  (fields present, events and locations inside the outline, non-negative values,
  latest year, emission sources adding up to the basin total, complete paging of the
  GIS layer). If a source fails, the previous version of that component is kept and
  shown as such; the other components still update.

## 6d. Well-level production analytics (Well production page)

`well_analytics.py` takes the analysis from basin aggregates to individual wells,
using only reported monthly volumes (§2.6). Settings are in
`well_analytics_config.json`; outputs are `data/processed/wells_header.csv`,
`wells_monthly.csv`, `wells_dca.csv` and `well_analytics.json`, and three open
datasets (`permian-well-production-monthly`, `permian-well-performance`,
`permian-well-decline-curves`).

**Unified structure.** One row per well and month with: well identifier
(`NM-<API>` or `TX-<district>-<lease>`), API number, name, operator, formation
(pool or field name mapped by keyword rules, `Other` when no rule matches and
`Not reported` when the source gives none), county, latitude/longitude (NAD27 in
New Mexico as published by GO-TECH, NAD83 from the RRC GIS in Texas), month, oil
(bbl), gas (Mcf), water (bbl, New Mexico only) and days produced where reported.

**Cohorts and samples.** The two states publish different units, so they are kept
apart and never pooled:

- *New Mexico* (record = well): oil wells (type `O`) spudded 2021-01 to 2023-12
  inside the EIA Permian Basin outline — 3,726 wells in the build of 12/12/2026.
- *Texas* (record = single-well lease): RRC reports production by lease, so only
  oil leases with exactly one well completion are used, which makes the lease
  series a well series. Cohort: first oil 2021-01 to 2023-12, inside the outline,
  and no oil before 2015 (the extract starts in 2015; 23 older leases that
  restarted in the window are left out because they are not new wells) — 4,577
  leases. Multi-well leases are not analysed, so the Texas cohort is not a
  census of new wells.
- From each cohort, 400 records are chosen by sorting on SHA-256 of the
  identifier, a deterministic sample that anyone can reproduce and that does not
  depend on production. Monthly histories are downloaded only for the sample.

**Complete months.** Recent months are incomplete because operators report late.
The last complete month is the latest month M in which the number of records
reporting is at least 90% of those reporting in M−3 (New Mexico 2026-09, Texas
2026-08 in this build). Later months are left out of every indicator and fit.
Months before a well's first non-zero oil month are dropped. Missing months are
**not** filled: a month that a well did not report is absent, and a reported zero
is a shut-in.

**Well performance.** Cumulative oil, gas and water; monthly series; initial
production (IP) = highest calendar-day oil rate (bbl/month ÷ days in the month)
in the first 3 months; cumulative oil at 6, 12 and 24 months (blank when the
history is shorter — never extrapolated); GOR (scf/bbl) and water cut
(water ÷ (oil + water), New Mexico only) over the last 12 complete months;
P10/P50/P90 type curves by month on production for each state and formation with
at least 20 wells; ranking by 12-month cumulative oil; a 0.1° grid map. Results of
this build: median IP 1,100 b/d (New Mexico) and 805 b/d (Texas); median 12-month
oil 187,342 bbl and 149,801 bbl; median GOR 4,444 and 3,956 scf/bbl; median water
cut in New Mexico 73.3%.

**Decline curve analysis (Arps).** For each well with at least 12 producing months
in the fit window:

- *Fit window*: from the highest monthly rate within the first 6 months to the
  last complete month; months with zero oil are left out of the fit (a shut-in is
  not a decline).
- *Models*: exponential (b = 0), harmonic (b = 1) and hyperbolic
  (0 < b ≤ 2), q(t) = qi / (1 + b·Di·t)^(1/b), fitted by least squares on the
  logarithm of the rate (exponential by linear regression; harmonic and
  hyperbolic by a grid over b and Di with the optimal qi in closed form, then a
  finer grid around the best point). The fit is deterministic.
- *Validation with real data*: each model is fitted again without the last 6
  months and its predicted oil for those months is compared with the reported
  volume (error = predicted ÷ reported − 1).
- *Selection*: lowest Akaike information criterion on the training months; the
  holdout result is not used to choose, so it remains an honest test.
- *Projection*: 12 months after the last complete month with the selected model.

Validation of this build (median error, median absolute error, share of wells
within ±20%):

| State | Model | Wells | Median error | Median abs. error | Within ±20% | Median b | b at limit 2 |
|---|---|---:|---:|---:|---:|---:|---:|
| New Mexico | exponential | 388 | −29.1% | 30.7% | 28.6% | — | — |
| New Mexico | harmonic | 388 | −2.8% | 16.3% | 59.5% | — | — |
| New Mexico | hyperbolic | 388 | −1.8% | 15.9% | 55.4% | 1.14 | 13.9% |
| Texas | exponential | 389 | −30.3% | 33.0% | 23.7% | — | — |
| Texas | harmonic | 389 | −4.3% | 17.5% | 53.7% | — | — |
| Texas | hyperbolic | 389 | −4.7% | 16.7% | 56.0% | 1.02 | 11.8% |

The table on the page is rebuilt with every run; the figures above are those of
the build of December 2026.

**Limitations of each model.**

- *Exponential*: constant percentage decline. Unconventional wells decline fast at
  first and then slowly, so it under-predicts the next six months by about 30%
  (median) and should not be used for these wells beyond a check.
- *Harmonic*: a fixed b = 1. The least biased over 6 months here, but over long
  horizons it declines too slowly and implies very large late-life volumes.
- *Hyperbolic*: the most flexible. Median b is above 1, which fits the transient
  (linear) flow of fractured horizontal wells but is not physical for
  boundary-dominated flow; 12–14% of wells reach the upper bound b = 2, a sign
  that the decline is not yet resolved. No terminal (minimum) decline is
  applied, so the curve is not used for long-term volumes.
- *All models*: assume unchanged operating conditions — no refracs, workovers,
  artificial-lift changes, new offset wells (parent–child interference),
  curtailments or shut-ins. Months with partial uptime are not normalised,
  because days produced are not available for Texas leases. Errors are measured
  over 6 months only and grow with the horizon.
- *No EUR or reserves* are estimated, and the 12-month projection is shown as a
  dashed line labelled with its assumptions; it is not a forecast of what the
  operator will do.

**Data quality and checks.** Each run records: number of GO-TECH wells
(≥ 50,000) and share of the sample whose monthly page parsed (≥ 90%); monthly
volumes of each New Mexico well summed over 2024–2025 against the annual totals
of the GO-TECH file (389 of 390 wells within 1% in this build); number of Texas
oil leases (≥ 20,000), share of Texas wells with a GIS location (99.9%) and
cohort size (≥ 300). A cross-check against the EIA: in 2025 the GO-TECH Permian
counties of New Mexico (793.2 million bbl) plus the oil and condensate of RRC
districts 08, 8A and 7C (1,600.0 million bbl) add up to 99.6% of the EIA STEO
Permian region (2,402.6 million bbl). The areas are not identical, so this is a
consistency check, not a reconciliation to the barrel.

**Versioning and failures.** A state is rebuilt only when its source version
changes (the GO-TECH "last updated" date, or the RRC file name, date and size)
or the configuration or method changes. If a state fails, its previous rows and
results are kept and marked as such; the other state still updates. Every run is
logged in `data/processed/well_analytics_log.jsonl`.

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
6. **Well level.** Well results (§6d) describe deterministic samples of
   recent oil wells, not every well. Texas reports by lease: only single-well
   oil leases are covered there, without water. A month that was not reported is
   left out, never estimated. Decline curves are validated on 6 held-out months
   only, and projections stop at 12 months; no reserves are estimated.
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
10. **Environmental data.** The basin outline is geological (EIA, 2017) and
    differs from the production region. TexNet covers New Mexico only partly and
    its detection threshold fell over time. Injection data are locations only,
    Texas only, with disposal and enhanced-recovery injection mixed. Flaring is a
    satellite estimate, annual only. GHGRP methane covers facilities above
    25,000 t CO2e per year and only the onshore production segment, is calculated
    rather than measured, and lags by about two years. See §2.5 and §6c.
11. **Project conventions.** The `estimate` and `provisional` flags, thresholds
   and rules are choices of this project, documented in the configuration files.
12. **FracFocus coverage.** The wells map covers only wells whose operators
    disclosed the fracturing job, in 26 counties. It is not a census of
    Permian wells.
