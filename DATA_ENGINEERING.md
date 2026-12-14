# Data engineering & data quality

How data moves from the EIA API to the public dashboard, what is checked on the way, and what was found in the
December 2026 audit.

## Pipeline

```
EIA API v2 (STEO, 17 series)
  └─ etl.py
       extract     GET per series · retries on timeout / connection / 408 / 425 / 429 / 5xx only
                   (exponential backoff + jitter, honours Retry-After) · 4xx fails fast
                   cache data/raw/<id>.json (20 h TTL, key-free, written only after validation)
       validate    response schema: response.data list · YYYY-MM periods · numeric values ·
                   only the requested seriesId · exact duplicates dropped, conflicting ones fatal ·
                   no truncated pages (total > rows) · one declared unit per series
       transform   period → month start · completion_ratio · net_oil_change · data_status
       checks      quality.controles() — 14 checks, any "fail" blocks publication
       load        atomic writes: permian.csv / permian.parquet / _metadata.json
       record      run_log.jsonl + last_update.json (also when nothing is published)
  └─ export_web.py → docs/data.js (rows + status + checks + last update)
       └─ intelligence.py → docs/intelligence.js
  └─ international.py → docs/international.js (Permian vs Vaca Muerta, see below)
  └─ basins.py → docs/basins.js (five U.S. shale basins, see below)
  └─ weekly_report.py → docs/reports/ (HTML, JSON, PNG, RSS) · docs/report.html · docs/og.png · reports/ (drafts)
  └─ open_data.py → docs/data/ (CSV, JSON, dictionary, catalog) · open-data.html · sitemap.xml
  └─ GitHub Actions commits → GitHub Pages serves docs/ → workflow verifies the served data.js
```

## International comparison (`international.py`)

```
data/processed/permian.csv ──────────────────────────────┐
raw.githubusercontent.com/chavobutassi/vaca-muerta-analytics/main/docs/data/
  01_vm_produccion_mensual.csv · 06_vm_nuevos_pozos.csv · _metadata.json
  extract     GET with retries on timeout / connection / 408 / 425 / 429 / 5xx, other 4xx fail fast;
              falls back to the local cache of the last download (data/raw/vaca_muerta) when available
  checks      schema · nulls · duplicates · negatives · dates · continuity (last 36 months) ·
              freshness (warn > 150 days) · unit plausibility · ±50% monthly jumps · spikes in wells
              brought online (warn) · revisions vs previous version (warn ≥ 5%) · history length
  transform   company rows → monthly totals · oil m³ → kb/d · gas thousand m³ → Bcf/d ·
              wells brought online from 2012 (left-censoring at the 2006 start) ·
              latest 3 months "provisional"
  build       Permian forecast months dropped · rolling, growth and ratio metrics · findings with evidence
  load        atomic writes: international_monthly.csv · international.json · docs/international.js
  record      international_log.jsonl (also when nothing is published)
```

- A failed check or an unreachable source keeps the previous `international.json` (outcome `kept_previous`, shown on the page). The script exits 1 only when there is no comparison to show at all, and that never stops the Permian publication.
- `fingerprints.permian` uses the same fingerprint as `data.js`; the page warns if they differ. `generated_at` changes only when either input changes.
- The data fingerprint rounds to 9 and then to 6 decimals. Different pandas versions can parse the same CSV value 1 ULP apart, and a single rounding then gave different fingerprints locally and in CI.

## Multi-basin analytics (`basins.py`)

```
data/processed/permian.csv (reference basin, not downloaded again) ───────────┐
EIA STEO, 55 series: 4 basins × 12 regional + 6 formation + NGMPPUS + COPRPM   │
  source      EIA_API_KEY set → EIA API v2 through etl._fetch_serie (same retries, schema
              validation, 20 h key-free cache in data/raw/) · no key or API error → EIA bulk
              STEO.zip (public, 3 attempts, cached in data/raw/steo_bulk/ for 20 h) ·
              BASINS_SOURCE=api|bulk forces one · BASINS_BULK_FILE=<path> reads a local copy
  checks      blocking: series present · units · non-negative · five-basin sum ≤ U.S. total (+1%)
              warnings: same STEO release (Permian crude: permian.csv vs source, ≤ 0.0005 M b/d) ·
              continuity · same last actual month · coverage from 2014-01 · ±30% monthly jumps
              lineage: permian.csv columns must map to the expected EIA series in _metadata.json
  transform   common monthly index · status per basin (forecast / estimate / actual) · derived
              metrics · rankings for the common month · availability matrix
  load        atomic writes: basins_monthly.csv · basins.json · docs/basins.js ·
              <noscript> summary in docs/basins.html (BASINS_SUMMARY markers)
  record      basins_log.jsonl (published / unchanged / kept_previous / failed)
```

- All or nothing: a blocking failure or an unreachable source keeps the previous output (`kept_previous`, shown on the page). Exit code 1 only when there is nothing to show at all; it never stops the Permian publication.
- Deterministic: the output only changes with the data. When the table fingerprint is unchanged, `generated_at`, `fetched_at` and `last_attempt` keep their previous values, so a run without new data produces no diff (checked with pandas 3.0.5 and 3.1.2).
- The 6-letter codes come from the EIA: `PM`, `BK`, `EF`, `HA`, `AP`. A new basin is a new entry in `basins_config.json` once its series are verified.

## Environmental intelligence (`environment.py`)

```
data/reference/permian_boundary.json (EIA outline + 5 sub-basins, from the EIA zip; sha256 recorded)
  seismicity  TexNet CSV API, one file per year since 2017 (ML ≥ 1.5), 4 attempts, 20 h cache
  flaring     World Bank GFMR workbook (sheet Dashboard_file, U.S. rows), 6-day cache
  methane     Envirofacts EF_W_EMISSIONS_SOURCE_GHG (onshore production) + EF_W_FACILITY_OVERVIEW (Permian)
  injection   RRC GIS layer 4: object ids in the bounding box, then POST batches of 500 (ids repeat)
  checks      per component: fields · events/locations inside the outline · non-negative ·
              latest year (warn) · sources add up to basin totals · complete paging
  transform   point-in-polygon (even-odd ray casting, numpy) · monthly / annual sums · 0.1° grids ·
              rolling windows · alerts with rule, evidence and caution
  load        atomic writes: env_seismicity_monthly.csv · env_flaring_annual.csv ·
              env_methane_basins.csv · env_methane_sources.csv · environment.json ·
              docs/environment.js · <noscript> summary in docs/environment.html (ENV_SUMMARY markers)
  record      environment_log.jsonl (per component: published / kept_previous / failed)
```

- Per-component fallback: a source that fails, or fails a blocking check, keeps its previous block and CSV (`kept_previous`, shown on the page); the other components update. Exit code 1 only when nothing at all can be shown.
- Deterministic: same inputs, same bytes (tested; checked with pandas 3.0.5 and 3.1.2). TexNet adds events daily, so the seismicity files change on most runs; flaring and methane change only when their sources publish.
- `python environment.py --boundary <zip>` rebuilds the reference outline from the EIA file.
- `tests/test_environment.py` covers point assignment, counts, windows, alerts (no causal wording), unit separation, fallbacks and determinism without network.

## Well-level production (`well_analytics.py`)

```
version probe  GO-TECH "Last updated on" date · RRC GoDrive listing (file, date, size): if both equal the
               last build (and the config hash), the run stops here: outcome "unchanged", nothing downloaded
new mexico     PermianBasin.zip (Access, read with mdbtools' mdb-export; every well, annual volumes of the last
               3 years) → deterministic sample → single_1.aspx monthly history per well (0.5 s pause,
               cached per GO-TECH version) → completions summed per well, unreported months dropped
texas          PDQ_DSV.zip through the GoDrive form (~3.7 GB, 25-day cache) → GP_DISTRICT (internal district
               codes) · OG_WELL_COMPLETION (wells per lease) · OG_LEASE_CYCLE read in 2-million-row chunks,
               districts 08/8A/7C since 2015 → oil leases with one well → RRC GIS locations by API (POST, 200 per call)
completeness   last month that ≥ 90% of recently active records have reported (per state)
checks         record counts · sample read ratio · monthly sums vs the annual file (NM) · locations found (TX) ·
               cohort size
transform      performance indicators · Arps fits (grid on b and Di, closed-form qi, log rate) with 6-month
               holdout · type curves · rankings · 0.1° grid · EIA cross-check
load           atomic writes: wells_header.csv · wells_monthly.csv · wells_dca.csv · well_analytics.json ·
               docs/well_production.js · <noscript> summary in docs/well-production.html (WELLS_SUMMARY markers)
record         well_analytics_log.jsonl (per state: published / unchanged / kept_previous / failed)
```

- Per-state fallback: a state that fails, or fails a blocking check, keeps its previous rows and block; the other state updates. In the workflow the step has its own 40-minute limit and `continue-on-error`, so it can never block the rest of the refresh.
- Deterministic: fixed sample order (SHA-256), grid search without random starts, two-step rounding.
- `tests/test_well_analytics.py` covers parsing, unreported months, completeness, formation rules, Arps fits, holdout, short histories, the single-well lease rule and the "unchanged" path, without network.

## Open data (`open_data.py`)

```
permian.csv · _metadata.json · intelligence.json · international.json   (outputs of the steps above)
  build       permian-monthly · permian-alerts · permian-vs-vaca-muerta-monthly (CSV + JSON with metadata)
              values rounded 9 → 6 decimals (same bytes with any pandas version), period as YYYY-MM
  document    data dictionary from the per-series lineage (EIA id, official name, reported unit),
              the transformation steps and the comparison caveats · a column without an entry is fatal
  catalog     version = data fingerprint · last update = the input's generated_at · SHA-256 and size per file
  page        open-data.html (static, JSON-LD) · sitemap.xml (lastmod from data dates) · robots.txt ·
              <noscript> summaries in index / briefing / compare
  load        everything built in memory, then atomic writes: a failure publishes nothing
```

- Deterministic: the same inputs give byte-identical files (tested), so a run without new data commits nothing.
- No new extraction, no recalculated indicator: the files are the pipeline outputs, reshaped and documented.
- `tests/test_open_data.py` checks files, dictionary coverage, checksums, values against `permian.csv` and `intelligence.json`, JSON-LD fields, the sitemap and the no-JS content.

## Weekly report (`weekly_report.py`)

```
intelligence.json · permian.csv · _metadata.json · international.json · last_update.json
  build       tables (latest actual month, m/m, y/y) · largest moves · highlights and alerts (Energy Intelligence)
              · changes vs previous report · data gaps · method notes
  decide      inputs key = data versions + last actual month + alert statuses + gap ids;
              unchanged → outcome no_new_data, nothing written; --force rebuilds the current ISO week
  render      HTML report + archive + RSS 2.0 · JSON · 1200×1200 PNG · og.png (Pillow, vendored fonts) ·
              Markdown + LinkedIn drafts + REVIEW.md in reports/ (not published)
  load        everything in memory, then atomic writes; og.png?v=<data version> in the pages
  record      report_log.jsonl (published / updated / no_new_data / failed, reason, inputs, gaps, files)
```

- A failure writes nothing, logs the reason and the workflow shows a warning; the Permian publication is not affected.
- No HTTP client: the step cannot post anywhere (tested).

## Actual, estimate, forecast

| `data_status` | Definition | Source of the rule |
|---|---|---|
| `forecast` | months after the last month with `active_rigs` | EIA does not forecast activity series; production and WTI beyond that month are STEO forecasts |
| `estimate` | the 3 most recent actual months (`quality.MESES_ESTIMADOS`) | a conservative convention, **not an EIA label**: the API does not mark estimates, and survey-based monthly reports (EIA-914 / PSM) lag about two months |
| `actual` | earlier months | EIA history; still revisable |

DUC counts are derived by the EIA from rig, drilling and completion estimates in every month.

## Quality checks (`quality.py`)

| Check | Fails when | Warns when |
|---|---|---|
| One record per month | a period repeats | |
| Continuous monthly calendar | a month is missing | |
| Key series present | a key column is absent | |
| No gaps in the actual series | a key series has nulls up to the last actual month | |
| Plausible values and units | a value leaves its loose range (unit/column-shift guard) | |
| Permian share of U.S. crude | share outside 20–80% | |
| Net = new wells + base change | identity error ≥ 0.01 k bbl/d | |
| Data freshness | | last actual month older than 75 days |
| Forecast kept separate | | no forecast months |
| Board schema and types | unparseable periods, non-numeric columns, unknown `data_status` | unexpected columns |
| Temporal consistency | last actual month not yet complete; activity series with values after the boundary; crude missing in actual months | |
| Extreme monthly jumps | | robust z ≥ 6 in the last 3 actual months (8 series) |
| Source units unchanged | an EIA-declared unit differs from `data/reference/eia_units.json` | |
| Revisions vs. previous version | published months disappear, the last actual month goes back, or a level series is revised ≥ 30% | revisions ≥ 5% |

Results are stored in `_metadata.json` and published in `docs/data.js` (`meta.checks`, with
`checks_source: "etl"` when they were computed against the previous version and the EIA units).

## Exit codes and alerts

| Situation | Data | Run |
|---|---|---|
| Published | new version | green |
| EIA unreachable, data < 10 days old | previous kept | green, recorded as `kept_previous` |
| EIA unreachable, data ≥ 10 days old | previous kept | red |
| 4xx other than 408/425/429 (bad key, bad request) | previous kept | red at once |
| Response schema invalid | previous kept | red |
| Any quality check fails | previous kept | red |
| Pages does not serve the new `data.js` within 10 min | published | red |
| Manual run on a branch other than `main` (test run) | committed to that branch | Pages check skipped (Pages serves `main`) |

## Traceability

- `_metadata.json` — run id, code version (commit), data fingerprint, per-series lineage (EIA series,
  description, unit expected/reported, rows, period range, api/cache, attempts, duplicates dropped,
  non-numeric values, payload SHA-256), transformation steps with row counts, column profile, checks.
- `run_log.jsonl` — one line per run (last 500), including failures and their reason.
- `last_update.json` — last attempt vs. last successful publication.
- `logs/etl.log` — detailed log, uploaded as a workflow artifact (30 days), not versioned.
- The same fingerprint (`intelligence.fingerprint`) ties `_metadata.json`, `data.js` and `intelligence.js`.

## Audit findings (December 2026)

| Area | Finding | Action |
|---|---|---|
| Credentials | The key was never committed; GitHub masked it as `***` in Actions logs, but the ETL logged the full request URL (key included) and EIA responses echo request parameters into the local cache | Key redacted from all messages, `urllib3` logs silenced, cached payloads stripped of request parameters; tests assert the key appears in no output file |
| Retries | Retried every error, including 4xx that cannot recover; fixed 10/20/30 s waits | Retries only transient errors, exponential backoff with jitter, `Retry-After`; 4xx fails fast and red |
| Run history | 3 red runs since August 2026 (Aug 10, Aug 31, Oct 19; the October one a 504 before retries existed); failed attempts left no trace in the repo | Every run recorded in `run_log.jsonl` / `last_update.json`; dashboard shows "last check" |
| Cache | Never expired locally (only CI deleted it) | 20-hour TTL, `ETL_FORCE_REFRESH` |
| Schema | API responses were not validated; duplicates in a series would have multiplied rows in the merge | `validar_payload()` |
| Units | Units documented by hand only | EIA-declared units recorded and pinned |
| Revisions | Revisions and lost history went unnoticed | `revisiones` check |
| Writes | CSV/metadata written in place | atomic writes; parquet read back and compared |
| Dependencies | Unpinned inline `pip install` | `requirements.txt` / `requirements-dev.txt` with major-version ranges, pip cache |
| Workflow | No tests, no concurrency guard, single push attempt, no deployment check | tests gate, concurrency group, 30-min timeout, push retries with rebase, job summary, log artifact, Pages verification |
| Dashboard scripts | No syntax check; a stray parenthesis in `docs/intel.js` blanked the Energy Intelligence block | `tests/test_web.py` parses every script with Node |
| Historical files | `charts/01_produccion.png`, `02_actividad.png`, `03_ducs.png` are not produced by any script; all `charts/*.png` date from 2026-08-08 and are not refreshed by CI. `series_permian.txt` is UTF-16. `permian.parquet` is rewritten only by the ETL | Kept as is (not used by the dashboard); listed here for a later clean-up |
| GitHub Pages | Served from `main` / `docs`. Since August: 41 successful deployments, 3 cancelled (superseded by a newer push) and 1 failure: the 2026-10-05 data commit (`40ca539`) was never deployed, and nothing alerted; the site kept the previous data until the next push a week later | The workflow now checks that Pages serves the committed `data.js` and turns red if not |

## Data health

Modules keep their last good output when a source fails, so a successful run can
still contain older data. `health.py` reads the `*_log.jsonl` files and writes
`data/processed/health.json`, a table in the job summary and one warning per source
that did not refresh. It does not fail the run and does not download anything.
