# Permian Analytics — Audit (state before Phase 1)

Snapshot taken at commit `9464f7a` (2026-12-09), before any Phase 1 change.
Phase 1 scope: visual redesign only. No data, calculation or automation changes.

## 1. Architecture

Static site served by GitHub Pages from `/docs`. No build step, no framework, no bundler.

| Layer | Files | Role |
|---|---|---|
| Ingestion | `etl.py`, `quality.py` | EIA API v2 (STEO) → `data/processed/permian.{csv,parquet}` + `_metadata.json`. Runs 9 quality checks; aborts without writing if any fails. |
| Ingestion (wells) | `etl_v2.py`, `explore_fracfocus.py` | FracFocus registry → grid/KPIs. Run manually (September 2026 snapshot). |
| Export | `export_web.py` | Writes `docs/data.js` (`window.PERMIAN`) incl. `meta.checks`. |
| Presentation | `docs/index.html`, `briefing.html`, `wells.html`, `diorama.html` | Four independent HTML files, each with its own inline CSS and JS. |
| Shared JS | `docs/sowhat.js`, `docs/analytics.js` | "So what?" copy + `BREAKEVEN`; PostHog loader (cookieless). |
| Data in browser | `docs/data.js` (~70 KB), `docs/wells_web.js` (~100 KB) | Loaded as plain `<script>`; no fetch, works on any static host. |
| Automation | `.github/workflows/refresh.yml` | Mondays 12:00 UTC + manual dispatch; `etl.py` → `export_web.py` → commit data. |
| Legacy | root `index.html`, `charts/*.png`, `analysis.py`, `etl_v2.py` | Stale copy of an early dashboard (not served; Pages uses `/docs`) and static PNGs. Left untouched. |

External dependencies (CDN): Plotly 2.32.0 (index, briefing, wells), Three.js 0.160.0 (diorama, importmap), Google Fonts (Archivo, Inter, IBM Plex Mono, Newsreader on briefing), Esri raster tiles (wells map), PostHog (`us.i.posthog.com`).

## 2. Pages and components

### index.html — Permian Basin Energy Intelligence (dark)
- Header, sticky section subnav (7 anchors), filters (From, To, Show EIA forecast).
- 8 KPI cards with m/m, y/y chips, sparkline, interpretation, formula tooltip.
- Charts (Plotly): production (Oil/Gas/Both × Level/YoY/Cumulative), rigs vs output, output per rig, new wells vs decline, price vs drilling (+ $67 breakeven line), DUC inventory, monthly DUC change.
- Energy Intelligence (shows / could mean / watch with triggers), 3 "So what?" cards, methodology (source, 9 checks from `meta`, indicator table, limits).

### briefing.html — Data Briefing (editorial, light body + dark hero/closing)
- Serif body (Newsreader), 4 chapters with stat triplets, one Plotly chart each, "Read the chart / The data shows" lines, hero chart, closing.

### wells.html — Wells map (light)
- 4 KPIs, Plotly `densitymapbox` over Esri basemaps (Light/Satellite/Hybrid), top operators, wells per year, wells by county, note, footer.

### diorama.html — 3D diorama (light page, dark stage)
- Three.js columns by cell, derricks (rigs) and tanks (DUCs) per month, slider + Play, HUD, legend, fallback, note.

## 3. Calculations (all client-side, in `index.html` unless noted)
- MoM / YoY: `(x_t / x_ref − 1)·100`; differences (pts, k bbl/d, $) for share, net, margin.
- Share of U.S. crude: `crude_oil_prod / us_crude_prod`. Output per rig: `crude·1000 / rigs`. Net = `newwell_oil_prod + existing_oil_change`. DUC cover: `ducs / new_wells_completed`. Margin: `wti − 67`.
- Lag correlation: Pearson r of YoY(A) at t−L vs YoY(B) at t, L = 0…12, since 2022 (association only).
- Briefing recomputes its own latest values and YoY from `window.PERMIAN` (same series, same definitions).
- Diorama: rigs and DUCs from EIA monthly rows (actual months, ≥ 2014-01); column height ∝ (n/max)^0.6; derrick/tank placement seeded and illustrative.

## 4. Findings (design / UX / consistency)
1. **Two visual languages.** `index` is dark; `wells`, `diorama` light; `briefing` light with dark bands. Tokens are duplicated in four inline `<style>` blocks (palette values differ: `--oil` #c47d1a vs #f2a33a, etc.).
2. **Four header patterns.** Different logo variants (light vs dark), different sticky behaviour; on `briefing` the page nav and the logo bar are both `sticky; top:0` and overlap.
3. **Nav.** Page nav is not sticky on `index`/`wells`/`diorama`; no skip link; no `aria-current`.
4. **Charts.** Colours and axis styling differ per page (navy bars on white vs. blue lines on dark); `wells` uses `#3a4652` text on transparent backgrounds that would be unreadable on a dark page.
5. **KPI hierarchy.** `index` has rich cards; `wells` KPIs are a plain 4-up row with a different component.
6. **Responsive.** Works at 390 and 1300 px (no horizontal scroll, verified before the change). Small-screen charts keep desktop margins.
7. **Accessibility.** Focus styles exist only on `index`; no `theme-color`; no skip-to-content.
8. **Performance / hosting.** All asset paths are relative (OK for Pages project site). Plotly (~3.5 MB) loads on three pages; unchanged in Phase 1.

## 5. Baseline verification (before changes)
Local headless Chromium (Plotly served from local copy):
- `index.html` @1300 and @390 px: 0 console/page errors, `scrollWidth` = viewport (no horizontal overflow), 9/9 checks displayed.
- Live site (GitHub Pages) at `9464f7a`: all sections render, refresh timestamp current.

## 6. Out of scope for Phase 1
Data model, ETL, quality checks, formulas, new indicators, new pages, replacing Plotly/Three.js, build tooling.

## 7. Phase 1 changes (implemented)
- New `docs/theme.css`: single design system (tokens, platform bar, status line, hero, KPI cards, panels, controls, footer, focus, reduced motion, print). Loaded by all four pages; page-specific rules stay inline.
- One **platform bar** on every page: logo + page tabs (`aria-current`), sticky on desktop, static on phones (tabs scroll horizontally); skip-to-content link; `theme-color`.
- `wells.html`, `briefing.html`, `diorama.html` moved to the same dark corporate look as `index.html`; footer logos use the dark variant.
- Charts share one palette (blue #5db6f0 / oil #f2a33a / gas #34c3b0 / decline #ef6b5f) with dark gridlines; wells map gets a **Dark** basemap (default) next to Light/Satellite/Hybrid; density colour scale retuned for dark.
- KPI component reused on `wells` (same card, accent top line); mobile 2-up grid without overflow; horizontal colour bar on phones.
- Not changed: data, ETL, quality checks, formulas, filters, chart content, automation workflow, analytics.

## 8. Phase 2 changes (implemented)
- New page `docs/analytics.html` (tab "Analytics" on every page), `docs/analytics-core.js`, `docs/indicators.js`, `validate_analytics.py`. `export_web.py` now also exports the EIA series `newwell_oil_per_rig` (already in the CSV). No change to ETL, quality checks or the weekly workflow.
- Findings that shaped the design (verified on the data, 154 actual months):
  - `net_oil_change` (EIA decomposition) does **not** equal the month-to-month change in reported crude (monthly mean absolute gap 69 k bbl/d, same sign in 74% of months), although the 12-month sums track closely. The page shows both and the residual instead of treating them as the same quantity.
  - Δ DUC equals drilled − completed within ±1 well (rounding).
  - EIA's `newwell_oil_per_rig` is a fixed ratio with the rig count lagged two months, so it differs ~2% from new-well oil ÷ same-month rigs; it is shown as an EIA estimate, not recomputed.
  - EIA documents rig productivity, legacy change and DUCs as estimates; those series are tagged *Estimate*.
- Validation: 78/78 checks pass (core unit tests; series, lag profiles, regressions, KPIs, volumes, period averages against pandas).
