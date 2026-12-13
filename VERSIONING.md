# Versioning

Permian Analytics uses [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html)
(`MAJOR.MINOR.PATCH`) for the software **and** for its published data contract:
the files under `docs/data/`, their URLs, columns, units and meaning.

## What is versioned, and what is not

| Thing | Identified by | Changes |
|---|---|---|
| Software and data contract | Semantic version (`VERSION`, git tag `vX.Y.Z`) | On release, by hand |
| Data vintage (values) | Data fingerprint (`version` in `catalog.json`, `data_fingerprint` in `_metadata.json`) | Every weekly refresh with new EIA or Vaca Muerta data |
| Archived snapshot | Zenodo version DOI | One per release (see [PUBLISHING.md](PUBLISHING.md)) |

A weekly refresh changes values (new months, EIA revisions) but not the
contract, so it does **not** create a version. To cite exact values, cite a
released version: its archive holds the data as published on the release date.

## When to bump

**MAJOR**: a change that can break someone who uses the published data or code.
- A published file, column or URL is removed or renamed.
- A unit or the meaning of a column changes (e.g. thousand to million barrels per day).
- The `data_status` convention changes (e.g. the number of `estimate` months).
- A pipeline command or output path used by others changes incompatibly.

**MINOR**: a backward-compatible addition.
- A new dataset, column, page, indicator, alert rule or data source.
- A new documented output, or a new option that leaves defaults unchanged.

**PATCH**: a backward-compatible fix.
- Bug fixes that correct a calculation without changing its definition
  (say in the changelog which values change).
- Documentation, tests, quality checks, styling, dependency ranges.

Changes to thresholds in `intelligence_config.json` are MINOR when they change
alert outcomes and PATCH when they only fix a label.

## Pre-releases

`VERSION` holds `X.Y.Z-dev` between releases (now `1.0.0-dev`: nothing has been
released yet). Pre-release versions are never tagged or archived.

## Release procedure (summary)

1. Move the finished items under `## [Unreleased]` in `CHANGELOG.md`.
2. `python release.py prepare X.Y.Z` writes `VERSION`, `version` and
   `date-released` in `CITATION.cff` and dates the changelog section.
3. `python release.py check --release --tag vX.Y.Z` must pass (it requires a license).
4. Commit, merge to `main`, then tag `vX.Y.Z` on `main` and push the tag.
   The release workflow checks everything again and publishes the GitHub Release,
   which Zenodo archives once the integration is enabled.
5. Set `VERSION` to the next `-dev` version.

Full steps, including Zenodo: [PUBLISHING.md](PUBLISHING.md).
