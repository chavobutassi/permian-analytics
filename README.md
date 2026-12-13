# Permian Basin Production Analytics

**Automated analytics on U.S. shale oil & gas production, built on public U.S. Energy Information Administration (EIA) data.**

🔴 **Live dashboard:** https://chavobutassi.github.io/permian-analytics/
📦 **Repository:** https://github.com/chavobutassi/permian-analytics
👤 **Author:** Claudio Julián Butassi — Data & Business Intelligence Analyst

---

## Why this matters for the United States

Energy is one of the **16 critical-infrastructure sectors** identified by the U.S. Cybersecurity and Infrastructure Security Agency (CISA) — a sector whose reliability underpins nearly every other. The Permian Basin, spanning West Texas and New Mexico, is its single largest contributor: its shale and tight formations produce roughly **<!--CRUDE-->6.9<!--/CRUDE--> million barrels of crude oil per day — about <!--SHARE_PCT-->49<!--/SHARE_PCT-->% of total U.S. crude output** (EIA Short-Term Energy Outlook). This figure is **recomputed from EIA data on every weekly refresh** (Permian crude ÷ total U.S. crude), so it tracks the basin's real share over time rather than a fixed number.

Keeping critical-infrastructure data **ingested, checked, and visualized reproducibly** — with no manual steps and a clear trail back to the source — is what lets operators, regulators, and analysts make faster, better-informed decisions on resource allocation, transport capacity, and supply continuity. This project demonstrates that capability end to end on a critical-infrastructure dataset: it pulls official data straight from the EIA API, models basin dynamics, runs basic quality checks (coverage, missing values, ranges), and publishes an automatically refreshed dashboard.

### Relevance to my proposed endeavor

This project is a public demonstration of the data methods behind my proposed U.S. endeavor: **organizing large external datasets, checking their consistency, and presenting the results through accessible, decision-ready interfaces**, refreshed automatically and traceable to the source. The subject here is energy production, but the pipeline itself — ingest → check → visualize, on a schedule — is the same one I apply to operational-readiness and asset/resource data for the infrastructure operators, security providers, and field-service organizations my endeavor serves. Its companion project, [Vaca Muerta Analytics](https://github.com/chavobutassi/vaca-muerta-analytics), carries the same approach further into explicit asset-register and model (IFC) data validation.

## What it does

- **Crude & tight oil production** trends for the Permian, with the EIA forecast horizon clearly marked.
- **Efficiency analysis** — production against active rig count, showing how the basin grows output with fewer rigs.
- **New wells vs. base decline** — the central shale dynamic: new-well additions offsetting the natural decline of existing wells, with the resulting net change.
- **Drilled-but-uncompleted (DUC) inventory** alongside drilling and completion pace.
- **Energy Intelligence** — an automated reading in three blocks (*What the data shows*, *What it could mean*, *What to watch*) plus configurable alerts. See below.
- **Permian vs Vaca Muerta** — an international comparison that connects this project with [Vaca Muerta Analytics](https://github.com/chavobutassi/vaca-muerta-analytics): production, historical evolution, drilling activity, productivity ratios and trends of both basins in common units ([live page](https://chavobutassi.github.io/permian-analytics/compare.html)). See below.
- **Open data** — the datasets behind the site as downloadable CSV and JSON with stable URLs, a data dictionary, sources, versions and checksums ([open-data.html](https://chavobutassi.github.io/permian-analytics/open-data.html)). See below.

## Data source

All data comes from the **EIA Short-Term Energy Outlook (STEO)**, accessed programmatically through the [EIA API v2](https://www.eia.gov/opendata/) — no manual downloads. Seventeen series are used (Permian series plus U.S. total crude and the WTI price), including crude oil production (`COPRPM`), tight oil and shale gas by formation (`TOPRPM`, `SNGPRPM`), active rigs (`RIGSPM`), DUC inventory (`DUCSPM`), and new-well / existing-well production changes (`CONWPM`, `COEOPPM`). Recent months are EIA estimates and can be revised; the DUC count is derived by EIA from rig, drilling and completion estimates.

## Methodology & scope

- Data is **monthly, at basin/region granularity**. Values beyond the latest actual month are **EIA forecasts** (shaded in the dashboard).
- Units: crude and tight oil in **million bbl/day**; new-well and base-change series in **thousand bbl/day**; gas in **Bcf/day**.
- A note on scope: at basin granularity, well-level **decline-curve modeling (Arps), water cut, and gas-oil ratio are not available** — those require well-level data (Texas Railroad Commission / New Mexico OCD) and are planned for a v2. At this level, base decline is represented in aggregate via the existing-well production-change series.
- "Permian by formation" (~6.2 Mbbl/d) and "geographic Permian region" (~6.9 Mbbl/d) are distinct EIA series; this project is consistent about which it uses.

## How it works

```
explore_eia.py   →  discovers the Permian series available in the EIA API
etl.py           →  extracts the 17 series (with caching) → data/processed/permian.csv
analysis.py      →  KPIs + charts (PNG) for quick inspection
export_web.py    →  writes docs/data.js for the dashboard
intelligence.py  →  Energy Intelligence (run by export_web.py) → docs/intelligence.js
international.py →  Permian vs Vaca Muerta comparison → docs/international.js (docs/compare.html)
open_data.py     →  open data: docs/data/*.csv|json, docs/open-data.html, sitemap.xml, robots.txt
docs/index.html  →  self-contained Plotly dashboard (GitHub Pages)
```

## Energy Intelligence

`intelligence.py` reads the processed board and writes `docs/intelligence.js` (rendered by `docs/intel.js`) and `data/processed/intelligence.json`. It runs inside `export_web.py`, so it is rebuilt on every weekly refresh; each output carries a fingerprint of the data it was built from, and the dashboard flags a mismatch with the charts.

- **What the data shows** — per topic (production, drilling activity, productivity, base decline, DUC inventory, WTI): latest level, m/m, y/y and 3-month changes, runs of rises/falls, historical extremes ("highest since 2023-04"), and moves that are unusual against the previous 36 monthly changes (|z| ≥ 2).
- **What it could mean** — limited to three kinds of statement, each labelled: *arithmetic* (identities between series, e.g. net = new-well additions + base change; decline = rate × output split into size and rate effects), *association* (lagged correlations with r, n and period, never presented as cause), and *data caveats* (an unusual month in a recent EIA estimate may be revised; no cause assigned).
- **What to watch** — alert rules that are triggered or near their threshold, each with how often the same rule held historically and when it last did; EIA revisions since the previous data version; and the next release.
- **Alerts** — 19 rules of four types (threshold, run, historical percentile, z-score) defined in `intelligence_config.json`, where the breakeven price and every relevance threshold also live. Edit the file and re-run `python intelligence.py`.
- **Guardrails** — only actual months are used (EIA forecast months never enter a calculation); the module produces no forecasts; every statement lists its evidence (series, period, value, reference period, result).

Tests: `python -m pytest tests/`.

## International comparison: Permian vs Vaca Muerta

`international.py` connects the two portfolio projects. At every weekly refresh it reads the Permian board produced here and the monthly CSVs that [vaca-muerta-analytics](https://github.com/chavobutassi/vaca-muerta-analytics) publishes from Argentina's Secretaría de Energía (well-level production, Capítulo IV). It writes `docs/international.js` for [`compare.html`](https://chavobutassi.github.io/permian-analytics/compare.html), plus `data/processed/international.json` and a normalized monthly table (`international_monthly.csv`) for lineage.

- **Common units:** oil in kb/d (Vaca Muerta m³ × 6.2898 ÷ days in month) and gas in Bcf/d (thousand m³ × 35.3147 ft³/m³). Factors and thresholds are in `international_config.json`.
- **Compared:** production levels and the Vaca Muerta/Permian ratio, growth indexed to 2019, year on year and as 5-year compound growth, wells brought online over 12 months, and two productivity ratios (12-month output per well brought online; net growth per well brought online).
- **Not compared, and said so:** rig counts (no Vaca Muerta series), producing wells (no Permian series), EIA forecast months, and the causes of any difference. Every finding lists its indicators and periods.
- **Quality:** the Vaca Muerta input goes through 12 checks (schema, nulls, duplicates, negatives, dates, continuity, freshness, unit plausibility, monthly jumps, spikes in wells brought online, revisions, history length). A failed check, or the source being down, keeps the last good comparison and never blocks the Permian refresh. Spikes are reported and not adjusted: January 2024 shows 266 Vaca Muerta wells with a first production month, against a median of 35, and the producing-well count rises by 259 the same month.

## Open data

`open_data.py` publishes the data the site already uses as open, documented files. It only reads the outputs of the steps above (no extraction, no indicator recalculated), and it writes everything or nothing.

| Dataset | CSV | JSON | Content |
|---|---|---|---|
| `permian-monthly` | [csv](https://chavobutassi.github.io/permian-analytics/data/permian-monthly.csv) | [json](https://chavobutassi.github.io/permian-analytics/data/permian-monthly.json) | The 17 EIA STEO series, 2 derived columns and `data_status` (actual / estimate / forecast), one row per month since 2014 |
| `permian-alerts` | [csv](https://chavobutassi.github.io/permian-analytics/data/permian-alerts.csv) | [json](https://chavobutassi.github.io/permian-analytics/data/permian-alerts.json) | Current status, value, threshold and historical frequency of each Energy Intelligence rule |
| `permian-vs-vaca-muerta-monthly` | [csv](https://chavobutassi.github.io/permian-analytics/data/permian-vs-vaca-muerta-monthly.csv) | [json](https://chavobutassi.github.io/permian-analytics/data/permian-vs-vaca-muerta-monthly.json) | Both basins in common units, with rolling, growth and ratio metrics (no EIA forecast months) |

- **Data dictionary:** [CSV](https://chavobutassi.github.io/permian-analytics/data/data-dictionary.csv) · [JSON](https://chavobutassi.github.io/permian-analytics/data/data-dictionary.json). Every column has a description, unit, source (with the EIA series id), type, update frequency, last update and limitations. A test fails if a published column is not documented.
- **Catalog:** [catalog.json](https://chavobutassi.github.io/permian-analytics/data/catalog.json) lists version (data fingerprint), last update, coverage, sources, methodology, limitations, row count and SHA-256 of every file.
- **Search engines:** `open-data.html` is static HTML (readable without JavaScript) with Schema.org `DataCatalog` / `Dataset` JSON-LD for Google Dataset Search. `sitemap.xml` lists the pages with dates taken from the data, so it does not change between runs without new data. `index.html`, `briefing.html` and `compare.html` carry a `<noscript>` summary of the latest figures, written between `<!--OPEN_DATA_SUMMARY-->` markers.
- **robots.txt:** crawlers only read it at the root of a host. On GitHub Pages this site lives under `/permian-analytics/`, so `docs/robots.txt` takes effect only with a custom domain; until then the sitemap is submitted in Google Search Console.
- **License:** none declared yet for the derived files. The EIA and the Secretaría de Energía keep their own terms. The FracFocus wells snapshot is not republished as open data.

## Automation

A GitHub Actions workflow (`.github/workflows/refresh.yml`) runs every Monday and on demand:

1. installs pinned dependency ranges (`requirements-dev.txt`) and runs the test suite: if the pipeline code is broken, nothing is touched;
2. runs `etl.py` (EIA API, retries only on transient errors), `export_web.py` (dashboard data + Energy Intelligence) and `international.py` (Permian vs Vaca Muerta; keeps the last good comparison if the Vaca Muerta source fails) and `open_data.py` (downloadable datasets, dictionary, sitemap; warns and keeps the last files if it fails);
3. writes a job summary (`pipeline_report.py`), commits the data with push retries, and uploads the run log as an artifact;
4. **verifies the GitHub Pages deployment**: it polls the live site until it serves exactly the `data.js` just committed (up to 10 minutes) and fails otherwise;
5. fails the run when the ETL could not publish for a reason that needs attention (stale data, bad key, schema change, failed checks), after recording the attempt.

The EIA key lives only in the `EIA_API_KEY` repository secret (or a local `.env`, which is git-ignored); the pipeline strips it from logs, error messages and cached responses. The Dallas Fed breakeven price is a survey figure updated by hand once a year. The wells map (FracFocus) is a manual snapshot. See [DATA_ENGINEERING.md](DATA_ENGINEERING.md) for the full data contract and audit.

## Run it yourself

```bash
# 1. Get a free EIA API key at https://www.eia.gov/opendata/
# 2. Create a .env file with:  EIA_API_KEY=your_key
# 3. Install dependencies (add matplotlib for analysis.py)
pip install -r requirements-dev.txt

# 4. Run the pipeline
python etl.py          # download data (ETL_FORCE_REFRESH=1 ignores the 20-hour cache)
python analysis.py     # KPIs + charts
python export_web.py   # build dashboard data
python international.py  # Permian vs Vaca Muerta (reads the vaca-muerta-analytics files)
python open_data.py    # open data files, dictionary, sitemap
# open docs/index.html (or serve docs/ with: python -m http.server)
```

The `.env` file holds the API key and is excluded from version control via `.gitignore`.

## Data quality and indicators

Every API response is schema-validated (monthly periods, numeric values, the requested series only, no conflicting duplicates, no truncated pages, a single declared unit). Then every refresh runs 14 checks in `quality.py` before anything is published: one record per month, continuous calendar, key series present, no gaps in the actual series, plausible ranges, Permian share of U.S. crude in a sane band, the net-change identity, data freshness, a clean actual/forecast boundary, board schema and types, temporal consistency, extreme monthly jumps, EIA units against the recorded reference (`data/reference/eia_units.json`), and revisions against the previously published version. If a check fails, `etl.py` writes nothing new and the last good data stay live.

Each month is labelled `actual`, `estimate` (the 3 most recent actual months, a conservative convention because the EIA does not flag estimates in the API) or `forecast` (EIA STEO, after the last month with rig data), in the `data_status` column and in the charts. Every run, including failed ones, is recorded in `data/processed/run_log.jsonl` and `last_update.json`; `_metadata.json` holds the per-series lineage (EIA series, reported unit, rows, attempts, payload hash) and each transformation step. The result of each check is published in `docs/data.js` (`meta.checks`) and shown in the dashboard's *Data sources & methodology* section, which also defines every indicator and formula (MoM/YoY, share, output per rig, net oil change, DUC cover, WTI margin, lag correlation).

## Roadmap

- **v2 — well-level analytics:** integrate Texas RRC and New Mexico OCD data for true per-well decline curves, water cut, and GOR.

## Tech stack

Python (pandas, requests) · EIA API v2 · Secretaría de Energía open data (via vaca-muerta-analytics) · Plotly · GitHub Pages

---

## Resumen (Español)

Proyecto de analítica automatizada sobre la producción de petróleo y gas de la cuenca **Permian** (EE.UU.), construido sobre datos públicos de la **U.S. Energy Information Administration (EIA)**. Toma los datos directo de la API (sin descargas manuales), modela producción, actividad de perforación y la dinámica de pozos nuevos vs. declinación de base, y publica un **dashboard actualizado** en GitHub Pages.

**Dashboard en vivo:** https://chavobutassi.github.io/permian-analytics/

**Cómo correrlo:** conseguir una API key gratis en eia.gov/opendata, ponerla en un archivo `.env`, instalar dependencias (`pip install -r requirements-dev.txt`, más matplotlib para `analysis.py`) y correr en orden `etl.py` → `analysis.py` → `export_web.py`, y abrir `docs/index.html`.

**Comparativo internacional:** `compare.html` compara Permian y Vaca Muerta (producción, evolución histórica, actividad de perforación, productividad y tendencias) en unidades comunes. Los datos de Vaca Muerta salen del proyecto hermano vaca-muerta-analytics y se actualizan en cada refresco semanal. Las diferencias de definición entre fuentes se listan en la página y no se concilian.

**Datos abiertos:** la página [Open data](https://chavobutassi.github.io/permian-analytics/open-data.html) publica los datasets en CSV y JSON con URLs estables (`/data/permian-monthly.csv`, `/data/permian-alerts.csv`, `/data/permian-vs-vaca-muerta-monthly.csv`), un diccionario de datos, el catálogo con versión, fecha, fuente, metodología, limitaciones y checksums, y metadatos Schema.org para Google Dataset Search. Los genera `open_data.py` en cada refresco semanal, a partir de las salidas del pipeline. Todavía no hay una licencia declarada.

**Alcance:** los datos del STEO son mensuales y a nivel cuenca; las curvas de declinación por pozo, el water cut y el GOR necesitan datos por pozo (Texas RRC / Nuevo México OCD) y quedan para la v2.
