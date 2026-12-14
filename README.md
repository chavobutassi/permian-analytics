# Permian Analytics

**Automated, reproducible analytics and open data on Permian Basin oil and gas production, built on official U.S. Energy Information Administration (EIA) data.**

[![Weekly data refresh](https://github.com/chavobutassi/permian-analytics/actions/workflows/refresh.yml/badge.svg)](https://github.com/chavobutassi/permian-analytics/actions/workflows/refresh.yml)

| | |
|---|---|
| **Live dashboard** | https://chavobutassi.github.io/permian-analytics/ |
| **Open data** (CSV, JSON, dictionary) | https://chavobutassi.github.io/permian-analytics/open-data.html |
| **Weekly Energy Report** (+ RSS) | https://chavobutassi.github.io/permian-analytics/report.html · [feed](https://chavobutassi.github.io/permian-analytics/reports/feed.xml) |
| **Permian vs Vaca Muerta** | https://chavobutassi.github.io/permian-analytics/compare.html |
| **U.S. shale basins** (Permian, Bakken, Eagle Ford, Haynesville, Appalachia) | https://chavobutassi.github.io/permian-analytics/basins.html |
| **Methodology, sources, limitations** | [METHODOLOGY.md](METHODOLOGY.md) |
| **How to cite** | [CITING.md](CITING.md) · [CITATION.cff](CITATION.cff) |
| **Version** | `1.0.0-dev`, not released yet ([CHANGELOG.md](CHANGELOG.md), [VERSIONING.md](VERSIONING.md)) |
| **DOI** | Not issued yet. The project will be archived on Zenodo with its first release ([PUBLISHING.md](PUBLISHING.md)) |
| **Author** | Claudio Julián Butassi, Data & Business Intelligence Analyst |

---

## Overview

Permian Analytics turns 17 monthly series of the EIA *Short-Term Energy Outlook* (STEO) into a checked, documented and citable view of the largest U.S. oil-producing basin. Every week a GitHub Actions workflow:

1. downloads the data from the EIA API;
2. validates it and runs 14 quality checks;
3. separates actual, estimated and forecast months;
4. publishes a dashboard, a rule-based *Energy Intelligence* reading, a comparison with Argentina's Vaca Muerta formation, and open datasets with a data dictionary.

Apart from a yearly breakeven reference and the one-time FracFocus map snapshot, nothing is entered by hand, and every number can be traced back to its EIA series.

It is meant for analysts, researchers, students and energy professionals who need Permian figures with a clear source, a stated method and a version they can cite.

## Why this matters for the United States

Energy is one of the **16 critical-infrastructure sectors** identified by the U.S. Cybersecurity and Infrastructure Security Agency (CISA) — a sector whose reliability underpins nearly every other. The Permian Basin, spanning West Texas and New Mexico, is its single largest contributor: its shale and tight formations produce roughly **<!--CRUDE-->6.9<!--/CRUDE--> million barrels of crude oil per day — about <!--SHARE_PCT-->49<!--/SHARE_PCT-->% of total U.S. crude output** (EIA Short-Term Energy Outlook). This figure is **recomputed from EIA data on every weekly refresh** (Permian crude ÷ total U.S. crude), so it tracks the basin's real share over time rather than a fixed number.

Keeping critical-infrastructure data **ingested, checked, and visualized reproducibly** — with no manual steps and a clear trail back to the source — is what lets operators, regulators, and analysts make faster, better-informed decisions on resource allocation, transport capacity, and supply continuity. This project demonstrates that capability end to end on a critical-infrastructure dataset: it pulls official data straight from the EIA API, models basin dynamics, runs basic quality checks (coverage, missing values, ranges), and publishes an automatically refreshed dashboard.

### Relevance to my proposed endeavor

This project is a public demonstration of the data methods behind my proposed U.S. endeavor: **organizing large external datasets, checking their consistency, and presenting the results through accessible, decision-ready interfaces**, refreshed automatically and traceable to the source. The subject here is energy production, but the pipeline itself — ingest → check → visualize, on a schedule — is the same one I apply to operational-readiness and asset/resource data for the infrastructure operators, security providers, and field-service organizations my endeavor serves. Its companion project, [Vaca Muerta Analytics](https://github.com/chavobutassi/vaca-muerta-analytics), carries the same approach further into explicit asset-register and model (IFC) data validation.

## What it does

- **Production:** crude oil, tight oil, marketed and shale gas, with the EIA forecast horizon clearly marked.
- **Drilling activity and efficiency:** active rigs, wells drilled and completed, wells per rig, and output per rig.
- **New wells vs. base decline:** the central shale dynamic, where new-well additions offset the natural decline of existing wells, giving a net change.
- **Drilled-but-uncompleted (DUC) inventory**, alongside drilling and completion pace.
- **Price:** WTI against a survey breakeven.
- **Energy Intelligence:** an automated reading in three blocks (*What the data shows*, *What it could mean*, *What to watch*) plus 19 configurable alert rules.
- **Permian vs Vaca Muerta:** production, growth, wells brought online and productivity ratios of both basins in common units, linked to [Vaca Muerta Analytics](https://github.com/chavobutassi/vaca-muerta-analytics).
- **U.S. shale basins (multi-basin analytics):** the Permian next to the Bakken, Eagle Ford, Haynesville and Appalachia, on the same EIA series, units and months: production and its history, drilling activity, new-well productivity, shares of U.S. output, rankings and a data-availability matrix. See below.
- **Environmental intelligence:** earthquakes (TexNet) with Texas injection/disposal well locations as context, satellite-estimated gas flaring (World Bank GFMR) and reported methane (EPA GHGRP), with maps, comparisons and documented alerts. Correlation is not presented as cause. See below.
- **Open data:** eleven datasets in CSV and JSON with stable URLs, a data dictionary, version fingerprints, checksums and Schema.org metadata.
- **Weekly Energy Report:** an automated report of production, activity, month-on-month changes, alerts, data gaps and methodology notes. It comes with a summary image, an RSS feed and LinkedIn drafts in Spanish and English, prepared for review and never posted automatically. See below.
- **Wells map and 3D diorama:** a FracFocus snapshot of disclosed fractured wells, shown for context.

## Data sources

| Source | Used for | Access |
|---|---|---|
| U.S. EIA, *Short-Term Energy Outlook* (17 monthly series) | All Permian indicators, open datasets | [EIA API v2](https://www.eia.gov/opendata/), weekly |
| U.S. EIA, *Short-Term Energy Outlook*, regional series (55 more series: 4 basins + U.S. gas total) | Multi-basin module | EIA API v2, or the public EIA bulk file `STEO.zip` (same release) when no key is available, weekly |
| Secretaría de Energía de la Nación (Argentina), well-level production (Capítulo IV) | Vaca Muerta side of the comparison | Via [Vaca Muerta Analytics](https://github.com/chavobutassi/vaca-muerta-analytics), weekly |
| Federal Reserve Bank of Dallas, *Dallas Fed Energy Survey* | Breakeven reference line | Entered by hand, yearly |
| FracFocus chemical-disclosure registry | Wells map and diorama only | One-time snapshot |
| TexNet Earthquake Catalog (BEG, UT Austin) | Environment page: earthquake counts and map | Catalog CSV download, weekly; derived counts only, cited |
| World Bank GFMR flare volume estimates (NOAA, Payne Institute; VIIRS) | Environment page: gas flaring | Annual workbook, CC BY 4.0 |
| U.S. EPA GHGRP Subpart W (Envirofacts) | Environment page: methane, CO2 and N2O | Envirofacts REST service, weekly (EPA updates yearly) |
| Railroad Commission of Texas, public GIS | Environment page: injection/disposal well locations | ArcGIS REST layer, weekly |
| U.S. EIA Permian Basin boundary (2017) | Environment page: basin and sub-basin outlines | Reference file in `data/reference/` |

Series identifiers, units and terms of use are listed in [METHODOLOGY.md](METHODOLOGY.md#2-sources).

## Methodology in brief

- **Granularity:** monthly, at basin level. The 17 series are joined by month. Two columns are derived: completion ratio, and net oil change = new-well additions + existing-well change.
- **Actual, estimate, forecast:** months after the last month with rig data are EIA forecasts. The three most recent actual months are flagged as estimates, a conservative convention of this project. EIA forecast months never enter an indicator or an alert.
- **Quality:** responses are schema-validated, and 14 checks run before publication. If a check fails, the last good data stay live. Every run, successful or not, is logged with a data fingerprint and per-series lineage.
- **Comparison:** Vaca Muerta volumes are converted to barrels per day (6.2898 bbl/m³) and billion cubic feet per day (35.3147 ft³/m³). Definitions that differ between sources are listed, not reconciled.

Full description: [METHODOLOGY.md](METHODOLOGY.md). Data contract and engineering: [DATA_ENGINEERING.md](DATA_ENGINEERING.md).

## Limitations

- STEO values are **EIA model estimates at regional level**, revised with every monthly release. Recent months are the most uncertain.
- Regional series (crude, marketed gas) and formation series (tight oil, shale gas) have **different scopes**.
- Well-level analysis covers deterministic samples of recent oil wells. Texas reports by lease, so only single-well oil leases are covered there, without water volumes. Decline projections are limited to 12 months and assume unchanged operating conditions.
- WTI is a national benchmark, and the breakeven is a survey average.
- Correlations and alert frequencies describe the past. They are **not causes or forecasts**.
- The two sources in the Vaca Muerta comparison define oil, gas and new wells differently.
- Environmental indicators show where earthquakes, wells, flares and reported emissions coincide; they **do not attribute** any earthquake to an operation. Injection data are locations only (no volumes), and methane data lag by about two years.

The complete list is in [METHODOLOGY.md](METHODOLOGY.md#8-limitations).

## Citation

> **No DOI has been issued yet.** The project is prepared for archiving on Zenodo (metadata in [`.zenodo.json`](.zenodo.json) and [`CITATION.cff`](CITATION.cff)), but it has not been published there. Until then, cite the repository with the commit or the access date.

- GitHub offers APA and BibTeX through **Cite this repository**, read from [`CITATION.cff`](CITATION.cff).
- After archiving there will be a **concept DOI**, which refers to the project and always resolves to its latest version, and one **version DOI** per release, which points to code and data exactly as released. Cite a version DOI when you rely on specific values: the EIA revises past data.
- Reference formats (APA, Chicago, IEEE, BibTeX, RIS), dataset citation and how to credit the original sources: [CITING.md](CITING.md).

Current citation (pre-release):

> Butassi, C. J. (2026). *Permian Analytics: Automated analytics and open data on Permian Basin oil and gas production* [Computer software and data]. GitHub. https://github.com/chavobutassi/permian-analytics

## Versioning and releases

The project follows [Semantic Versioning](https://semver.org/). Releases version the software and the published data contract (files, columns, units, URLs). Weekly data refreshes are not versions; each data vintage is identified by its fingerprint. Policy: [VERSIONING.md](VERSIONING.md). Changes: [CHANGELOG.md](CHANGELOG.md).

A tag `vX.Y.Z` on `main` triggers the release workflow: it runs the tests, checks the citation metadata and publishes a GitHub Release, which Zenodo archives once the integration is enabled. Maintainer steps: [PUBLISHING.md](PUBLISHING.md).

## How it works

```
etl.py           →  extracts the 17 EIA series, validates, runs 14 checks → data/processed/permian.csv
export_web.py    →  dashboard data → docs/data.js
intelligence.py  →  Energy Intelligence (run by export_web.py) → docs/intelligence.js
international.py →  Permian vs Vaca Muerta comparison → docs/international.js (docs/compare.html)
basins.py        →  five U.S. shale basins on one basis → docs/basins.js (docs/basins.html)
weekly_report.py →  Weekly Energy Report, summary image, RSS, og.png, LinkedIn drafts (report_images.py draws the images)
open_data.py     →  open data: docs/data/*.csv|json, docs/open-data.html, sitemap.xml, robots.txt
release.py       →  versions and citation metadata (VERSION, CITATION.cff, CHANGELOG.md)
analysis.py      →  KPIs + charts (PNG) for quick inspection
explore_eia.py   →  discovers the Permian series available in the EIA API
```

## Energy Intelligence

`intelligence.py` reads the processed board and writes `docs/intelligence.js` (rendered by `docs/intel.js`) and `data/processed/intelligence.json`. It runs inside `export_web.py`, so it is rebuilt on every weekly refresh; each output carries a fingerprint of the data it was built from, and the dashboard flags a mismatch with the charts.

- **What the data shows** — per topic (production, drilling activity, productivity, base decline, DUC inventory, WTI): latest level, m/m, y/y and 3-month changes, runs of rises/falls, historical extremes ("highest since 2023-04"), and moves that are unusual against the previous 36 monthly changes (|z| ≥ 2).
- **What it could mean** — limited to three kinds of statement, each labelled: *arithmetic* (identities between series, e.g. net = new-well additions + base change; decline = rate × output split into size and rate effects), *association* (lagged correlations with r, n and period, never presented as cause), and *data caveats* (an unusual month in a recent EIA estimate may be revised; no cause assigned).
- **What to watch** — alert rules that are triggered or near their threshold, each with how often the same rule held historically and when it last did; EIA revisions since the previous data version; and the next release.
- **Alerts** — 19 rules of four types (threshold, run, historical percentile, z-score) defined in `intelligence_config.json`, where the breakeven price and every relevance threshold also live. Edit the file and re-run `python intelligence.py`.
- **Guardrails** — only actual months are used (EIA forecast months never enter a calculation); the module produces no forecasts; every statement lists its evidence (series, period, value, reference period, result).

## International comparison: Permian vs Vaca Muerta

`international.py` connects the two portfolio projects. At every weekly refresh it reads the Permian board produced here and the monthly CSVs that [vaca-muerta-analytics](https://github.com/chavobutassi/vaca-muerta-analytics) publishes from Argentina's Secretaría de Energía (well-level production, Capítulo IV). It writes `docs/international.js` for [`compare.html`](https://chavobutassi.github.io/permian-analytics/compare.html), plus `data/processed/international.json` and a normalized monthly table (`international_monthly.csv`) for lineage.

- **Common units:** oil in kb/d (Vaca Muerta m³ × 6.2898 ÷ days in month) and gas in Bcf/d (thousand m³ × 35.3147 ft³/m³). Factors and thresholds are in `international_config.json`.
- **Compared:** production levels and the Vaca Muerta/Permian ratio, growth indexed to 2019, year on year and as 5-year compound growth, wells brought online over 12 months, and two productivity ratios (12-month output per well brought online; net growth per well brought online).
- **Not compared, and said so:** rig counts (no Vaca Muerta series), producing wells (no Permian series), EIA forecast months, and the causes of any difference. Every finding lists its indicators and periods.
- **Quality:** the Vaca Muerta input goes through 12 checks (schema, nulls, duplicates, negatives, dates, continuity, freshness, unit plausibility, monthly jumps, spikes in wells brought online, revisions, history length). A failed check, or the source being down, keeps the last good comparison and never blocks the Permian refresh. Spikes are reported and not adjusted: January 2024 shows 266 Vaca Muerta wells with a first production month, against a median of 35, and the producing-well count rises by 259 the same month.

## Multi-basin analytics: U.S. shale basins

`basins.py` puts the Permian next to four other U.S. shale regions of the EIA Short-Term Energy Outlook: **Bakken**, **Eagle Ford**, **Haynesville** and **Appalachia**. It writes `docs/basins.js` for [`basins.html`](https://chavobutassi.github.io/permian-analytics/basins.html), `data/processed/basins.json` (snapshot, rankings, availability, checks, lineage) and a common monthly table, `data/processed/basins_monthly.csv` (one row per basin and month).

- **One source, one release:** the Permian values are read from `permian.csv` (the ETL above; nothing is downloaded twice). The other basins come from the same STEO release, through the EIA API with the ETL's own retry, validation and cache code, or, without an API key or if the API fails, from the public EIA bulk file. A check confirms that the Permian series in both match.
- **Common structure:** the same 12 regional indicators for every basin (crude oil, marketed gas, rigs, wells drilled and completed, DUCs, new-well and existing-well oil and gas trends, per rig), with the same names, units and months. Formation series (tight oil, shale gas) are kept separate and are empty where the EIA does not publish them (Haynesville tight oil; Appalachia, published only as Marcellus and Utica).
- **Comparative indicators:** oil + gas in barrels of oil equivalent (6,000 ft³ per barrel), gas share, year-on-year growth, index to 2019, shares of U.S. oil and gas and of the five-basin total, wells per rig, DUC cover and net monthly change. Definitions in `basins_config.json` and on the page.
- **Rankings:** 13 measures for one common month, with the rank a year earlier. Growth and per-rig rankings exclude basins below a minimum production base (0.1 M b/d of oil, 1 Bcf/d of gas) and say so.
- **Checks:** 9 per run (series present, units, same STEO release, non-negative, continuity, basins below the U.S. total, same last month, window coverage, plausible monthly changes). A blocking failure keeps the last good version.
- **Page:** a basin selector (kept in the URL), line charts for production, history, activity and productivity, bar charts and a table for rankings, the availability matrix and methodology and EIA series IDs by basin. No pie charts. EIA forecast months are not charted or ranked.

## Environmental intelligence: seismicity, flaring, methane

`environment.py` builds the [Environment](https://chavobutassi.github.io/permian-analytics/environment.html) page from four public sources, inside the EIA outline of the Permian Basin and its five sub-basins (`data/reference/permian_boundary.json`):

- **Induced seismicity context:** TexNet earthquakes per month by magnitude (ML ≥ 2, 3, 4) and sub-basin since 2017, a map of ML ≥ 3 events, and Texas injection/disposal well locations (RRC) shown alongside, never linked by a computed ratio.
- **Gas flaring:** annual satellite-estimated flared volumes (World Bank GFMR, VIIRS) by sub-basin, share of U.S. flaring, and indicative ratios to EIA oil and gas production, with a map by year.
- **Methane:** CH4, CO2 and N2O reported to the EPA GHGRP (Subpart W) by onshore production facilities, kept in separate units: Permian totals, emission sources, comparison with other basins and reporting coverage.
- **Documented alerts:** each with its rule, threshold, evidence and what it does not mean.
- **Per-source components:** if one source fails, its previous version stays and the others update. Sources, licences and limits are on the page and in [METHODOLOGY.md](METHODOLOGY.md#25-environmental-sources-environment-page).

## Well-level production analytics

`well_analytics.py` builds the [Well production](https://chavobutassi.github.io/permian-analytics/well-production.html) page from the state regulators' records:

- **Sources:** New Mexico OCD C-115 monthly reports (by well completion, with oil, gas, water and days produced) through GO-TECH (Petroleum Recovery Research Center, NM Tech); Texas RRC Production Data Query dump (by lease, monthly since 1993, ~3.7 GB) and RRC GIS well locations. Texas reports **by lease**, so only oil leases with exactly one well are treated as wells, and Texas has no water volumes.
- **Normalised structure:** one header row per well (identifier, API, operator, formation group, pool or field, county, location) and one row per well and month (oil, gas, water, days), in `data/processed/wells_header.csv` and `wells_monthly.csv`.
- **Well performance:** cumulative oil, gas and water, initial production (highest calendar-day rate of the first 3 months), 6/12/24-month cumulative oil, gas-oil ratio, water cut, type curves (P10/P50/P90 by month on production) and formation medians.
- **Decline curves:** Arps exponential, hyperbolic and harmonic models fitted on the log of the rate from the peak month, **validated by holding out the last 6 reported months**, and projected 12 months only, with stated assumptions. No EUR or reserves.
- **Samples, not cherry-picking:** a cohort of recent oil wells per state, ordered by a SHA-256 hash of the identifier. Rankings and the map use every record of the last complete year.
- **No repeated downloads:** the module compares each source's version (GO-TECH database date, RRC file date and size) with the last build and does nothing when neither changed; a failing state keeps its previous version.

## Open data

`open_data.py` publishes the data the site already uses as open, documented files. It only reads the outputs of the steps above (no extraction, no indicator recalculated), and it writes everything or nothing.

| Dataset | CSV | JSON | Content |
|---|---|---|---|
| `permian-monthly` | [csv](https://chavobutassi.github.io/permian-analytics/data/permian-monthly.csv) | [json](https://chavobutassi.github.io/permian-analytics/data/permian-monthly.json) | The 17 EIA STEO series, 2 derived columns and `data_status` (actual / estimate / forecast), one row per month since 2014 |
| `permian-alerts` | [csv](https://chavobutassi.github.io/permian-analytics/data/permian-alerts.csv) | [json](https://chavobutassi.github.io/permian-analytics/data/permian-alerts.json) | Current status, value, threshold and historical frequency of each Energy Intelligence rule |
| `permian-vs-vaca-muerta-monthly` | [csv](https://chavobutassi.github.io/permian-analytics/data/permian-vs-vaca-muerta-monthly.csv) | [json](https://chavobutassi.github.io/permian-analytics/data/permian-vs-vaca-muerta-monthly.json) | Both basins in common units, with rolling, growth and ratio metrics (no EIA forecast months) |
| `us-shale-basins-monthly` | [csv](https://chavobutassi.github.io/permian-analytics/data/us-shale-basins-monthly.csv) | [json](https://chavobutassi.github.io/permian-analytics/data/us-shale-basins-monthly.json) | Five U.S. shale regions (EIA STEO) on one structure: 14 EIA indicators and 16 derived ones, `status` per basin, one row per basin and month since 2014 (EIA forecast rows flagged) |
| `permian-seismicity-monthly` | [csv](https://chavobutassi.github.io/permian-analytics/data/permian-seismicity-monthly.csv) | [json](https://chavobutassi.github.io/permian-analytics/data/permian-seismicity-monthly.json) | Earthquake counts per month by magnitude class and sub-basin inside the EIA Permian outline (TexNet, counts only) |
| `permian-gas-flaring-annual` | [csv](https://chavobutassi.github.io/permian-analytics/data/permian-gas-flaring-annual.csv) | [json](https://chavobutassi.github.io/permian-analytics/data/permian-gas-flaring-annual.json) | Satellite-estimated flared gas per year, by sub-basin, share of U.S. flaring, indicative intensity (World Bank GFMR, CC BY 4.0) |
| `ghgrp-methane-basins-annual` | [csv](https://chavobutassi.github.io/permian-analytics/data/ghgrp-methane-basins-annual.csv) | [json](https://chavobutassi.github.io/permian-analytics/data/ghgrp-methane-basins-annual.json) | CH4, CO2 and N2O reported by onshore production facilities, by basin and year (EPA GHGRP Subpart W) |
| `permian-methane-sources-annual` | [csv](https://chavobutassi.github.io/permian-analytics/data/permian-methane-sources-annual.csv) | [json](https://chavobutassi.github.io/permian-analytics/data/permian-methane-sources-annual.json) | Permian reported emissions by emission source and year (EPA GHGRP Subpart W) |

- **Data dictionary:** [CSV](https://chavobutassi.github.io/permian-analytics/data/data-dictionary.csv) · [JSON](https://chavobutassi.github.io/permian-analytics/data/data-dictionary.json). Every column has a description, unit, source (with the EIA series id), type, update frequency, last update and limitations. A test fails if a published column is not documented.
- **Catalog:** [catalog.json](https://chavobutassi.github.io/permian-analytics/data/catalog.json) lists version (data fingerprint), last update, coverage, sources, methodology, limitations, row count and SHA-256 of every file.
- **Search engines:** `open-data.html` is static HTML (readable without JavaScript) with Schema.org `DataCatalog` / `Dataset` JSON-LD for Google Dataset Search. `sitemap.xml` lists the pages with dates taken from the data, so it does not change between runs without new data. `index.html`, `briefing.html` and `compare.html` carry a `<noscript>` summary of the latest figures, written between `<!--OPEN_DATA_SUMMARY-->` markers.
- **robots.txt:** crawlers only read it at the root of a host. On GitHub Pages this site lives under `/permian-analytics/`, so `docs/robots.txt` takes effect only with a custom domain; until then the sitemap is submitted in Google Search Console.
- **License:** none declared yet for the derived files. The EIA, the Secretaría de Energía, TexNet, the World Bank (CC BY 4.0, with attribution to NOAA, the Payne Institute and the World Bank/GFMR), the EPA and the Texas RRC keep their own terms, listed per dataset. The FracFocus wells snapshot is not republished as open data.

## Weekly Energy Report

`weekly_report.py` runs in the weekly workflow after the Energy Intelligence and comparison steps and before `open_data.py`. It reads their outputs and never re-runs the ETL. Each report contains:

- the latest actual month against the previous month and a year earlier, for production, drilling activity and key indicators;
- the largest month-on-month changes;
- the Energy Intelligence highlights and the alerts that are triggered or near their threshold;
- what changed since the previous report: new months, EIA revisions and alert status changes;
- the Vaca Muerta comparison;
- the data gaps;
- methodological notes;
- the sources, versions and update dates.

| Output | Where |
|---|---|
| Report (HTML, JSON) | `docs/reports/YYYY-Www.html`, `.json`; latest at [report.html](https://chavobutassi.github.io/permian-analytics/report.html); [archive](https://chavobutassi.github.io/permian-analytics/reports/index.html) |
| Summary image (1200×1200) | `docs/reports/YYYY-Www.png` |
| RSS feed | [reports/feed.xml](https://chavobutassi.github.io/permian-analytics/reports/feed.xml) |
| Open Graph preview | `docs/og.png`, redrawn from the latest data; pages reference it with `?v=<data version>` so link previews refresh |
| LinkedIn drafts (ES, EN) + review checklist | `reports/YYYY-Www/` in the repository, not on the website |
| Run log | `data/processed/report_log.jsonl`: outcome, reason, inputs, gaps and errors of every run |

- **Evidence only.** Every figure comes from a pipeline output and carries its period and source. Statements are those of the Energy Intelligence module, which lists its evidence, or plain arithmetic. Nothing is forecast or explained causally, and a test rejects causal wording in the drafts.
- **Missing data** are listed and shown as n/a, never filled. The list covers series ending early, values missing in the latest month, failed or warning checks, stale or unpublished ETL runs, version mismatches, and Vaca Muerta outages or warnings.
- **When a report is published.** Only when the inputs changed: a new EIA release, new Vaca Muerta data, or a different alert status. Weeks without new data are logged as `no_new_data` and add nothing to the feed. `python weekly_report.py --force` rebuilds the current week.
- **Nothing is posted to social networks.** The pipeline has no HTTP client or network API, and a test checks that.

## Automation

A GitHub Actions workflow (`.github/workflows/refresh.yml`) runs every Monday and on demand:

1. installs pinned dependency ranges (`requirements-dev.txt`) and runs the test suite: if the pipeline code is broken, nothing is touched;
2. runs `etl.py` (EIA API, retries only on transient errors), `export_web.py` (dashboard data + Energy Intelligence) and `international.py` (Permian vs Vaca Muerta; keeps the last good comparison if the Vaca Muerta source fails), `basins.py` (U.S. shale basins; keeps the last good version if the EIA source or a check fails) and `weekly_report.py` (weekly report, images, RSS, drafts; warns and keeps the previous reports if it fails) and `open_data.py` (downloadable datasets, dictionary, sitemap; warns and keeps the last files if it fails);
3. writes a job summary (`pipeline_report.py`), commits the data with push retries, and uploads the run log as an artifact;
4. **verifies the GitHub Pages deployment**: it polls the live site until it serves exactly the `data.js` just committed (up to 10 minutes) and fails otherwise;
5. fails the run when the ETL could not publish for a reason that needs attention (stale data, bad key, schema change, failed checks), after recording the attempt.

The EIA key lives only in the `EIA_API_KEY` repository secret (or a local `.env`, which is git-ignored); the pipeline strips it from logs, error messages and cached responses. The Dallas Fed breakeven price is a survey figure updated by hand once a year. The wells map (FracFocus) is a manual snapshot. See [DATA_ENGINEERING.md](DATA_ENGINEERING.md) for the full data contract and audit.

## Data quality and indicators

Every API response is schema-validated (monthly periods, numeric values, the requested series only, no conflicting duplicates, no truncated pages, a single declared unit). Then every refresh runs 14 checks in `quality.py` before anything is published: one record per month, continuous calendar, key series present, no gaps in the actual series, plausible ranges, Permian share of U.S. crude in a sane band, the net-change identity, data freshness, a clean actual/forecast boundary, board schema and types, temporal consistency, extreme monthly jumps, EIA units against the recorded reference (`data/reference/eia_units.json`), and revisions against the previously published version. If a check fails, `etl.py` writes nothing new and the last good data stay live.

Each month is labelled `actual`, `estimate` (the 3 most recent actual months, a conservative convention because the EIA does not flag estimates in the API) or `forecast` (EIA STEO, after the last month with rig data), in the `data_status` column and in the charts. Every run, including failed ones, is recorded in `data/processed/run_log.jsonl` and `last_update.json`; `_metadata.json` holds the per-series lineage (EIA series, reported unit, rows, attempts, payload hash) and each transformation step. The result of each check is published in `docs/data.js` (`meta.checks`) and shown in the dashboard's *Data sources & methodology* section, which also defines every indicator and formula (MoM/YoY, share, output per rig, net oil change, DUC cover, WTI margin, lag correlation).

## Run it yourself

```bash
# 1. Get a free EIA API key at https://www.eia.gov/opendata/
# 2. Create a .env file with:  EIA_API_KEY=your_key
# 3. Install dependencies (add matplotlib for analysis.py)
pip install -r requirements-dev.txt

# 4. Run the pipeline
python etl.py            # download data (ETL_FORCE_REFRESH=1 ignores the 20-hour cache)
python export_web.py     # dashboard data + Energy Intelligence
python international.py  # Permian vs Vaca Muerta (reads the vaca-muerta-analytics files)
python basins.py         # five U.S. shale basins (EIA API with a key; else the EIA bulk file)
python weekly_report.py  # weekly report, image, RSS, og.png, LinkedIn drafts (only if the data changed)
python open_data.py      # open data files, dictionary, sitemap
python -m pytest         # tests, including the citation metadata
# open docs/index.html (or serve docs/ with: python -m http.server)
```

The `.env` file holds the API key and is excluded from version control via `.gitignore`. Running the pipeline downloads the **current** STEO release; to work with the values of a past release, use the files archived with that release.

## Repository structure

| Path | Content |
|---|---|
| `etl.py`, `quality.py` | Extraction, validation, quality checks |
| `export_web.py`, `intelligence.py`, `intelligence_config.json` | Dashboard data and Energy Intelligence |
| `international.py`, `international_config.json` | Permian vs Vaca Muerta |
| `basins.py`, `basins_config.json` | Multi-basin analytics (U.S. shale basins) |
| `environment.py`, `environment_config.json`, `data/reference/permian_boundary.json` | Environmental intelligence (seismicity, flaring, methane) |
| `well_analytics.py`, `well_analytics_config.json` | Well-level production analytics (New Mexico OCD, Texas RRC) |
| `weekly_report.py`, `report_images.py`, `assets/fonts/` | Weekly report, images, RSS |
| `reports/` | LinkedIn drafts and review checklists (not published) |
| `open_data.py` | Open datasets, dictionary, catalog, sitemap |
| `health.py` | Data health: which sources really refreshed (`data/processed/health.json`) |
| `release.py`, `VERSION`, `CHANGELOG.md`, `CITATION.cff`, `.zenodo.json` | Versions and citation |
| `data/processed/` | Pipeline outputs and lineage (`_metadata.json`, `run_log.jsonl`) |
| `docs/` | The website (GitHub Pages) and `docs/data/`, the open datasets |
| `tests/` | Test suite |
| `.github/workflows/` | Weekly refresh and release workflows |

## Roadmap

- **Well-level analytics, next steps:** the OCD's own bulk files (FTP) for every New Mexico well instead of a sample; Texas well-level allocation for multi-well leases.
- **Archiving:** first release (1.0.0) on Zenodo once a license is chosen; see [PUBLISHING.md](PUBLISHING.md).

## License

**Not declared yet.** Until a license is added, the code and the derived data are published for consultation, and reuse rights are not formally granted. Choosing one is the first step of [PUBLISHING.md](PUBLISHING.md). The original data keep their own terms: EIA publications are in the public domain, and the EIA asks to be acknowledged. Argentine data follow the terms of datos.energia.gob.ar.

## Tech stack

Python (pandas, requests) · EIA API v2 · Secretaría de Energía open data (via vaca-muerta-analytics) · Plotly · Three.js · GitHub Actions · GitHub Pages

---

## Resumen (Español)

**Permian Analytics** es un proyecto de analítica automatizada y reproducible sobre la producción de petróleo y gas de la cuenca **Permian** (EE.UU.), construido sobre datos oficiales de la **U.S. Energy Information Administration (EIA)**. Cada semana descarga 17 series mensuales del *Short-Term Energy Outlook* desde la API, las valida con 14 controles, separa meses reales, estimados y pronosticados, y publica:

- un dashboard;
- una lectura automática con alertas;
- un comparativo con Vaca Muerta en unidades comunes;
- un módulo multicuenca (Permian, Bakken, Eagle Ford, Haynesville y Appalachia) con las mismas series de la EIA, rankings y matriz de disponibilidad;
- un módulo ambiental (sismicidad de TexNet, quema de gas estimada por satélite del Banco Mundial y metano reportado a la EPA) con alertas documentadas, sin atribuir sismos a operaciones;
- un módulo de producción por pozo (New Mexico OCD y Texas RRC): producción acumulada e inicial, GOR, water cut, curvas de declinación de Arps validadas con meses reales reservados, comparación entre pozos, mapa y ranking;
- datasets abiertos en CSV y JSON con diccionario de datos.

- **Dashboard:** https://chavobutassi.github.io/permian-analytics/
- **Datos abiertos:** https://chavobutassi.github.io/permian-analytics/open-data.html
- **Cuencas de shale de EE.UU.:** https://chavobutassi.github.io/permian-analytics/basins.html
- **Ambiente (sismicidad, quema de gas, metano):** https://chavobutassi.github.io/permian-analytics/environment.html
- **Producción por pozo:** https://chavobutassi.github.io/permian-analytics/well-production.html
- **Metodología, fuentes y limitaciones:** [METHODOLOGY.md](METHODOLOGY.md)
- **Cómo citar:** [CITING.md](CITING.md). El proyecto **todavía no tiene DOI**: está preparado para archivarse en Zenodo con su primer release (1.0.0). Habrá un DOI conceptual para el proyecto y uno por versión.
- **Informe semanal:** https://chavobutassi.github.io/permian-analytics/report.html, con imagen resumen, feed RSS y borradores de LinkedIn en español e inglés (en `reports/`, para revisión manual: nunca se publican solos). Se genera solo cuando hay datos nuevos y lista los datos faltantes.
- **Versionado:** semántico ([VERSIONING.md](VERSIONING.md)). Los refrescos semanales de datos no son versiones.
- **Publicación en Zenodo (pasos para el mantenedor):** [PUBLISHING.md](PUBLISHING.md)
- **Alcance:** datos mensuales a nivel cuenca. Las curvas de declinación por pozo, el water cut y el GOR necesitan datos por pozo (Texas RRC / Nuevo México OCD) y quedan para una etapa siguiente.
