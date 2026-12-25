# Citing Permian Analytics

> **Archived on Zenodo.** Concept DOI: https://doi.org/10.5281/zenodo.25642856 · version 1.0.0: https://doi.org/10.5281/zenodo.25642857

GitHub reads [`CITATION.cff`](CITATION.cff) and offers APA and BibTeX through
the **Cite this repository** button on the repository page.

## Two kinds of DOI

There are two kinds of DOI:

| DOI | Points to | Use it when |
|---|---|---|
| **Concept DOI** (one for the project) | Always resolves to the latest version | You refer to the project in general |
| **Version DOI** (one per release) | One fixed archived release: code + data as published that day | You used specific values or results, and someone must be able to retrieve exactly them |

For research that relies on numbers, **cite the version DOI**: the EIA revises
past months with every monthly STEO release, so the live data change.

| | DOI |
|---|---|
| Concept DOI (all versions) | [10.5281/zenodo.25642856](https://doi.org/10.5281/zenodo.25642856) |
| Version 1.0.0 | [10.5281/zenodo.25642857](https://doi.org/10.5281/zenodo.25642857) |

## Reference formats

Replace the parts in brackets. `[version]` is a released version (e.g. 1.0.0);
`[year]` is the year of that release.

### After archiving (with DOI)

**APA 7**

> Butassi, C. J. ([year]). *Permian Analytics: Automated analytics and open data on Permian Basin oil and gas production* (Version [version]) [Computer software and data]. Zenodo. https://doi.org/[version DOI]

**Chicago (author-date)**

> Butassi, Claudio Julián. [year]. *Permian Analytics: Automated Analytics and Open Data on Permian Basin Oil and Gas Production*. Version [version]. Zenodo. https://doi.org/[version DOI].

**IEEE**

> C. J. Butassi, "Permian Analytics: Automated analytics and open data on Permian Basin oil and gas production," version [version], Zenodo, [year]. doi: [version DOI].

**BibTeX**

```bibtex
@software{butassi_permian_analytics,
  author    = {Butassi, Claudio Julián},
  title     = {{Permian Analytics: Automated analytics and open data on Permian Basin oil and gas production}},
  version   = {[version]},
  year      = {[year]},
  publisher = {Zenodo},
  doi       = {[version DOI]},
  url       = {https://doi.org/[version DOI]}
}
```

**RIS**

```
TY  - COMP
AU  - Butassi, Claudio Julián
TI  - Permian Analytics: Automated analytics and open data on Permian Basin oil and gas production
PY  - [year]
ET  - [version]
PB  - Zenodo
DO  - [version DOI]
UR  - https://doi.org/[version DOI]
ER  -
```

### Version 1.0.0

**APA 7**

> Butassi, C. J. (2026). *Permian Analytics: Automated analytics and open data on Permian Basin oil and gas production* (Version 1.0.0) [Computer software]. Zenodo. https://doi.org/10.5281/zenodo.25642857

### Citing a dataset file

Name the dataset, its data version (the fingerprint shown on the
[Open data](https://chavobutassi.github.io/permian-analytics/open-data.html) page
and in `catalog.json`) and the access date:

> Butassi, C. J. ([year]). *permian-monthly* (data version [fingerprint]) [Data set]. Permian Analytics. https://chavobutassi.github.io/permian-analytics/data/permian-monthly.csv. Accessed [access date].

## Cite the original sources too

Permian Analytics reshapes, checks and documents public data; it does not
produce it.

- **U.S. EIA.** The EIA states that its publications are in the public domain and asks
  for an acknowledgment that includes the publication date
  ([Copyrights and reuse](https://www.eia.gov/about/copyrights_reuse.php)):
  > U.S. Energy Information Administration. ([month year of the STEO release]). *Short-Term Energy Outlook*. https://www.eia.gov/outlooks/steo/
- **Vaca Muerta data** (comparison only):
  > Secretaría de Energía de la Nación (Argentina). (n.d.). *Well-level oil and gas production (Capítulo IV)* [Data set; descriptive title]. http://datos.energia.gob.ar/. Processed by Vaca Muerta Analytics, https://github.com/chavobutassi/vaca-muerta-analytics.
- **Breakeven reference** (dashboard only): Federal Reserve Bank of Dallas, *Dallas Fed Energy Survey*, first quarter 2026.

## Author

Claudio Julián Butassi. An ORCID iD will be added to `CITATION.cff` and
`.zenodo.json` when available.
