"""
Open data — downloadable, documented and indexable datasets.

Reads what the pipeline already produced (no extraction, no recalculation of
indicators) and publishes it as stable, documented files:

  docs/data/permian-monthly.csv|json                  production, drilling activity, price (EIA STEO)
  docs/data/permian-alerts.csv|json                   current status of the Energy Intelligence alert rules
  docs/data/permian-vs-vaca-muerta-monthly.csv|json   international comparison, both basins, common units
  docs/data/us-shale-basins-monthly.csv|json          five U.S. shale regions on one structure (basins.py)
  docs/data/data-dictionary.csv|json                  every variable: description, unit, source, frequency, limits
  docs/data/catalog.json                              versions, coverage, checksums, sources, methodology
  docs/open-data.html                                 the OPEN DATA page (static HTML + Schema.org Dataset JSON-LD)
  docs/sitemap.xml, docs/robots.txt
  <noscript> summaries between OPEN_DATA_SUMMARY markers in index.html, briefing.html, compare.html

Inputs: data/processed/permian.csv, _metadata.json, intelligence.json, international.json,
basins.json and basins_monthly.csv,
docs/wells_web.js (snapshot date only, for the sitemap).

Output is deterministic: it only changes when the input data change, so a run
with no new data produces no diff.

    python open_data.py
"""
from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

log = logging.getLogger("open_data")

BASE_URL = "https://chavobutassi.github.io/permian-analytics/"
AUTHOR = {"@type": "Person", "name": "Claudio Julián Butassi", "url": "https://github.com/chavobutassi"}
REPO_URL = "https://github.com/chavobutassi/permian-analytics"

HERE = Path(__file__).resolve().parent
PROC = Path("data/processed")
DOCS = Path("docs")
DATA_DIR = DOCS / "data"
PAGE = DOCS / "open-data.html"
SUMMARY_PAGES = ["index.html", "briefing.html", "compare.html"]
SITEMAP_PAGES = ["index.html", "briefing.html", "compare.html", "basins.html", "environment.html", "well-production.html", "open-data.html", "wells.html", "diorama.html"]
REPORT_PAGES = ["report.html", "reports/index.html"]  # added to the sitemap when weekly_report.py has published

SRC_EIA = {"name": "U.S. Energy Information Administration (EIA), Short-Term Energy Outlook (STEO)",
           "url": "https://www.eia.gov/outlooks/steo/", "access": "EIA API v2, https://www.eia.gov/opendata/"}
SRC_SE = {"name": "Secretaría de Energía de la Nación (Argentina), well-level production (Capítulo IV)",
          "url": "http://datos.energia.gob.ar/",
          "access": "processed by Vaca Muerta Analytics, https://github.com/chavobutassi/vaca-muerta-analytics"}

FREQ_EIA = ("Rebuilt by the weekly pipeline (GitHub Actions, Mondays). The EIA publishes the STEO once a month, "
            "so values change about once a month; each release can revise past months.")
FREQ_INTL = ("Rebuilt by the weekly pipeline (Mondays) from the latest EIA data and the latest files published "
             "by Vaca Muerta Analytics (also refreshed weekly).")

STATUS_NOTE = ("data_status: 'forecast' = EIA STEO forecast (months after the last month with active rigs); "
               "'estimate' = the 3 most recent actual months, a conservative convention of this project, not an EIA "
               "label; 'actual' = earlier months.")


# ───────────────────────────── helpers ─────────────────────────────

def _read_json(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _atomic(dest: Path, data: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, dest)


def _clean(v):
    if v is None or v is pd.NA:
        return None
    if isinstance(v, np.bool_):
        return bool(v)
    if isinstance(v, (float, np.floating)):
        return None if not np.isfinite(v) else float(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    return v


def _csv_bytes(df: pd.DataFrame) -> bytes:
    buf = io.StringIO()
    df.to_csv(buf, index=False, na_rep="", lineterminator="\n")
    return buf.getvalue().encode("utf-8")


def _json_bytes(meta: dict, df: pd.DataFrame) -> bytes:
    rows = [{k: _clean(v) for k, v in r.items()} for r in df.to_dict(orient="records")]
    return (json.dumps({"metadata": meta, "data": rows}, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _round(df: pd.DataFrame, cols) -> pd.DataFrame:
    """Two-step rounding (9 then 6 decimals): same output whatever pandas version parsed the CSV."""
    df = df.copy()
    for c in cols:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float).round(9).round(6)
    return df


def _date(ts: Optional[str]) -> Optional[str]:
    return ts[:10] if ts else None


def _var(name, description, unit, source, limitations="", source_series=None, kind="measured"):
    return {"variable": name, "description": description, "unit": unit, "source": source,
            "source_series": source_series, "type": kind, "limitations": limitations}


def project_meta() -> dict:
    """Software version and concept DOI, read from VERSION and CITATION.cff (never written here)."""
    v = HERE / "VERSION"
    version = v.read_text(encoding="utf-8").strip() if v.exists() else None
    cff = HERE / "CITATION.cff"
    m = re.search(r"^doi:[ \t]*['\"]?(10\.5281/zenodo\.\d+)", cff.read_text(encoding="utf-8"), re.M) if cff.exists() else None
    return {"software_version": version, "doi": m.group(1) if m else None,
            "citation_guide": REPO_URL + "/blob/main/CITING.md",
            "methodology": REPO_URL + "/blob/main/METHODOLOGY.md"}


# ───────────────────────────── datasets ─────────────────────────────

EIA_LIMITS = {
    "crude_oil_prod": "Permian region as defined by the EIA (Texas and New Mexico); crude oil includes lease condensate.",
    "us_crude_prod": "National total, included to compute the Permian share of U.S. crude.",
    "tight_oil_prod": "Production from Permian formations, a different scope from the regional crude series. No forecast months.",
    "shale_gas_prod": "Production from Permian formations, a different scope from the regional gas series. No forecast months.",
    "gas_marketed_prod": "Marketed natural gas for the Permian region.",
    "active_rigs": "EIA monthly figure for the Permian region; can be a fractional monthly average. The EIA API reports no unit. No forecast months.",
    "new_wells_drilled": "EIA estimate; the EIA API reports no unit. No forecast months.",
    "new_wells_completed": "EIA estimate; the EIA API reports no unit. No forecast months.",
    "wells_drilled_per_rig": "EIA estimate; the EIA API reports no unit. No forecast months.",
    "ducs": "EIA estimate of drilled-but-uncompleted wells; the EIA API reports no unit. No forecast months.",
    "newwell_oil_prod": "The EIA labels this series 'One-year Trend': a trend estimate, not a direct monthly measurement.",
    "newwell_oil_per_rig": "The EIA labels this series 'One-year Trend'. Unit as reported by the EIA, per active rig.",
    "existing_oil_change": "The EIA labels this series 'One-year Trend'. Negative values are the decline of existing wells.",
    "newwell_gas_prod": "The EIA labels this series 'One-year Trend'.",
    "newwell_gas_per_rig": "The EIA labels this series 'One-year Trend'. Unit as reported by the EIA, per active rig.",
    "existing_gas_change": "The EIA labels this series 'One-year Trend'. Negative values are the decline of existing wells.",
    "wti": "National benchmark price (WTI spot), not specific to the Permian.",
}
COUNT_UNITS = {"active_rigs": "rigs", "new_wells_drilled": "wells per month", "new_wells_completed": "wells per month",
               "wells_drilled_per_rig": "wells per rig", "ducs": "wells"}


def dataset_permian(meta: dict) -> tuple[pd.DataFrame, dict, list]:
    df = pd.read_csv(PROC / "permian.csv", dtype={"period": str})
    df["period"] = df["period"].str[:7]
    num = [c for c in df.columns if c not in ("period", "data_status")]
    df = _round(df, num)
    lin = {x["column"]: x for x in meta.get("linaje", [])}
    tr = {c: t["detail"] for t in meta.get("transformaciones", []) for c in t["columns"]}
    src = f"{SRC_EIA['name']}, {SRC_EIA['access']}"
    vars_ = [_var("period", "Month, YYYY-MM.", "month", src, kind="key")]
    for c in num:
        x = lin.get(c)
        if x and x.get("eia_series"):
            unit = x.get("unit_reported") or f"{COUNT_UNITS.get(c, 'count')} (count; no unit in the EIA API)"
            vars_.append(_var(c, f"EIA STEO series {x['eia_series']}: {x['description'].strip()}.", unit, src,
                              EIA_LIMITS.get(c, ""), x["eia_series"]))
        else:
            unit = {"completion_ratio": "ratio", "net_oil_change": "thousand barrels per day"}.get(c, "")
            vars_.append(_var(c, f"Derived by this project: {tr.get(c, '')}.", unit,
                              "Derived from the EIA STEO series in this dataset (etl.py)",
                              "Inherits the limitations of its input series.", None, "derived"))
    vars_.append(_var("data_status", "Status of the month: actual, estimate or forecast.", "category",
                      "Classification by this project (etl.py)", STATUS_NOTE, None, "derived"))
    est = meta.get("estado_datos") or {}
    info = {
        "id": "permian-monthly",
        "title": "Permian Basin monthly oil and gas production, drilling activity and WTI price",
        "description": ("Monthly Permian Basin indicators from the U.S. EIA Short-Term Energy Outlook (STEO): crude oil, "
                        "tight oil, marketed and shale gas production; active rigs, new wells drilled and completed, "
                        "drilled-but-uncompleted (DUC) wells; new-well production and existing-well decline; U.S. crude "
                        "production and the WTI price. One row per month since 2014, with each month labelled actual, "
                        "estimate or EIA forecast."),
        "keywords": ["Permian Basin", "crude oil production", "natural gas production", "rig count", "DUC wells",
                     "shale", "tight oil", "EIA STEO", "Texas", "New Mexico", "WTI"],
        "sources": [SRC_EIA],
        "spatial": "Permian Basin (EIA region), Texas and New Mexico, United States",
        "temporal": f"{df['period'].min()}/{df['period'].max()}",
        "updated": _date(meta.get("generado_en")),
        "version": meta.get("data_fingerprint"),
        "frequency": FREQ_EIA,
        "methodology": ("Each of the 17 STEO series is downloaded from the EIA API v2, validated (schema, units, "
                        "duplicates, continuity, revisions; 14 checks) and joined by month. Two columns are derived "
                        "(completion_ratio, net_oil_change) and each month is classified (data_status). Nothing is "
                        "published if a check fails. Details: DATA_ENGINEERING.md."),
        "limitations": [
            "STEO values are EIA model estimates at regional level, not well-level measurements.",
            "The EIA revises past months with each monthly STEO release; this file always holds the latest release.",
            "Months flagged 'forecast' are EIA forecasts; 'estimate' is a convention of this project for the 3 latest actual months.",
            "Regional series (crude, marketed gas) and formation series (tight oil, shale gas) have different scopes.",
            "Series labelled 'One-year Trend' by the EIA are trend estimates.",
            "WTI is a national benchmark, not a Permian price.",
        ],
        "status_counts": {k: v.get("months") for k, v in est.items() if isinstance(v, dict)},
        "page": "index.html",
    }
    return df, info, vars_


def dataset_alerts(intel: dict) -> tuple[pd.DataFrame, dict, list]:
    rows = []
    for a in intel["alerts"]:
        r, h = a.get("rule") or {}, a.get("history") or {}
        rows.append({
            "rule_id": a["id"], "name": a["name"], "topic": a["topic"], "severity": a["severity"],
            "rule_type": r.get("type"), "metric": r.get("metric"), "statistic": r.get("stat"),
            "operator": r.get("op"), "threshold": a.get("threshold"), "near_band": r.get("near"),
            "period": a.get("period"), "status": a["status"], "value": a.get("value"), "unit": a.get("unit"),
            "condition": a.get("condition"),
            "history_months_met": h.get("months_met"), "history_months_evaluable": h.get("months_evaluable"),
            "history_rate_pct": h.get("rate_pct"), "history_from": h.get("from"),
            "current_run_months": h.get("current_run"), "last_met_before_run": h.get("last_before"),
        })
    df = pd.DataFrame(rows)
    df = _round(df, ["threshold", "near_band", "value", "history_rate_pct"])
    src = "Computed by this project (intelligence.py) from the permian-monthly dataset; rules in intelligence_config.json"
    lim_rule = "Thresholds are set by this project, not by the EIA. Rules use actual and estimate months only."
    vars_ = [
        _var("rule_id", "Stable identifier of the rule.", "text", src, kind="key"),
        _var("name", "Rule name.", "text", src, kind="derived"),
        _var("topic", "Topic: production, activity, productivity, decline, duc or price.", "category", src, kind="derived"),
        _var("severity", "Severity set in the configuration: alert, watch or info.", "category", src, lim_rule, kind="derived"),
        _var("rule_type", "Rule type: threshold, streak, percentile or zscore.", "category", src, kind="derived"),
        _var("metric", "Metric the rule evaluates (see the dashboard methodology).", "text", src, kind="derived"),
        _var("statistic", "Statistic of the metric: value, mom_pct, yoy_pct, pctile, z, streak.", "category", src, kind="derived"),
        _var("operator", "Comparison operator.", "text", src, kind="derived"),
        _var("threshold", "Threshold of the rule.", "unit of the rule", src, lim_rule, kind="derived"),
        _var("near_band", "Distance to the threshold reported as 'near'.", "unit of the rule", src, lim_rule, kind="derived"),
        _var("period", "Month evaluated (latest actual month), YYYY-MM.", "month", src, "The latest months are flagged as estimates in permian-monthly and can be revised.", kind="derived"),
        _var("status", "triggered, near, clear or unavailable.", "category", src, kind="derived"),
        _var("value", "Value of the statistic in that month.", "see unit", src, kind="derived"),
        _var("unit", "Unit of value and threshold.", "text", src, kind="derived"),
        _var("condition", "Rule in words.", "text", src, kind="derived"),
        _var("history_months_met", "Months in history where the rule held.", "months", src, "A historical frequency, not a probability or a forecast.", kind="derived"),
        _var("history_months_evaluable", "Months in history where the rule could be evaluated.", "months", src, kind="derived"),
        _var("history_rate_pct", "history_months_met / history_months_evaluable × 100.", "%", src, "A historical frequency, not a probability or a forecast.", kind="derived"),
        _var("history_from", "First month of the history used, YYYY-MM.", "month", src, kind="derived"),
        _var("current_run_months", "Consecutive months the rule has held up to period.", "months", src, kind="derived"),
        _var("last_met_before_run", "Last month the rule held before the current run, YYYY-MM.", "month", src, kind="derived"),
    ]
    info = {
        "id": "permian-alerts",
        "title": "Permian Basin energy intelligence alert rules: current status and historical frequency",
        "description": ("Current evaluation of the configurable alert rules of the Permian Analytics Energy Intelligence "
                        "module (production, drilling activity, productivity, base decline, DUC inventory and WTI price): "
                        "status in the latest actual month, value against threshold, and how often each rule held in "
                        "history. Computed from the permian-monthly dataset; no forecasts."),
        "keywords": ["Permian Basin", "energy intelligence", "alerts", "rig count", "DUC wells", "oil production"],
        "sources": [SRC_EIA],
        "spatial": "Permian Basin (EIA region), Texas and New Mexico, United States",
        "temporal": f"{intel.get('history_from')}/{intel.get('last_actual')}",
        "updated": _date(intel.get("generated_at")),
        "version": intel.get("data_fingerprint"),
        "frequency": FREQ_EIA,
        "methodology": ("Each rule (threshold, consecutive run, historical percentile or z-score of the monthly change) "
                        "is evaluated on actual and estimate months of permian-monthly; the same rule is evaluated on "
                        "every past month to report its historical frequency. Rules and thresholds: intelligence_config.json."),
        "limitations": [
            "Rules and thresholds are defined by this project, not by the EIA.",
            "Historical frequency describes the past; it is not a probability or a forecast.",
            "The latest months are estimates and can be revised, which can change a rule's status.",
        ],
        "page": "index.html#intelligence",
    }
    return df, info, vars_


INTL_VARS = [
    ("oil_kbd", "Oil production.", "thousand barrels per day",
     "Permian: EIA crude oil incl. lease condensate. Vaca Muerta: reported oil in m³ × 6.2898 ÷ days in month."),
    ("gas_bcfd", "Gas production.", "billion cubic feet per day",
     "Permian: marketed gas. Vaca Muerta: reported production in thousand m³ × 35.3147 ft³/m³. Not the same measure."),
    ("new_wells", "Wells brought online in the month.", "wells",
     "Permian: EIA estimate of new wells completed. Vaca Muerta: wells by first month with reported production, from 2012 only (the source starts in 2006)."),
    ("rigs", "Active rigs (Permian only).", "rigs", "No Vaca Muerta rig series is available: empty for Vaca Muerta."),
    ("producing_wells", "Wells reporting production in the month (Vaca Muerta only).", "wells", "Not in the EIA STEO: empty for the Permian."),
    ("oil_12m", "12-month rolling average of oil_kbd.", "thousand barrels per day", "Empty until 12 months are available."),
    ("new_wells_12m", "12-month rolling sum of new_wells.", "wells",
     "Vaca Muerta 2024-01 holds 266 wells against a median of 35 in the surrounding months (reported, not adjusted); 12-month sums that include it are affected."),
    ("oil_yoy_pct", "oil_kbd vs the same month a year earlier.", "%", ""),
    ("oil_index", "oil_kbd indexed to the basin's 2019 average (= 100).", "index", ""),
    ("oil_per_new_well_12m", "oil_12m × 1,000 ÷ new_wells_12m.", "barrels per day per well",
     "Relates whole-basin output to recent activity; it is not the output of the new wells."),
    ("net_add_per_new_well_12m", "Year-on-year change of oil_12m × 1,000 ÷ new_wells_12m.", "barrels per day per well",
     "Net of the decline of existing wells; arithmetic, not a measure of well performance."),
    ("oil_per_producing_well", "oil_kbd × 1,000 ÷ producing_wells (Vaca Muerta only).", "barrels per day per well", ""),
]


def dataset_intl(intl: dict) -> tuple[pd.DataFrame, dict, list]:
    frames = []
    for b in ("permian", "vaca_muerta"):
        s = intl["basins"][b]["series"]
        f = pd.DataFrame(s)
        f.insert(1, "basin", b)
        frames.append(f)
    df = pd.concat(frames, ignore_index=True)
    cols = ["period", "basin", "status"] + [v[0] for v in INTL_VARS]
    df = df[cols]
    df = _round(df, [v[0] for v in INTL_VARS])
    src = (f"Permian: {SRC_EIA['name']}. Vaca Muerta: {SRC_SE['name']}, {SRC_SE['access']}. "
           "Normalized and computed by this project (international.py)")
    vars_ = [_var("period", "Month, YYYY-MM.", "month", src, kind="key"),
             _var("basin", "permian or vaca_muerta.", "category", src, kind="key"),
             _var("status", "Permian: actual or estimate (EIA forecast months are excluded). Vaca Muerta: reported or provisional (latest 3 months).",
                  "category", src, "Both flags are conventions of this project, not labels from the sources.", kind="derived")]
    for name, desc, unit, lim in INTL_VARS:
        vars_.append(_var(name, desc, unit, src, lim, kind="derived" if name not in ("oil_kbd", "gas_bcfd", "new_wells", "rigs", "producing_wells") else "measured"))
    vm = intl["basins"]["vaca_muerta"]
    info = {
        "id": "permian-vs-vaca-muerta-monthly",
        "title": "Permian Basin vs Vaca Muerta: monthly oil and gas production, wells and productivity ratios",
        "description": ("Monthly comparison of the Permian Basin (United States, EIA STEO) and Vaca Muerta (Argentina, "
                        "Secretaría de Energía well-level production) in common units: oil in thousand barrels per day, "
                        "gas in billion cubic feet per day, wells brought online, 12-month averages, year-on-year growth, "
                        "an index to 2019 and productivity ratios. EIA forecast months are excluded."),
        "keywords": ["Permian Basin", "Vaca Muerta", "shale", "oil production", "natural gas", "Argentina",
                     "United States", "international comparison"],
        "sources": [SRC_EIA, SRC_SE],
        "spatial": "Permian Basin (Texas and New Mexico, United States) and Vaca Muerta formation (Neuquén basin, Argentina)",
        "temporal": f"{df['period'].min()}/{df['period'].max()}",
        "updated": _date(intl.get("generated_at")),
        "version": "-".join(v for v in (intl.get("fingerprints") or {}).values()),
        "frequency": FREQ_INTL,
        "methodology": ("Permian monthly series are taken from permian-monthly without forecast months. Vaca Muerta "
                        "company-level monthly files are summed by month and converted (6.2898 bbl/m³; 35.3147 ft³/m³; "
                        "days in month), after 12 input checks. Rolling, growth and ratio metrics are computed per "
                        "basin. Details: compare.html and DATA_ENGINEERING.md."),
        "limitations": [
            "The two sources define oil, gas and new wells differently; they are shown side by side, not reconciled.",
            "Rigs exist only for the Permian and producing wells only for Vaca Muerta.",
            "Recent months are flagged (Permian 'estimate', Vaca Muerta 'provisional') and can be revised.",
            "Vaca Muerta covers wells assigned to the Vaca Muerta formation, plus unconventional wells without a formation, as filtered by the Vaca Muerta Analytics pipeline.",
            f"Vaca Muerta data come from the files published by Vaca Muerta Analytics (pipeline run {_date((intl.get('vm_source') or {}).get('pipeline_run_utc')) or 'n/a'}).",
        ],
        "page": "compare.html",
        "latest": {"permian": intl["basins"]["permian"]["latest"], "vaca_muerta": vm["latest"]},
    }
    return df, info, vars_


FREQ_BASINS = ("Rebuilt by the weekly pipeline (Mondays) from the latest EIA STEO release; the EIA publishes the "
               "STEO once a month and each release can revise past months.")


def dataset_basins(bas: dict) -> tuple[pd.DataFrame, dict, list]:
    """us-shale-basins-monthly: the common structure written by basins.py, read as is."""
    df = pd.read_csv(PROC / "basins_monthly.csv", dtype={"period": str})
    num = [c for c in df.columns if c not in ("period", "basin", "status")]
    df = _round(df, num)
    src = f"{SRC_EIA['name']}, regional series; Permian via this project's ETL (permian-monthly), other basins via basins.py"
    codes = {b: v["code"] for b, v in bas["basins"].items()}
    vars_ = [_var("period", "Month, YYYY-MM.", "month", src, kind="key"),
             _var("basin", "EIA STEO region: " + ", ".join(f"{b} ({c})" for b, c in codes.items()) + ".", "category", src, kind="key"),
             _var("status", "actual, estimate or forecast, per basin.", "category", src, STATUS_NOTE, kind="derived")]
    for c, ic in bas["indicators"].items():
        vars_.append(_var(c, f"{ic['label']}. {ic['definition']}", ic["unit"], src,
                          "Series ID = prefix + basin code. " + ("EIA estimate. " if ic["group"] != "production" else "")
                          + ("No forecast months." if ic["group"] != "production" else "Includes EIA forecast months (status 'forecast')."),
                          source_series=ic["prefix"] + "{" + "|".join(codes.values()) + "}"))
    for c, fc in bas["formation_indicators"].items():
        ids = {b: a[c]["series"] for b, a in bas["availability"].items()}
        missing = ", ".join(b for b, i in ids.items() if not i)
        note = (f"Empty for {missing}: no EIA series. " if missing else "") + "No forecast months."
        vars_.append(_var(c, f"{fc['label']}. {fc['definition']}", fc["unit"], src, note,
                          source_series=", ".join(f"{b}: {i}" for b, i in ids.items() if i)))
    for d in bas["derived"]:
        vars_.append(_var(d["name"], d["description"], d["unit"], "Computed by this project (basins.py) from the EIA series above", kind="derived"))
    info = {
        "id": "us-shale-basins-monthly",
        "title": "U.S. shale basins: monthly oil and gas production, drilling activity and productivity (Permian, Bakken, Eagle Ford, Haynesville, Appalachia)",
        "description": ("Monthly EIA Short-Term Energy Outlook regional series for five U.S. shale regions on one structure: "
                        "crude oil and marketed gas production, rigs, wells drilled and completed, DUCs, new-well and existing-well "
                        "production trends, formation-level tight oil and shale gas where the EIA publishes them, and derived "
                        "shares, growth rates, indices and ratios."),
        "keywords": ["Permian Basin", "Bakken", "Eagle Ford", "Haynesville", "Appalachia", "Marcellus", "shale",
                     "oil production", "natural gas", "drilling rigs", "DUC wells", "EIA STEO"],
        "sources": [SRC_EIA],
        "spatial": "Permian, Bakken, Eagle Ford, Haynesville and Appalachia regions as defined by the EIA (United States)",
        "temporal": f"{df['period'].min()}/{df['period'].max()}",
        "updated": _date(bas.get("generated_at")),
        "version": (bas.get("fingerprints") or {}).get("basins"),
        "frequency": FREQ_BASINS,
        "methodology": ("Permian values are read from permian-monthly (this project's ETL); the other four regions are read "
                        "from the same EIA STEO release (EIA API v2, or the EIA bulk STEO file when no API key is available), "
                        f"after {len(bas.get('checks', []))} input checks. Same units and months for every basin; derived metrics are "
                        "arithmetic. Details: basins.html and METHODOLOGY.md."),
        "limitations": [
            "The regions are EIA STEO regions (groups of counties), not geological basin outlines, and do not add up to the U.S. total.",
            "Wells, DUCs and the new-well and existing-well series are EIA estimates; the new-well and existing-well series are one-year trends.",
            "Formation series (tight oil, shale gas) cover formations, not regions, and exist only for some basins.",
            "Rows with status 'forecast' are EIA forecasts; derived metrics on those rows inherit that status.",
            "Totals in barrels of oil equivalent use 6,000 cubic feet per barrel, an energy convention.",
        ],
        "page": "basins.html",
        "latest": bas.get("ranking_month"),
    }
    return df, info, vars_


FREQ_ENV = ("Rebuilt by the weekly pipeline (Mondays). The source itself is updated {}.")
SUB_LABELS = {"cbp": "Central Basin Platform", "delaware": "Delaware Basin", "midland": "Midland Basin",
              "ozona": "Ozona Arch", "val_verde": "Val Verde Basin", "outside": "inside the Permian outline but outside the five EIA sub-basins"}


def _env_src(env: dict, sid: str) -> dict:
    s = next(x for x in env["sources"] if x["id"] == sid)
    terms = s.get("license") or "No licence stated"
    if s.get("license_url"):
        terms += f" ({s['license_url']})"
    if s.get("terms"):
        terms += ". " + s["terms"]
    if s.get("attribution"):
        terms += " Attribution: " + s["attribution"] + "."
    return {"name": s["name"], "url": s["url"], "terms": terms}


def _env_info(env: dict, comp: str, **kw) -> dict:
    return {"updated": _date(env.get("generated_at")), "version": (env.get("fingerprints") or {}).get(comp),
            "page": "environment.html", **kw}


ENV_LIMIT_AREA = "Area: the EIA Permian Basin outline and sub-basins (2017), not the EIA STEO Permian region (counties) used in the production datasets."


def dataset_env_seismicity(env: dict) -> tuple[pd.DataFrame, dict, list]:
    """permian-seismicity-monthly: earthquake counts only; the TexNet event list is not redistributed."""
    df = pd.read_csv(PROC / "env_seismicity_monthly.csv", dtype={"period": str, "status": str})
    df = _round(df, [c for c in df.columns if c not in ("period", "status")])
    src = "TexNet Earthquake Catalog (BEG, UT Austin); counts computed by this project (environment.py)"
    vars_ = [_var("period", "Month, YYYY-MM (origin date of the earthquake, UTC).", "month", src, kind="key"),
             _var("status", "complete, or partial for the month in progress.", "category", src, kind="derived")]
    for c, m in (("events_ml2", "2.0"), ("events_ml3", "3.0"), ("events_ml4", "4.0")):
        vars_.append(_var(c, f"Earthquakes with local magnitude (ML) ≥ {m} located inside the EIA Permian outline.", "events", src,
                          "Detection improved as TexNet added stations from 2017; small events are undercounted in early years." if m == "2.0" else "",
                          kind="derived"))
    vars_.append(_var("max_ml", "Largest local magnitude in the month inside the outline.", "ML", src, kind="derived"))
    for c in [c for c in df.columns if c.startswith("ml2_")]:
        k = c[4:]
        vars_.append(_var(c, f"Earthquakes with ML ≥ 2.0 in {SUB_LABELS.get(k, k)}.", "events", src, kind="derived"))
    vars_.append(_var("unreviewed_pct", "Share of the month's ML ≥ 2.0 events whose TexNet evaluation status is not 'final' (automatic or preliminary).",
                      "%", src, kind="derived"))
    sb = env.get("seismicity") or {}
    info = _env_info(env, "seismicity",
        id="permian-seismicity-monthly",
        title="Permian Basin earthquakes per month by magnitude and sub-basin (TexNet, 2017 onwards)",
        description=("Monthly counts of earthquakes located by TexNet inside the EIA Permian Basin outline, by local magnitude class "
                     "(2.0, 3.0, 4.0 and above) and by EIA sub-basin, with the largest magnitude of each month. Counts only: "
                     "the event catalog stays with TexNet."),
        keywords=["Permian Basin", "induced seismicity", "earthquakes", "TexNet", "Delaware Basin", "Midland Basin", "Texas"],
        sources=[_env_src(env, "texnet"), _env_src(env, "eia_boundary")],
        spatial="Permian Basin outline (EIA, 2017), Texas and New Mexico; TexNet coverage is centred on Texas",
        temporal=f"{df['period'].min()}/{df['period'].max()}",
        frequency=FREQ_ENV.format("continuously (new events daily; analysts review automatic solutions)"),
        methodology=("Yearly CSV files from the TexNet catalog API (ML ≥ 1.5), de-duplicated by event ID, assigned to the outline and "
                     "sub-basins by point-in-polygon on the published epicentre. Details: environment.html and METHODOLOGY.md."),
        limitations=[ENV_LIMIT_AREA,
                     "TexNet's coverage of the New Mexico part of the basin is partial; New Mexico counts are incomplete.",
                     "The magnitude of completeness fell as stations were added; compare ML ≥ 3.0 across years.",
                     "Recent events can be automatic or preliminary and change after review.",
                     "Counts say nothing about cause; no event is attributed to an operation."],
        latest=sb.get("as_of"))
    return df, info, vars_


def dataset_env_flaring(env: dict) -> tuple[pd.DataFrame, dict, list]:
    df = pd.read_csv(PROC / "env_flaring_annual.csv", dtype={"production_status": str})
    df = _round(df, [c for c in df.columns if c not in ("year", "active_sites", "production_status")])
    src = "World Bank GFMR flare volume estimates (NOAA, Payne Institute, VIIRS); sums by this project (environment.py)"
    eia = "EIA STEO Permian region (permian-monthly), annual average of the 12 months"
    vars_ = [_var("year", "Calendar year.", "year", src, kind="key"),
             _var("volume_mcm", "Estimated flared gas at flare locations inside the EIA Permian outline.", "million cubic metres", src,
                  "Satellite estimate, not a reported volume.", kind="derived"),
             _var("active_sites", "Flare locations inside the outline with a volume above zero that year.", "locations", src,
                  "A location can group several nearby flares.", kind="derived"),
             _var("oil_field_share_pct", "Share of volume_mcm at locations the source classifies as oil fields.", "%", src, kind="derived"),
             _var("us_volume_mcm", "Estimated flared gas at all U.S. flare locations in the same file.", "million cubic metres", src, kind="derived"),
             _var("share_us_pct", "volume_mcm ÷ us_volume_mcm.", "%", src, kind="derived"),
             _var("oil_mbd", "Permian crude oil production, annual average.", "million barrels per day", eia, "Empty before 2014 and for incomplete years."),
             _var("gas_bcfd", "Permian marketed natural gas production, annual average.", "billion cubic feet per day", eia, "Empty before 2014 and for incomplete years."),
             _var("intensity_m3_per_bbl", "volume_mcm × 10^6 ÷ (oil_mbd × 10^6 × days in the year): cubic metres flared per barrel of oil.",
                  "cubic metres per barrel", "Computed by this project", "Indicative: the flare area and the production region are defined differently.", kind="derived"),
             _var("flared_pct_of_marketed_gas", "Flared gas (converted at 35.3147 cubic feet per cubic metre, per day) ÷ gas_bcfd.", "%",
                  "Computed by this project", "Indicative: the flare area and the production region are defined differently.", kind="derived"),
             _var("production_status", "actual, or estimate when the year includes months this project flags as estimates.", "category",
                  "Computed by this project", kind="derived")]
    for c in [c for c in df.columns if c.startswith("volume_mcm_")]:
        k = c[len("volume_mcm_"):]
        vars_.append(_var(c, f"Estimated flared gas in {SUB_LABELS.get(k, k)}.", "million cubic metres", src, kind="derived"))
    fb = env.get("flaring") or {}
    info = _env_info(env, "flaring",
        id="permian-gas-flaring-annual",
        title="Permian Basin gas flaring per year: satellite-estimated volumes, share of U.S. flaring and intensity (2012 onwards)",
        description=("Annual flared gas estimated from VIIRS satellite observations for each flare location (World Bank GFMR), "
                     "summed inside the EIA Permian Basin outline and by sub-basin, with the Permian share of U.S. flaring and "
                     "indicative ratios to EIA oil and gas production."),
        keywords=["Permian Basin", "gas flaring", "VIIRS", "World Bank", "GFMR", "GGFR", "natural gas", "satellite"],
        sources=[_env_src(env, "ggfr"), _env_src(env, "eia_boundary"), _env_src(env, "eia_steo")],
        spatial="Permian Basin outline (EIA, 2017), Texas and New Mexico",
        temporal=f"{int(df['year'].min())}/{int(df['year'].max())}",
        frequency=FREQ_ENV.format("once a year by the World Bank; a new file needs a new address in environment_config.json"),
        methodology=("Flare locations of the World Bank file assigned to the outline by point-in-polygon and summed by year. "
                     "Details: environment.html and METHODOLOGY.md."),
        limitations=[ENV_LIMIT_AREA,
                     "VIIRS estimates can miss small or intermittent flares and are revised when the source updates its method.",
                     "Annual only: the monthly VIIRS Nightfire product requires a data-use licence and is not used.",
                     "Licence of the source: CC BY 4.0 per the World Bank Data Catalog; attribute NOAA, the Payne Institute and the World Bank/GFMR."],
        latest=str(fb.get("latest_year")))
    return df, info, vars_


def dataset_env_methane_basins(env: dict) -> tuple[pd.DataFrame, dict, list]:
    df = pd.read_csv(PROC / "env_methane_basins.csv", dtype={"basin_code": str, "basin": str})
    df = _round(df, ["ch4_t", "co2_t", "n2o_t", "ch4_share_us_pct"])
    src = "EPA GHGRP Subpart W, onshore petroleum and natural gas production (Envirofacts); sums by this project (environment.py)"
    vars_ = [_var("year", "Reporting year.", "year", src, kind="key"),
             _var("basin_code", "AAPG geologic province code reported by the facility (430 = Permian Basin).", "code", src, kind="key"),
             _var("basin", "Basin name (the most frequent spelling in the latest year it appears).", "text", src),
             _var("facilities", "Facilities reporting (one operator's wells in one basin).", "facilities", src, kind="derived"),
             _var("ch4_t", "Reported methane emissions.", "metric tons of CH4", src, "Mostly calculated with emission factors; not measured.", kind="derived"),
             _var("co2_t", "Reported carbon dioxide emissions.", "metric tons of CO2", src, kind="derived"),
             _var("n2o_t", "Reported nitrous oxide emissions.", "metric tons of N2O", src, kind="derived"),
             _var("ch4_share_us_pct", "ch4_t ÷ all basins' CH4 in the onshore production segment that year.", "%", src, kind="derived"),
             _var("ch4_rank", "Rank of the basin by ch4_t that year (1 = largest).", "rank", src, kind="derived")]
    mb = env.get("methane") or {}
    info = _env_info(env, "methane",
        id="ghgrp-methane-basins-annual",
        title="Reported methane, CO2 and N2O from U.S. onshore oil and gas production by basin (EPA GHGRP Subpart W, 2015 onwards)",
        description=("Annual emissions reported to the EPA Greenhouse Gas Reporting Program by onshore petroleum and natural gas "
                     "production facilities, summed by basin. Each gas in its own unit; no CO2 equivalent."),
        keywords=["methane", "greenhouse gas", "EPA", "GHGRP", "Subpart W", "Permian Basin", "oil and gas", "emissions"],
        sources=[_env_src(env, "epa_w")],
        spatial="United States, onshore production basins (AAPG provinces)",
        temporal=f"{int(df['year'].min())}/{int(df['year'].max())}",
        frequency=FREQ_ENV.format("once a year by the EPA, about ten months after the reporting year ends"),
        methodology="Envirofacts table EF_W_EMISSIONS_SOURCE_GHG, onshore production segment, summed by year and basin. Details: METHODOLOGY.md.",
        limitations=["Only facilities above 25,000 t CO2e per year report; smaller operators are missing.",
                     "Only the onshore production segment carries a basin; gathering and boosting, processing and transmission are excluded.",
                     "Values are calculated by operators with EPA methods (mostly emission factors), not measured.",
                     "Years before 2015 have no basin and are left out."],
        latest=str(mb.get("latest_year")))
    return df, info, vars_


def dataset_env_methane_sources(env: dict) -> tuple[pd.DataFrame, dict, list]:
    df = pd.read_csv(PROC / "env_methane_sources.csv", dtype={"source": str, "cfr_paragraph": str})
    df = _round(df, ["ch4_t", "co2_t", "n2o_t"])
    src = "EPA GHGRP Subpart W, onshore production, basin 430 (Envirofacts); sums by this project (environment.py)"
    vars_ = [_var("year", "Reporting year.", "year", src, kind="key"),
             _var("source", "Emission source, labelled by this project from the 40 CFR 98.236 paragraph.", "category", src, kind="key"),
             _var("cfr_paragraph", "Paragraph of 40 CFR 98.236 under which the source is reported.", "code", src, kind="key"),
             _var("facilities", "Permian facilities reporting the source.", "facilities", src, kind="derived"),
             _var("ch4_t", "Reported methane emissions.", "metric tons of CH4", src, kind="derived"),
             _var("co2_t", "Reported carbon dioxide emissions.", "metric tons of CO2", src, kind="derived"),
             _var("n2o_t", "Reported nitrous oxide emissions.", "metric tons of N2O", src, kind="derived")]
    mb = env.get("methane") or {}
    info = _env_info(env, "methane",
        id="permian-methane-sources-annual",
        title="Permian Basin reported methane, CO2 and N2O by emission source (EPA GHGRP Subpart W, 2015 onwards)",
        description=("Emissions reported by onshore production facilities in the Permian Basin (basin 430), by emission source "
                     "(pneumatic devices, equipment leaks, venting and flaring, tanks, combustion...). Sources with no emissions are left out."),
        keywords=["methane", "Permian Basin", "EPA", "GHGRP", "Subpart W", "pneumatic devices", "flaring", "venting"],
        sources=[_env_src(env, "epa_w")],
        spatial="Permian Basin (AAPG province 430), Texas and New Mexico",
        temporal=f"{int(df['year'].min())}/{int(df['year'].max())}",
        frequency=FREQ_ENV.format("once a year by the EPA, about ten months after the reporting year ends"),
        methodology="Envirofacts table EF_W_EMISSIONS_SOURCE_GHG, basin 430, summed by year and 40 CFR 98.236 paragraph; the sources add up to the basin total in ghgrp-methane-basins-annual.",
        limitations=["Source labels changed over the years; they are grouped by regulatory paragraph, so a few labels cover renamed categories.",
                     "Values are calculated by operators with EPA methods (mostly emission factors), not measured.",
                     "Only facilities above 25,000 t CO2e per year report."],
        latest=str(mb.get("latest_year")))
    return df, info, vars_


# ───────────────────────────── page, JSON-LD, sitemap ─────────────────────────────

def _jsonld(datasets: list[dict]) -> dict:
    items = []
    for d in datasets:
        i, f = d["info"], d["files"]
        item = {
            "@type": "Dataset",
            "@id": BASE_URL + "open-data.html#" + i["id"],
            "name": i["title"],
            "description": i["description"],
            "url": BASE_URL + "open-data.html#" + i["id"],
            "identifier": f"{i['id']}@{i['version']}",
            "version": i["version"],
            "keywords": i["keywords"],
            "creator": AUTHOR,
            "publisher": AUTHOR,
            "isAccessibleForFree": True,
            "dateModified": i["updated"],
            "temporalCoverage": i["temporal"],
            "spatialCoverage": {"@type": "Place", "name": i["spatial"]},
            "isBasedOn": [s["url"] for s in i["sources"]],
            "measurementTechnique": i["methodology"],
            "variableMeasured": [{"@type": "PropertyValue", "name": v["variable"], "description": v["description"],
                                  "unitText": v["unit"]} for v in d["vars"]],
            "distribution": [{"@type": "DataDownload", "encodingFormat": fmt, "contentUrl": BASE_URL + f[k]["path"]}
                             for k, fmt in (("csv", "text/csv"), ("json", "application/json"))],
        }
        items.append(item)
    return {"@context": "https://schema.org", "@type": "DataCatalog",
            "name": "Permian Analytics open data", "url": BASE_URL + "open-data.html",
            "description": "Open, documented datasets on Permian Basin oil and gas, an international shale comparison, five U.S. shale basins and environmental indicators (earthquakes, gas flaring, methane), rebuilt by an automated pipeline from official sources.",
            "creator": AUTHOR, "publisher": AUTHOR, "dataset": items}


def _kb(n: int) -> str:
    return f"{n/1024:.0f} KB" if n >= 1024 else f"{n} B"


def render_page(datasets: list[dict], catalog: dict, summary: dict) -> str:
    e = html.escape
    nav = "".join(f'    <a href="{h}"{" class=\"active\"" if h == "open-data.html" else ""}>{t}</a>\n'
                  for h, t in [("index.html", "Dashboard"), ("briefing.html", "Briefing"), ("wells.html", "Wells map"),
                               ("diorama.html", "3D diorama"), ("compare.html", "Permian vs Vaca Muerta"), ("basins.html", "U.S. shale basins"), ("environment.html", "Environment"), ("well-production.html", "Well production"),
                               ("open-data.html", "Open data"), ("report.html", "Weekly report")])
    cards, dicts = [], []
    for d in datasets:
        i, f = d["info"], d["files"]
        srcs = "; ".join(f'<a href="{e(s["url"])}">{e(s["name"])}</a>' for s in i["sources"])
        terms = " ".join(f"{e(s['name'].split(' — ')[0].split(',')[0])}: {e(s['terms'])}" for s in i["sources"] if s.get("terms"))
        lim = "".join(f"<li>{e(x)}</li>" for x in i["limitations"])
        cards.append(f"""
    <article class="ds" id="{i['id']}">
      <h3>{e(i['title'])}</h3>
      <p class="desc">{e(i['description'])}</p>
      <p class="dl">
        <a class="btn" href="{f['csv']['path']}" download>CSV · {_kb(f['csv']['bytes'])}</a>
        <a class="btn" href="{f['json']['path']}" download>JSON · {_kb(f['json']['bytes'])}</a>
        <a class="btn ghost" href="#dict-{i['id']}">Data dictionary</a>
        <a class="btn ghost" href="{e(i['page'])}">View in the site</a>
      </p>
      <dl class="meta">
        <div><dt>Rows · columns</dt><dd>{d['rows']:,} · {len(d['vars'])}</dd></div>
        <div><dt>Coverage</dt><dd>{e(i['temporal'].replace('/', ' to '))}</dd></div>
        <div><dt>Last update</dt><dd>{e(i['updated'] or '—')}</dd></div>
        <div><dt>Version</dt><dd class="mono">{e(i['version'] or '—')}</dd></div>
      </dl>
      <p><b>Source:</b> {srcs}.</p>
      {f'<p><b>Terms of the sources:</b> {terms}</p>' if terms else ''}
      <p><b>Update frequency:</b> {e(i['frequency'])}</p>
      <p><b>Methodology:</b> {e(i['methodology'])}</p>
      <details><summary>Limitations</summary><ul>{lim}</ul></details>
      <p class="sha mono">SHA-256 · CSV {f['csv']['sha256'][:16]}… · JSON {f['json']['sha256'][:16]}…</p>
    </article>""")
        rows = "".join(
            f"<tr><td class=\"mono\">{e(v['variable'])}</td><td>{e(v['description'])}</td><td>{e(v['unit'])}</td>"
            f"<td>{e(v['source_series'] or v['type'])}</td><td>{e(v['limitations'])}</td></tr>" for v in d["vars"])
        dicts.append(f"""
    <h3 id="dict-{i['id']}">{e(i['id'])} <span class="sub">· {d['rows']:,} rows · updated {e(i['updated'] or '—')}</span></h3>
    <div class="tbl-wrap"><table class="f"><caption class="sr">Data dictionary of {e(i['id'])}</caption>
      <thead><tr><th scope="col">Variable</th><th scope="col">Description</th><th scope="col">Unit</th><th scope="col">Source series / type</th><th scope="col">Limitations</th></tr></thead>
      <tbody>{rows}</tbody></table></div>
    <p class="sub">Source of every variable: {e(d['vars'][1]['source'] if len(d['vars']) > 1 else '')}. Update frequency: {e(i['frequency'])}</p>""")
    ld = json.dumps(_jsonld(datasets), ensure_ascii=False, indent=1).replace("</", "<\\/")
    s = summary
    ver = catalog["datasets"][0]["version"]
    og_v = f"?v={s['og_version']}" if s.get("og_version") else ""
    if catalog.get("doi"):
        doi_html = (f'Concept DOI (all versions): <a href="https://doi.org/{e(catalog["doi"])}">{e(catalog["doi"])}</a>; '
                    "to cite exact values, use the DOI of the archived version listed in CITING.md.")
    else:
        doi_html = ("No DOI has been issued yet: the project will be archived on Zenodo with its first release. "
                    "Until then, cite the URL, the data version and the access date.")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Open Data — Permian Oil &amp; Gas Datasets (CSV, JSON) | Permian Analytics</title>
<meta name="description" content="Download documented Permian Basin datasets in CSV and JSON: monthly oil and gas production, rigs, new wells, DUC inventory and WTI from the EIA STEO, alert rules, a Permian vs Vaca Muerta comparison and five U.S. shale basins (Bakken, Eagle Ford, Haynesville, Appalachia). Sources, versions and data dictionary included.">
<link rel="alternate" type="application/rss+xml" title="Permian Weekly Energy Report" href="reports/feed.xml">
<link rel="canonical" href="{BASE_URL}open-data.html">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Claudio Butassi · Energy &amp; Data Analytics">
<meta property="og:title" content="Open Data — Permian Oil &amp; Gas Datasets | Permian Analytics">
<meta property="og:description" content="Documented CSV and JSON datasets on Permian Basin oil and gas, alert rules, a Permian vs Vaca Muerta comparison, five U.S. shale basins and Permian earthquakes, gas flaring and methane, rebuilt automatically from official sources.">
<meta property="og:url" content="{BASE_URL}open-data.html">
<meta property="og:image" content="{BASE_URL}og.png{og_v}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<script src="analytics.js" defer></script>
<script src="i18n.js" defer></script>
<script src="fold.js" defer></script>
<link rel="icon" type="image/svg+xml" href="favicon.svg">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Archivo:wght@700;800&family=Inter:wght@400;500;600&family=IBM+Plex+Mono:wght@500;600&display=swap" rel="stylesheet">
<script type="application/ld+json">
{ld}
</script>
<style>
  :root{{--bg:#07141c;--card:#0e2230;--card2:#112a3b;--border:#1c3a4d;--hair:#16303f;--ink:#e8eef3;--muted:#8da4b5;--soft:#b9c9d6;--oil:#f2a33a}}
  *{{box-sizing:border-box}}
  body{{margin:0;background:radial-gradient(1200px 520px at 80% -120px,#0f2f43 0,rgba(15,47,67,0) 70%),var(--bg);color:var(--ink);font-family:Inter,system-ui,sans-serif;font-size:14px;line-height:1.55}}
  .mono{{font-family:"IBM Plex Mono",monospace}}
  .wrap{{max-width:1320px;margin:0 auto;padding:0 clamp(12px,2.5vw,24px)}}
  a{{color:var(--oil)}}
  .hero{{padding:30px 0 6px}}
  .kicker{{font-family:"IBM Plex Mono",monospace;font-size:12px;letter-spacing:.16em;text-transform:uppercase;color:var(--muted);margin:0 0 10px}}
  h1{{font-family:Archivo,sans-serif;font-size:clamp(28px,4.4vw,46px);line-height:1.05;margin:0 0 12px;letter-spacing:-.015em}}
  .lede{{color:var(--soft);font-size:15.5px;max-width:88ch;margin:0}}
  .lede b{{color:#fff}}
  section.blk{{padding:30px 0 4px}}
  .sec-h{{display:flex;align-items:baseline;gap:12px;margin:0 0 6px}}
  .sec-h .n{{font-family:"IBM Plex Mono",monospace;font-size:12px;color:var(--oil);font-weight:600}}
  h2{{font-family:Archivo,sans-serif;font-size:22px;margin:0}}
  .sec-d{{color:var(--muted);margin:0 0 14px;max-width:90ch}}
  .grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}}
  @media(max-width:1100px){{.grid{{grid-template-columns:1fr}}}}
  .ds{{background:linear-gradient(180deg,var(--card2),var(--card));border:1px solid var(--border);border-top:3px solid var(--oil);border-radius:12px;padding:16px 18px;color:var(--soft);min-width:0}}
  .ds h3{{font-family:Archivo,sans-serif;font-size:16px;color:#fff;margin:0 0 8px;line-height:1.3}}
  .ds p{{margin:0 0 8px;font-size:13px;overflow-wrap:anywhere}}
  .ds b{{color:#fff}}
  .ds .desc{{color:var(--soft)}}
  .dl{{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0!important}}
  .btn{{display:inline-block;font-weight:600;font-size:12.5px;padding:6px 12px;border-radius:7px;background:var(--oil);color:#1a1205;text-decoration:none}}
  .btn.ghost{{background:transparent;color:var(--soft);border:1px solid var(--border)}}
  .btn:focus-visible{{outline:2px solid #fff;outline-offset:2px}}
  .meta{{display:grid;grid-template-columns:repeat(2,1fr);gap:8px;margin:0 0 10px}}
  .meta dt{{font-size:10.5px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);font-weight:600}}
  .meta dd{{margin:2px 0 0;color:#fff;font-size:13px}}
  details summary{{cursor:pointer;color:var(--muted);font-size:12.5px}}
  details ul{{margin:6px 0 0;padding-left:18px;font-size:12.5px}}
  .sha{{font-size:10.5px;color:#6f8798;margin-top:10px!important;word-break:break-all}}
  h3 .sub,.sub{{font-size:12px;color:var(--muted);font-weight:400}}
  #dictionary h3{{font-family:Archivo,sans-serif;font-size:16px;margin:22px 0 8px}}
  .tbl-wrap{{overflow-x:auto;background:var(--card);border:1px solid var(--border);border-radius:12px}}
  table.f{{width:100%;border-collapse:collapse;font-size:12.5px;min-width:820px}}
  table.f th{{text-align:left;font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);padding:8px 10px;border-bottom:1px solid var(--border)}}
  table.f td{{padding:7px 10px;border-bottom:1px solid var(--hair);vertical-align:top;color:var(--soft)}}
  table.f td:first-child{{color:#fff}}
  .sr{{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}}
  .panel{{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:16px 18px;color:var(--soft)}}
  .panel li{{margin-bottom:6px}}
  pre{{white-space:pre-wrap;font-family:"IBM Plex Mono",monospace;font-size:12px;color:#ffd9a0;margin:6px 0 0}}
  footer{{border-top:1px solid var(--hair);color:var(--muted);font-size:12px;padding:18px 0 44px;line-height:1.7;margin-top:26px}}
  footer .sig{{display:flex;align-items:center;gap:10px;margin-top:12px}}
  footer .sig img{{height:26px}}
</style>
<link rel="stylesheet" href="site.css">
</head>
<body>
  <nav class="pagenav"><div class="wrap">
{nav}  </div></nav>

<header class="site-hd"><div class="wrap in">
  <img src="logo-primary-dark.svg" alt="Claudio Butassi — Energy & Data Analytics">
  <span class="live"><span class="dot"></span>Open data · EIA STEO actual through <b>{e(s['last_actual'])}</b> · updated <b>{e(catalog['updated'])}</b> · version <b>{e(ver or '—')}</b></span>
</div></header>

<main class="wrap">
  <section class="hero">
    <p class="kicker">Open data · CSV · JSON · data dictionary</p>
    <h1>Open Data</h1>
    <p class="lede">The data behind Permian Analytics, ready to download and reuse: <b>{len(datasets)} datasets</b> in CSV and JSON with stable addresses, a data dictionary, sources, versions and checksums. The files are rebuilt by the same automated pipeline that updates the dashboard, from official sources: the <b>U.S. EIA Short-Term Energy Outlook</b> and, for the international comparison, Argentina's <b>Secretaría de Energía</b>. Latest actual month: <b>{e(s['last_actual'])}</b>. Permian crude oil production: <b>{s['crude']}</b> million barrels per day ({e(s['crude_period'])}, {e(s['crude_status'])}).</p>
  </section>

  <section class="blk" id="datasets" aria-labelledby="ds-title">
    <div class="sec-h"><span class="n">01</span><h2 id="ds-title">Datasets</h2></div>
    <p class="sec-d">Each file keeps the same address on every update; the version (a fingerprint of the input data) and the update date change. Machine-readable catalog: <a href="data/catalog.json">data/catalog.json</a>.</p>
    <div class="grid">{''.join(cards)}
    </div>
  </section>

  <section class="blk" id="dictionary" aria-labelledby="dict-title">
    <div class="sec-h"><span class="n">02</span><h2 id="dict-title">Data dictionary</h2></div>
    <p class="sec-d">Every variable with its description, unit, source series and limitations. Also as <a href="data/data-dictionary.csv">CSV</a> and <a href="data/data-dictionary.json">JSON</a>.</p>{''.join(dicts)}
  </section>

  <section class="blk" id="use" aria-labelledby="use-title">
    <div class="sec-h"><span class="n">03</span><h2 id="use-title">Using and citing the data</h2></div>
    <div class="panel">
      <ul>
        <li><b>Traceability.</b> Each dataset states its source, last update, version and methodology. The per-series EIA lineage and every pipeline run are recorded in the <a href="{REPO_URL}">repository</a> (<code>data/processed/_metadata.json</code>, <code>run_log.jsonl</code>); quality checks are described in <a href="{REPO_URL}/blob/main/DATA_ENGINEERING.md">DATA_ENGINEERING.md</a>.</li>
        <li><b>Verify a download.</b> Compare its SHA-256 with <a href="data/catalog.json">catalog.json</a>.</li>
        <li><b>Original sources.</b> The EIA and the Secretaría de Energía keep their own terms of use; please also cite them. The derived datasets are licensed under <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a> and the code under MIT.</li>
        <li><b>Versions and DOI.</b> Software version <span class="mono">{e(catalog['software_version'] or '—')}</span>. {doi_html} Full methodology, sources and limitations: <a href="{REPO_URL}/blob/main/METHODOLOGY.md">METHODOLOGY.md</a>. Reference formats (APA, BibTeX, RIS): <a href="{REPO_URL}/blob/main/CITING.md">CITING.md</a>.</li>
        <li><b>Suggested citation</b> (replace the version and access date):
          <pre>Butassi, C. J. ({catalog['updated'][:4]}). Permian Analytics open data: {datasets[0]['info']['id']} (version {e(ver or '')}). {BASE_URL}data/{datasets[0]['info']['id']}.csv. Source: U.S. Energy Information Administration, Short-Term Energy Outlook. Accessed [date].</pre></li>
      </ul>
    </div>
  </section>

  <footer>
    <b>Sources:</b> U.S. Energy Information Administration, Short-Term Energy Outlook (via API v2); Secretaría de Energía de la Nación (Argentina), via <a href="https://github.com/chavobutassi/vaca-muerta-analytics">vaca-muerta-analytics</a>. Files generated by <code>open_data.py</code> in the weekly pipeline. Visits are measured with PostHog, without cookies or session recording.
    <div class="sig"><img src="logo-primary-dark.svg" alt="Claudio Butassi"><span class="mono">Claudio Butassi · Energy &amp; Data Analytics · github.com/chavobutassi</span></div>
  </footer>
</main>
</body>
</html>
"""


def render_sitemap(dates: dict) -> str:
    urls = "".join(f"  <url><loc>{BASE_URL}{'' if p == 'index.html' else p}</loc><lastmod>{dates[p]}</lastmod></url>\n"
                   for p in dates)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + urls + "</urlset>\n")


ROBOTS = f"""# Permian Analytics
# Crawlers read robots.txt only at the root of a host. On GitHub Pages this site lives under
# /permian-analytics/, so this file takes effect only if the site is served from the root of its
# own domain. Until then, submit the sitemap below in Google Search Console.
User-agent: *
Allow: /

Sitemap: {BASE_URL}sitemap.xml
"""

MARK_RE = re.compile(r"(<!--OPEN_DATA_SUMMARY-->).*?(<!--/OPEN_DATA_SUMMARY-->)", re.S)


def summary_block(s: dict) -> str:
    e = html.escape
    return (f'<noscript><p class="noscript-summary">Latest EIA STEO data for the Permian Basin '
            f"({e(s['crude_period'])}, {e(s['crude_status'])}): crude oil production {s['crude']} million barrels per day; "
            f"{s['rigs']} active rigs; {s['ducs']} drilled-but-uncompleted wells; WTI {s['wti']} US$ per barrel. "
            f"The interactive charts need JavaScript. The data are available without it on the "
            f'<a href="open-data.html">Open data</a> page (CSV and JSON).</p></noscript>')


# ───────────────────────────── build ─────────────────────────────

def _summary(perm: pd.DataFrame, meta: dict) -> dict:
    act = perm[perm["data_status"] != "forecast"]

    def last(c, d):
        s = act[["period", c, "data_status"]].dropna(subset=[c])
        r = s.iloc[-1]
        return f"{r[c]:,.{d}f}", r["period"], r["data_status"]
    crude, cp, cs = last("crude_oil_prod", 2)
    return {"crude": crude, "crude_period": cp, "crude_status": cs, "rigs": last("active_rigs", 0)[0],
            "ducs": last("ducs", 0)[0], "wti": last("wti", 2)[0], "last_actual": meta.get("ultimo_mes_real") or cp}


def _put(out: dict, dest: Path, data: bytes) -> None:
    out[dest] = data


# ───────────────────────────── well-level production (well_analytics.py) ─────────────────────────────

WELL_LIMITS = [
    "Texas reports production by lease: only oil leases with exactly one well completion are included, and Texas has no water volumes.",
    "Well-level results cover deterministic samples (a hash of the identifier within a cohort of recent oil wells), not every well.",
    "Months not reported are absent and never estimated; months after the last complete reporting month are left out.",
]


def _int(df: pd.DataFrame, cols) -> pd.DataFrame:
    df = df.copy()
    for c in cols:
        df[c] = pd.to_numeric(df[c], errors="coerce").round().astype("Int64")
    return df


def _well_src(w: dict, ids) -> list[dict]:
    return [_env_src(w, i) for i in ids]


def _well_info(w: dict, comp: str, **kw) -> dict:
    return {"updated": _date(w.get("generated_at")), "version": (w.get("fingerprints") or {}).get(comp),
            "page": "well-production.html",
            "frequency": "Rebuilt by the weekly pipeline when a source publishes a new version (GO-TECH monthly; RRC PDQ dump monthly).",
            "spatial": "Permian Basin, New Mexico (Eddy, Lea, Chaves, Roosevelt counties) and Texas (RRC districts 08, 8A, 7C), inside the EIA Permian outline",
            **kw}


def _cut(w: dict) -> str:
    return "; ".join(f"{w[s]['name']} to {w[s]['cutoff']}" for s in ("new_mexico", "texas") if w.get(s))


def dataset_well_monthly(w: dict) -> tuple[pd.DataFrame, dict, list]:
    df = pd.read_csv(PROC / "wells_monthly.csv", dtype={"well_id": str, "month": str})
    df = _int(df, ["oil_bbl", "gas_mcf", "water_bbl", "days"])
    nm, tx = "NM OCD C-115 reports via GO-TECH (NM Tech PRRC)", "Texas RRC Production Data Query dump (lease cycle table)"
    src = f"{nm}; {tx}"
    vars_ = [_var("well_id", "Identifier: NM-<10-digit API> for a New Mexico well; TX-<district>-<lease number> for a Texas single-well oil lease. Joins permian-well-performance.", "id", "Built by this project", kind="key"),
             _var("month", "Production month, YYYY-MM.", "month", src, kind="key"),
             _var("oil_bbl", "Oil produced in the month (Texas: lease oil volume).", "barrels", src),
             _var("gas_mcf", "Gas produced in the month (New Mexico: all completions of the well; Texas: casinghead gas of the lease).", "thousand cubic feet", src),
             _var("water_bbl", "Water produced in the month.", "barrels", nm, "Empty for Texas: the PDQ data carry no water volumes."),
             _var("days", "Days produced in the month, as reported.", "days", nm, "Empty for Texas.")]
    info = _well_info(w, "monthly",
        id="permian-well-production-monthly",
        title="Monthly oil, gas and water of individual Permian wells (New Mexico wells and Texas single-well leases)",
        description=("Monthly production of the wells analysed in the Well production module: a deterministic sample of recent oil "
                     "wells in New Mexico (C-115 reports, with water) and of Texas oil leases holding exactly one well. Months run from "
                     "the first reported production to the last complete reporting month; nothing is filled in."),
        keywords=["Permian Basin", "well production", "decline curve", "New Mexico OCD", "Texas Railroad Commission", "C-115", "oil", "gas", "produced water"],
        sources=_well_src(w, ["gotech", "rrc_pdq"]),
        temporal=f"{df['month'].min()}/{df['month'].max()}",
        methodology=("New Mexico: the monthly history of each sampled well from GO-TECH, completions (pools) summed per well. Texas: lease "
                     "cycle records of the PDQ dump for single-well oil leases. Details: well-production.html and METHODOLOGY.md §6d."),
        limitations=WELL_LIMITS + ["A zero month between reported months is a reported zero (shut-in) or a missing report; the source does not distinguish them."],
        latest=_cut(w))
    return df, info, vars_


def dataset_well_performance(w: dict) -> tuple[pd.DataFrame, dict, list]:
    df = pd.read_csv(PROC / "wells_header.csv", dtype=str)
    df = _int(df, ["months_reported", "months_span", "cum6_oil_bbl", "cum12_oil_bbl", "cum24_oil_bbl", "cum_oil_bbl", "cum_gas_mcf",
                   "cum_water_bbl", "oil_last12_bbl", "proj12_oil_bbl"])
    df = _round(df, ["lat", "lon", "ip_oil_bpd", "gor_last12_scf_bbl", "water_cut_last12_pct", "dca_qi_bpd", "dca_di_month", "dca_b",
                     "dca_r2_log", "dca_holdout_error_pct"])
    df["in_basin"] = df["in_basin"].map({"True": True, "False": False})
    reg, comp = "NM OCD via GO-TECH; Texas RRC PDQ and GIS", "Computed by this project (well_analytics.py)"
    D = [("well_id", "Identifier (see permian-well-production-monthly).", "id", "Built by this project", "", "key"),
         ("state", "NM or TX.", "category", reg, "", "measured"),
         ("record_type", "well (New Mexico) or single-well lease (Texas).", "category", reg, "", "measured"),
         ("api", "API number of the well (10 digits).", "id", reg, "", "measured"),
         ("name", "Well name (NM) or lease name (TX).", "text", reg, "", "measured"),
         ("operator", "Operator name (latest record).", "text", reg, "", "measured"),
         ("operator_id", "OGRID (NM) or RRC operator number (TX).", "id", reg, "", "measured"),
         ("formation", "Formation group from the pool or field name by keyword rules (well_analytics_config.json).", "category", comp, "A regulatory name, not a geological interpretation; 'Not reported' when the name is empty.", "derived"),
         ("pool_field", "Producing pool (NM) or field (TX) name.", "text", reg, "", "measured"),
         ("county", "County.", "text", reg, "", "measured"),
         ("lat", "Latitude of the well (NM: NAD27, estimated by the OCD from the land grid; TX: NAD83 surface location).", "degrees", reg, "Datums differ; horizontal laterals are not represented.", "measured"),
         ("lon", "Longitude (same datums as lat).", "degrees", reg, "", "measured"),
         ("in_basin", "True when the location is inside the EIA Permian outline.", "boolean", comp, "", "derived"),
         ("first_month", "First month with reported production.", "month", comp, "Texas: within the dump (1993 onwards) and for the lease, which can predate a recompletion.", "derived"),
         ("last_month", "Last month used (last complete reporting month or the well's last report).", "month", comp, "", "derived"),
         ("months_reported", "Months with a record from first_month to last_month.", "months", comp, "", "derived"),
         ("months_span", "Calendar months from first_month to last_month, inclusive.", "months", comp, "", "derived"),
         ("ip_oil_bpd", "Initial production: highest calendar-day oil rate in the first 3 months.", "barrels per day", comp, "", "derived"),
         ("cum6_oil_bbl", "Oil in the first 6 calendar months from first_month.", "barrels", comp, "Empty if the well has fewer months.", "derived"),
         ("cum12_oil_bbl", "Oil in the first 12 calendar months.", "barrels", comp, "Empty if the well has fewer months.", "derived"),
         ("cum24_oil_bbl", "Oil in the first 24 calendar months.", "barrels", comp, "Empty if the well has fewer months.", "derived"),
         ("cum_oil_bbl", "Cumulative oil from first_month to last_month.", "barrels", comp, "", "derived"),
         ("cum_gas_mcf", "Cumulative gas.", "thousand cubic feet", comp, "", "derived"),
         ("cum_water_bbl", "Cumulative water.", "barrels", comp, "Empty for Texas.", "derived"),
         ("oil_last12_bbl", "Oil in the last 12 calendar months to last_month.", "barrels", comp, "", "derived"),
         ("gor_last12_scf_bbl", "Gas-oil ratio of the last 12 months: gas × 1,000 ÷ oil.", "standard cubic feet per barrel", comp, "", "derived"),
         ("water_cut_last12_pct", "Water ÷ (oil + water), last 12 months.", "%", comp, "Empty for Texas.", "derived"),
         ("dca_model", "Arps model selected on the training months (lowest AIC): exponential, hyperbolic or harmonic.", "category", comp, "Empty when the well has too few months after its peak.", "derived"),
         ("dca_qi_bpd", "Initial rate of the selected model at the start of the fit (final fit on all months).", "barrels per day", comp, "", "derived"),
         ("dca_di_month", "Nominal initial decline of the selected model.", "per month", comp, "", "derived"),
         ("dca_b", "Arps b exponent (0 exponential, 1 harmonic).", "dimensionless", comp, "Bounded to 2; values above 1 are not physical for boundary-dominated flow.", "derived"),
         ("dca_r2_log", "R² of the log rate, final fit.", "ratio", comp, "", "derived"),
         ("dca_holdout_error_pct", "Selected model fitted without the last 6 months: predicted ÷ reported oil of those months − 1.", "%", comp, "", "derived"),
         ("dca_fit_start", "First month of the fit window (peak month).", "month", comp, "", "derived"),
         ("dca_fit_end", "Last month of the fit window.", "month", comp, "", "derived"),
         ("proj12_oil_bbl", "Oil of the selected model over the 12 months after dca_fit_end.", "barrels", comp, "A projection under unchanged operating conditions; not a forecast or a reserve estimate.", "derived")]
    vars_ = [_var(a, b, c, d, e, kind=f) for a, b, c, d, e, f in D]
    info = _well_info(w, "header",
        id="permian-well-performance",
        title="Permian well performance and Arps decline parameters (New Mexico wells and Texas single-well leases)",
        description=("One row per analysed well: identity, operator, formation group and location, initial production, cumulative "
                     "oil, gas and water, recent gas-oil ratio and water cut, and the parameters of the selected Arps decline curve "
                     "with its error on held-out months."),
        keywords=["Permian Basin", "well performance", "decline curve analysis", "Arps", "initial production", "GOR", "water cut"],
        sources=_well_src(w, ["gotech", "rrc_pdq", "rrc_gis"]),
        temporal=f"{df['first_month'].min()}/{df['last_month'].max()}",
        methodology="Indicators and fits computed from permian-well-production-monthly. Details: well-production.html and METHODOLOGY.md §6d.",
        limitations=WELL_LIMITS + ["Projections are limited to 12 months and assume unchanged operating conditions; no EUR is estimated."],
        latest=_cut(w))
    return df, info, vars_


def dataset_well_dca(w: dict) -> tuple[pd.DataFrame, dict, list]:
    df = pd.read_csv(PROC / "wells_dca.csv", dtype={"well_id": str})
    df = _int(df, ["points", "holdout_months"])
    df = _round(df, ["qi_bpd", "di_month", "b", "r2_log", "aic", "holdout_b", "holdout_r2_log_train", "holdout_error_pct"])
    df["selected"] = df["selected"].astype(str).map({"True": True, "False": False})
    comp = "Computed by this project (well_analytics.py) from permian-well-production-monthly"
    D = [("well_id", "Identifier of the well.", "id", "key"), ("state", "New Mexico or Texas.", "category", "derived"),
         ("model", "exponential, hyperbolic or harmonic.", "category", "key"),
         ("selected", "True for the model chosen on the training months (lowest AIC).", "boolean", "derived"),
         ("fit_start", "First month of the fit (peak calendar-day oil rate within the first 6 months).", "month", "derived"),
         ("fit_end", "Last month of the fit.", "month", "derived"),
         ("train_end", "Last training month of the validation fit (fit_end minus the held-out months).", "month", "derived"),
         ("points", "Months with oil > 0 in the fit window.", "months", "derived"),
         ("qi_bpd", "Initial rate, final fit on all months.", "barrels per day", "derived"),
         ("di_month", "Nominal initial decline, final fit.", "per month", "derived"),
         ("b", "Arps b exponent, final fit.", "dimensionless", "derived"),
         ("r2_log", "R² of the log rate, final fit.", "ratio", "derived"),
         ("aic", "Akaike information criterion of the final fit (log-rate residuals).", "dimensionless", "derived"),
         ("holdout_months", "Months held out for validation.", "months", "derived"),
         ("holdout_b", "b of the validation fit.", "dimensionless", "derived"),
         ("holdout_r2_log_train", "R² of the log rate on the training months.", "ratio", "derived"),
         ("holdout_error_pct", "Predicted ÷ reported oil volume of the held-out months − 1.", "%", "derived")]
    vars_ = [_var(a, b, c, comp, kind=k) for a, b, c, k in D]
    info = _well_info(w, "dca",
        id="permian-well-decline-curves",
        title="Arps decline curve fits and their validation on held-out months, Permian wells",
        description=("For every analysed well with enough history, the three Arps models (exponential, hyperbolic, harmonic) fitted on "
                     "the log of the calendar-day oil rate, with their error when predicting the last 6 reported months."),
        keywords=["Permian Basin", "decline curve analysis", "Arps", "hyperbolic decline", "model validation"],
        sources=_well_src(w, ["gotech", "rrc_pdq"]),
        temporal=f"{df['fit_start'].min()}/{df['fit_end'].max()}",
        methodology="Grid search with closed-form initial rate on log rate; b in [0.01, 2]. Details: well-production.html and METHODOLOGY.md §6d.",
        limitations=WELL_LIMITS + ["Validation covers 6 months only; errors grow with the horizon."],
        latest=_cut(w))
    return df, info, vars_


def build() -> dict:
    meta = _read_json(PROC / "_metadata.json")
    intel = _read_json(PROC / "intelligence.json")
    intl = _read_json(PROC / "international.json") if (PROC / "international.json").exists() else None

    specs = [dataset_permian(meta), dataset_alerts(intel)]
    if intl and intl.get("basins"):
        specs.append(dataset_intl(intl))
    bas = _read_json(PROC / "basins.json") if (PROC / "basins.json").exists() else None
    if bas and bas.get("basins") and (PROC / "basins_monthly.csv").exists():
        specs.append(dataset_basins(bas))
    env = _read_json(PROC / "environment.json") if (PROC / "environment.json").exists() else None
    if env:
        for comp, path, fn in (("seismicity", "env_seismicity_monthly.csv", dataset_env_seismicity),
                               ("flaring", "env_flaring_annual.csv", dataset_env_flaring),
                               ("methane", "env_methane_basins.csv", dataset_env_methane_basins),
                               ("methane", "env_methane_sources.csv", dataset_env_methane_sources)):
            if env.get(comp) and (PROC / path).exists():
                specs.append(fn(env))
    wa = _read_json(PROC / "well_analytics.json") if (PROC / "well_analytics.json").exists() else None
    if wa:
        for path, fn in (("wells_monthly.csv", dataset_well_monthly), ("wells_header.csv", dataset_well_performance),
                         ("wells_dca.csv", dataset_well_dca)):
            if (PROC / path).exists():
                specs.append(fn(wa))

    datasets, dictionary = [], []
    out: dict[Path, bytes] = {}  # everything is built first and written at the end: no partial publish
    for df, info, vars_ in specs:
        documented = [v["variable"] for v in vars_]
        if documented != list(df.columns):
            raise ValueError(f"{info['id']}: columns {list(df.columns)} do not match the dictionary {documented}")
        meta_json = {k: info[k] for k in ("id", "title", "description", "version", "updated", "temporal", "frequency",
                                          "methodology", "limitations", "sources")}
        meta_json["dictionary"] = f"{BASE_URL}open-data.html#dict-{info['id']}"
        files = {}
        for fmt, data in (("csv", _csv_bytes(df)), ("json", _json_bytes(meta_json, df))):
            path = f"data/{info['id']}.{fmt}"
            out[DOCS / path] = data
            files[fmt] = {"path": path, "url": BASE_URL + path, "bytes": len(data), "sha256": _sha(data)}
        datasets.append({"info": info, "vars": vars_, "files": files, "rows": len(df)})
        for v in vars_:
            dictionary.append({"dataset": info["id"], **v, "frequency": info["frequency"], "last_update": info["updated"]})

    updated = max(d["info"]["updated"] for d in datasets if d["info"]["updated"])
    catalog = {
        "name": "Permian Analytics open data",
        "url": BASE_URL + "open-data.html",
        "publisher": AUTHOR["name"],
        "repository": REPO_URL,
        "updated": updated,
        **project_meta(),
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "license_note": "Derived files: CC BY 4.0. Original sources keep their own terms.",
        "datasets": [{**{k: d["info"][k] for k in ("id", "title", "description", "version", "updated", "temporal",
                                                    "spatial", "frequency", "methodology", "limitations", "sources", "keywords")},
                      "rows": d["rows"], "columns": [v["variable"] for v in d["vars"]],
                      "dictionary": f"{BASE_URL}open-data.html#dict-{d['info']['id']}",
                      "page": BASE_URL + d["info"]["page"], "files": d["files"]} for d in datasets],
        "dictionary_files": {"csv": BASE_URL + "data/data-dictionary.csv", "json": BASE_URL + "data/data-dictionary.json"},
    }
    dict_df = pd.DataFrame(dictionary)[["dataset", "variable", "description", "unit", "type", "source", "source_series",
                                        "frequency", "last_update", "limitations"]]
    _put(out, DATA_DIR / "data-dictionary.csv", _csv_bytes(dict_df))
    _put(out, DATA_DIR / "data-dictionary.json", (json.dumps({"updated": updated, "variables": dictionary},
                                                           ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    _put(out, DATA_DIR / "catalog.json", (json.dumps(catalog, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))

    perm = specs[0][0]
    summary = _summary(perm, meta)
    summary["og_version"] = intel.get("data_fingerprint")  # same cache key weekly_report.py writes in the other pages
    _put(out, PAGE, render_page(datasets, catalog, summary).encode("utf-8"))

    wells_date = None
    w = DOCS / "wells_web.js"
    if w.exists():
        m = re.search(r'"generado_en":\s*"(\d{4}-\d{2}-\d{2})', w.read_text(encoding="utf-8")[:400])
        wells_date = m.group(1) if m else None
    dates = {p: updated for p in SITEMAP_PAGES}
    dates["index.html"] = dates["briefing.html"] = max(filter(None, [datasets[0]["info"]["updated"], datasets[1]["info"]["updated"]]))
    dates["wells.html"] = wells_date or updated
    dates["compare.html"] = next((d["info"]["updated"] for d in datasets if d["info"]["id"] == "permian-vs-vaca-muerta-monthly"), updated)
    dates["basins.html"] = next((d["info"]["updated"] for d in datasets if d["info"]["id"] == "us-shale-basins-monthly"), updated)
    dates["environment.html"] = max((d["info"]["updated"] for d in datasets if d["info"]["page"] == "environment.html"), default=updated)
    dates["well-production.html"] = max((d["info"]["updated"] for d in datasets if d["info"]["page"] == "well-production.html"), default=updated)
    dates["diorama.html"] = max(filter(None, [wells_date, dates["index.html"]]))
    reports = {}
    for f in sorted((DOCS / "reports").glob("*-W*.json"), reverse=True):
        r = json.loads(f.read_text(encoding="utf-8"))
        reports[f"reports/{r['id']}.html"] = (r.get("updated_at") or r["published_at"])[:10]
    if reports:
        newest = max(reports.values())
        dates.update({p: newest for p in REPORT_PAGES})
        dates.update(reports)
    _put(out, DOCS / "sitemap.xml", render_sitemap(dates).encode("utf-8"))
    _put(out, DOCS / "robots.txt", ROBOTS.encode("utf-8"))

    block = summary_block(summary)
    for p in SUMMARY_PAGES:
        f = DOCS / p
        if not f.exists():
            continue
        txt = f.read_text(encoding="utf-8")
        new, n = MARK_RE.subn(lambda m: m.group(1) + block + m.group(2), txt)
        if n == 0:
            log.warning("%s has no OPEN_DATA_SUMMARY markers; summary not written", p)
        elif new != txt:
            out[f] = new.encode("utf-8")
    for dest, data in out.items():
        _atomic(dest, data)
    log.info("Open data: %s", ", ".join(f"{d['info']['id']} ({d['rows']} rows)" for d in datasets))
    return catalog


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    build()
    return 0


if __name__ == "__main__":
    sys.exit(main())
