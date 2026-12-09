# Reference files

- `eia_units.json` — units reported by the EIA API for each STEO series, recorded the first time
  `etl.py` sees them. A later change fails the `unidades` quality check and blocks publication.
  Review the source before updating this file by hand.
