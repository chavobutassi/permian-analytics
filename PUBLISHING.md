# Publicación en Zenodo y citación (guía para el mantenedor)

Estado actual: **el proyecto no está archivado en Zenodo y no tiene DOI.** Este
repositorio ya contiene los metadatos y las herramientas. Los pasos que siguen
requieren tu cuenta y tus decisiones, por eso no los ejecuta ningún script.

Archivos que intervienen:

| Archivo | Para qué |
|---|---|
| `CITATION.cff` | Metadatos de citación; GitHub los muestra en "Cite this repository" |
| `.zenodo.json` | Metadatos que Zenodo usa al archivar cada release. Si existe, Zenodo **ignora** `CITATION.cff` |
| `VERSION` | Versión actual (`1.0.0-dev` hasta el primer release) |
| `CHANGELOG.md` | Cambios por versión; ahí se anotan los DOI de cada versión |
| `release.py` | Prepara versiones, verifica consistencia y registra DOI |
| `.github/workflows/release.yml` | Al pushear un tag `vX.Y.Z`: verifica y publica el GitHub Release |
| `CITING.md`, `METHODOLOGY.md`, `VERSIONING.md` | Cómo citar, metodología y política de versiones |

## Paso 1: elegir la licencia (obligatorio antes del primer release)

Zenodo pide una licencia para cada depósito, y sin ella nadie puede reutilizar
formalmente el código ni los datos. `release.py check --release` se niega a
publicar sin licencia. La decisión es tuya; una combinación habitual:

- **Código:** MIT o Apache-2.0.
- **Datos publicados** (`docs/data/`): CC-BY-4.0. Exige atribución, que es lo
  que buscás para la citación.

Datos de origen: el EIA declara sus publicaciones de dominio público y pide
citarlo. Los datos de la Secretaría de Energía siguen los términos de
datos.energia.gob.ar. Revisalos antes de elegir la licencia de los datos derivados.

Una vez elegida:
1. Agregá el archivo `LICENSE` (y, si separás datos, `docs/data/LICENSE` o una nota en README).
2. En `CITATION.cff`, agregá debajo de `url:` una línea `license: MIT`, o la
   lista `license: [MIT, CC-BY-4.0]`.
3. En `.zenodo.json`, agregá `"license": "mit"` o el identificador elegido. Zenodo
   admite una sola licencia por depósito: usá la principal y mencioná la otra en `notes`.
4. Actualizá la nota "No license declared yet" en `open_data.py` (página Open
   data y `catalog.json`).

## Paso 2: ORCID (recomendado)

Si tenés ORCID iD (https://orcid.org), agregalo:
- En `CITATION.cff`, dentro del autor: `orcid: "https://orcid.org/0000-0000-0000-0000"`.
- En `.zenodo.json`, dentro de `creators`: `"orcid": "0000-0000-0000-0000"`.

También podés agregar `affiliation` en los dos archivos. No dejes valores de
ejemplo: los tests rechazan un ORCID con formato inválido.

## Paso 3: vincular GitHub con Zenodo

1. Entrá a https://zenodo.org y elegí **Log in → Log in with GitHub**, con la
   cuenta `chavobutassi`. Autorizá la aplicación.
2. Andá a **Account → GitHub** (https://zenodo.org/account/settings/github/).
3. Presioná **Sync now** y activá el interruptor de `chavobutassi/permian-analytics`.
   Zenodo instala un webhook en el repositorio, que podés ver en
   GitHub → Settings → Webhooks.
4. Desde ese momento, **cada GitHub Release publicado** crea una versión nueva en
   Zenodo con su propio DOI. Crear un tag sin release no dispara nada.

Recomendado en GitHub (Settings → General del repositorio):
- Description: "Automated analytics and open data on Permian Basin oil and gas production (EIA STEO)".
- Website: https://chavobutassi.github.io/permian-analytics/
- Topics: `permian-basin`, `oil-and-gas`, `energy-data`, `open-data`, `eia`, `vaca-muerta`.

## Paso 4: primer release (1.0.0)

Desde una rama, con todo mergeado y los tests en verde:

```bash
python release.py prepare 1.0.0
```

Regenerá la página Open data, que muestra la versión:

```bash
python open_data.py
```

Revisá `CHANGELOG.md` (sacá la frase "Planned as 1.0.0" de la sección 1.0.0) y
verificá:

```bash
python release.py check --release --tag v1.0.0
```

```bash
python -m pytest
```

Commit y merge a `main` (por PR). Después, desde `main` actualizado:

```bash
git tag -a v1.0.0 -m "Permian Analytics 1.0.0"
```

```bash
git push origin v1.0.0
```

El workflow **Release** vuelve a verificar todo (tests, metadatos, licencia,
formato CFF) y publica el GitHub Release con las notas del CHANGELOG. Si algo
falla, no publica nada: corregí, borrá el tag y repetí.

Alternativa manual: en GitHub → Releases → *Draft a new release*, elegí el tag
`v1.0.0` y pegá la salida de `python release.py notes 1.0.0`.

## Paso 5: registrar los DOI

Pocos minutos después del release, Zenodo crea el registro. En la página del
registro hay dos DOI:

- **DOI de versión** ("Version v1.0.0"): identifica exactamente ese archivo.
- **DOI conceptual** ("Cite all versions?" / "Concept DOI"): agrupa todas las
  versiones y siempre resuelve a la última.

Copiálos de Zenodo y registralos:

```bash
python release.py set-doi --concept 10.5281/zenodo.XXXXXXX
```

```bash
python release.py set-doi --version 1.0.0 10.5281/zenodo.YYYYYYY
```

Esto escribe el DOI conceptual en `CITATION.cff` (`doi:`), el de versión en
`identifiers:` y una línea en la sección 1.0.0 de `CHANGELOG.md`. Completá a mano:

- La tabla de DOI en `CITING.md`.
- El badge en `README.md`, que usa siempre el DOI **conceptual**:
  `[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.XXXXXXX.svg)](https://doi.org/10.5281/zenodo.XXXXXXX)`

Corré `python open_data.py` para que la página Open data muestre el DOI. Después, poné `VERSION` en la versión siguiente con sufijo `-dev` (por ejemplo
`1.1.0-dev`) y el mismo valor en `version:` de `CITATION.cff`, y volvé a correr `python open_data.py`. Los tests verifican que la página Open data muestre la versión y el DOI vigentes.

Limitación propia de Zenodo: el archivo de una versión **no puede contener su
propio DOI**, porque el DOI se asigna después de crear el archivo. Por eso el
`CITATION.cff` archivado en 1.0.0 no tendrá DOI; desde 1.0.1 o 1.1.0 incluirá el
conceptual. Es el comportamiento normal.

## Releases siguientes

1. Durante el desarrollo, anotá los cambios en `## [Unreleased]` de `CHANGELOG.md`.
2. Elegí el número según [VERSIONING.md](VERSIONING.md).
3. Repetí los pasos 4 y 5. El DOI conceptual no cambia; cada versión suma su DOI.

## Verificación

- GitHub: el repositorio muestra "Cite this repository" (lee `CITATION.cff`).
- `python release.py check` en verde. CI lo corre en cada test (`tests/test_citation.py`).
- Zenodo: el registro muestra el título, el autor, las palabras clave, la licencia
  y los identificadores relacionados de `.zenodo.json`.
- https://doi.org/10.5281/zenodo.XXXXXXX resuelve al registro.
