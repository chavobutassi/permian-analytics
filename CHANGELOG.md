# Changelog

All notable changes to Permian Analytics are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html) as defined for this
project in [VERSIONING.md](VERSIONING.md).

Weekly data refreshes are **not** versions: they change the data, not the
software or the published data contract. Each data vintage is identified by its
fingerprint (`version` in [`catalog.json`](https://chavobutassi.github.io/permian-analytics/data/catalog.json)).

No version has been released or archived on Zenodo yet. The first archived
release is planned as **1.0.0** and will contain the section below.

## [Unreleased]

Planned as 1.0.0, the first archived release. Content as of December 2026:

### Added
- On phones, page sections start folded and open from their title.
- "Signals at a glance" panel on the dashboard: the status of the alert rules by
  variable, and a warning when the last data check failed.
- Data health report (`health.py`): after each run it lists, per source, whether it
  refreshed, when it was last confirmed and how many runs in a row it has failed,
  with a workflow warning for each one that did not.
- Automated extraction of 17 monthly EIA Short-Term Energy Outlook series through
  the EIA API v2, with response validation, 14 quality checks, per-series lineage
  and a run log (`etl.py`, `quality.py`).
- Monthly classification of every row as `actual`, `estimate` or `forecast`.
- Dashboard, Briefing, Wells map (FracFocus snapshot) and 3D diorama on GitHub Pages.
- Energy Intelligence: rule-based reading of the data and 19 configurable alert
  rules with historical frequencies (`intelligence.py`).
- International comparison with Vaca Muerta (Argentina) in common units
  (`international.py`).
- Multi-basin analytics (`basins.py`, `basins.html`): the Permian next to the Bakken,
  Eagle Ford, Haynesville and Appalachia on the same EIA STEO regional series, units and
  months; comparative indicators, rankings, an availability matrix, per-basin methodology
  and EIA series IDs, 9 input checks; dataset `us-shale-basins-monthly`.
- Environmental intelligence (`environment.py`, `environment.html`): TexNet earthquakes by
  magnitude and sub-basin with Texas injection/disposal well locations as context (no
  attribution), World Bank GFMR satellite flaring estimates, EPA GHGRP Subpart W methane,
  CO2 and N2O kept in separate units, maps, comparisons and documented alerts; EIA Permian
  outline as reference area; per-source fallback; datasets `permian-seismicity-monthly`,
  `permian-gas-flaring-annual`, `ghgrp-methane-basins-annual`, `permian-methane-sources-annual`.
- Well-level production analytics (`well_analytics.py`, `well-production.html`): New Mexico
  OCD C-115 well records (through GO-TECH) and the Texas RRC PDQ dump (single-well oil
  leases), a normalised well/month structure, cumulative and initial production, GOR,
  water cut, type curves, Arps exponential/hyperbolic/harmonic fits validated on 6 held-out
  months, 12-month projections with stated assumptions, well comparison, map and ranking;
  source-version check before any download; datasets `permian-well-production-monthly`,
  `permian-well-performance`, `permian-well-decline-curves`.
- Open data: eleven datasets in CSV and JSON with stable URLs, a data dictionary,
  a catalog with fingerprints and SHA-256 checksums, Schema.org Dataset metadata,
  sitemap (`open_data.py`).
- Weekly Energy Report (`weekly_report.py`, `report_images.py`): HTML/JSON report with
  m/m and y/y tables, highlights, alerts, data gaps and methodology notes; summary image;
  RSS feed; dynamic Open Graph image; LinkedIn drafts in Spanish and English for manual
  review; run log. Published only when the data change.
- Citation and archiving metadata: `CITATION.cff`, `.zenodo.json`, `VERSION`,
  this changelog, `release.py` and the release workflow.
- Documentation: `METHODOLOGY.md`, `DATA_ENGINEERING.md`, `CITING.md`,
  `VERSIONING.md`, `PUBLISHING.md`.

### Development history before versioning
Dates are those of the commits on `main`.
- 2026-08-08: first ETL, analysis and dashboard.
- 2026-08-09: weekly automated refresh (GitHub Actions); Briefing page.
- 2026-09-29: FracFocus wells map.
- 2026-11-14: Permian share of U.S. crude computed from EIA data.
- 2026-11-16: retries and keep-last-good-data on source outages.
- 2026-12-09: Energy Intelligence module; data engineering and quality hardening;
  shared page identity; Permian vs Vaca Muerta comparison.
- 2026-12-13: open data.
