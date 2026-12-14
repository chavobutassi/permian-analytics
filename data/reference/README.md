# Reference files

- `eia_units.json` — units reported by the EIA API for each STEO series, recorded the first time
  `etl.py` sees them. A later change fails the `unidades` quality check and blocks publication.
  Review the source before updating this file by hand.
- `permian_boundary.json` — the EIA Permian Basin outline and its five sub-basins (December 2017,
  public domain), coordinates rounded to 4 decimals, with the SHA-256 of the EIA zip it was built from.
  Used by `environment.py` to assign earthquakes, flares and wells to the basin. Rebuild with
  `python environment.py --boundary PermianBasin_Boundary_Structural_Tectonic.zip`.
