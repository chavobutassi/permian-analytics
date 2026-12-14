"""
Multi-basin analytics — the Permian and four other U.S. shale regions, on one basis.

Basins (EIA STEO regions)
  permian      reference basin: read from data/processed/permian.csv (etl.py); not downloaded again
  bakken, eagle_ford, haynesville, appalachia
               the same EIA STEO regional series, read from the EIA

Source (EIA Short-Term Energy Outlook, one release for all basins)
  1. EIA API v2 (steo/data), through etl._fetch_serie: same retries, schema
     validation, 20-hour cache and key handling as the Permian ETL. Used when
     EIA_API_KEY is set.
  2. EIA bulk file STEO.zip (public, no key). Used when there is no key or the
     API fails. BASINS_BULK_FILE=<path to STEO.zip or STEO.txt> reads a local copy.
  BASINS_SOURCE=api|bulk forces one of them (default: auto).

Outputs
  data/processed/basins_monthly.csv   common monthly structure, one row per basin and month
  data/processed/basins.json          snapshot, rankings, availability, checks, lineage, run record
  data/processed/basins_log.jsonl     one line per run (also failed ones)
  docs/basins.js                      window.PERMIAN_BASINS for docs/basins.html
  docs/basins.html                    static <noscript> summary between BASINS_SUMMARY markers

Rules
  * Same series, same units, same months for every basin; where the EIA does not
    publish a series for a basin, the value stays empty and the reason is listed.
  * Arithmetic only: shares, growth, indices and ratios. No causes, no forecasts
    of our own; EIA forecast months are kept in the CSV with status "forecast"
    and excluded from rankings and charts.
  * All or nothing: if a blocking check fails, the previous output is kept and
    the attempt is logged.

    python basins.py
"""
from __future__ import annotations

import hashlib
import html
import io
import re
import json
import logging
import os
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
import requests

import intelligence

log = logging.getLogger("basins")

CONFIG = Path("basins_config.json")
PERMIAN_CSV = Path("data/processed/permian.csv")
PERMIAN_META = Path("data/processed/_metadata.json")
BULK_CACHE = Path("data/raw/steo_bulk/STEO.zip")
BULK_TTL_HOURS = 20
OUT_CSV = Path("data/processed/basins_monthly.csv")
OUT_JSON = Path("data/processed/basins.json")
OUT_LOG = Path("data/processed/basins_log.jsonl")
OUT_JS = Path("docs/basins.js")
LOG_KEEP = 300

COUNT_UNITS = {"rigs", "wells", "wells per month"}
NON_NEGATIVE = ["oil_mbd", "gas_bcfd", "rigs", "wells_drilled", "wells_completed", "ducs",
                "newwell_oil_kbd", "newwell_oil_per_rig_kbd", "newwell_gas_mmcfd", "newwell_gas_per_rig_mmcfd",
                "tight_oil_mbd", "shale_gas_bcfd"]

# Derived indicators: (name, unit, decimals, description)
DERIVED = [
    ("boe_kbd", "thousand barrels of oil equivalent per day", 1,
     "oil_mbd × 1,000 + gas_bcfd × 1,000 ÷ 6 (6,000 cubic feet of gas = 1 barrel of oil equivalent, an energy convention)."),
    ("gas_share_boe_pct", "%", 1, "Gas share of boe_kbd."),
    ("oil_yoy_pct", "%", 1, "oil_mbd vs the same month a year earlier."),
    ("gas_yoy_pct", "%", 1, "gas_bcfd vs the same month a year earlier."),
    ("boe_yoy_pct", "%", 1, "boe_kbd vs the same month a year earlier."),
    ("oil_index", "index", 1, "oil_mbd indexed to the basin's base-year average (= 100)."),
    ("gas_index", "index", 1, "gas_bcfd indexed to the basin's base-year average (= 100)."),
    ("boe_index", "index", 1, "boe_kbd indexed to the basin's base-year average (= 100)."),
    ("oil_share_us_pct", "%", 2, "oil_mbd ÷ U.S. crude oil production (EIA COPRPUS)."),
    ("gas_share_us_pct", "%", 2, "gas_bcfd ÷ U.S. marketed gas production (EIA NGMPPUS)."),
    ("oil_share_group_pct", "%", 2, "oil_mbd ÷ the sum of the five basins (only months all five report)."),
    ("gas_share_group_pct", "%", 2, "gas_bcfd ÷ the sum of the five basins (only months all five report)."),
    ("wells_drilled_per_rig", "wells per rig per month", 2, "wells_drilled ÷ rigs."),
    ("duc_cover_months", "months", 1, "ducs ÷ the 12-month average of wells_completed: months of completions the DUC inventory would cover at the recent pace."),
    ("net_oil_change_kbd", "thousand barrels per day", 2, "newwell_oil_kbd + existing_oil_change_kbd (EIA one-year trends)."),
    ("net_gas_change_mmcfd", "million cubic feet per day", 1, "newwell_gas_mmcfd + existing_gas_change_mmcfd (EIA one-year trends)."),
]

# Rankings: (id, label, column, unit, decimals, base rule)
RANKINGS = [
    ("boe", "Total output (oil + gas)", "boe_kbd", "k boe/d", 0, None),
    ("oil", "Crude oil production", "oil_mbd", "M b/d", 2, None),
    ("gas", "Marketed gas production", "gas_bcfd", "Bcf/d", 1, None),
    ("rigs", "Active rigs", "rigs", "rigs", 0, None),
    ("completions", "New wells completed", "wells_completed", "wells/month", 0, None),
    ("ducs", "DUC inventory", "ducs", "wells", 0, None),
    ("duc_cover", "DUC cover", "duc_cover_months", "months", 1, None),
    ("boe_yoy", "Total output, year on year", "boe_yoy_pct", "%", 1, None),
    ("oil_yoy", "Oil, year on year", "oil_yoy_pct", "%", 1, "oil"),
    ("gas_yoy", "Gas, year on year", "gas_yoy_pct", "%", 1, "gas"),
    ("boe_index", "Total output vs base year", "boe_index", "index", 0, None),
    ("oil_per_rig", "New-well oil per rig", "newwell_oil_per_rig_kbd", "k b/d per rig", 3, "oil"),
    ("gas_per_rig", "New-well gas per rig", "newwell_gas_per_rig_mmcfd", "MMcf/d per rig", 2, "gas"),
]

CAVEATS = [
    "The five regions are EIA STEO regions (groups of counties defined by the EIA), not geological basin outlines. Their production does not add up to the U.S. total: other regions, the Gulf of America and Alaska are outside them.",
    "Basins differ in what they produce: Haynesville and Appalachia are mostly gas, the Bakken and Permian mostly oil. Totals in barrels of oil equivalent use 6,000 cubic feet per barrel, an energy convention that says nothing about value.",
    "Wells drilled, wells completed, DUCs and the new-well and existing-well series are EIA estimates, not counts reported by operators.",
    "New-well and existing-well series are one-year trends published by the EIA; per-rig values divide whole-region new-well output by rigs and are not the output of individual wells.",
    "Formation series (tight oil, shale gas) cover formations, not regions, and dry gas, not marketed gas. They exist only where the EIA publishes them and are not used in rankings.",
    "The latest 3 actual months are flagged as estimates (a project convention); months after the last month with rig data are EIA forecasts and are not ranked or charted.",
]

GUARDRAILS = [
    "Every value comes from an EIA STEO series named in the lineage table; nothing is filled in or modelled.",
    "A basin without a series shows an empty value and the reason, never a zero.",
    "Rankings use one common month for all basins; growth and per-rig rankings need a minimum production base, stated next to each one.",
    "Descriptions and arithmetic only: no causes, no forecasts of our own.",
]


class SourceError(Exception):
    """The EIA source could not be read."""


class InputError(Exception):
    """An input failed a blocking check."""


# ───────────────────────────── helpers ─────────────────────────────

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_config(path: Path = CONFIG) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _atomic_write(dest: Path, text: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, dest)


def _read_json(p: Path) -> Optional[dict]:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _f(v, d: int = 2) -> Optional[float]:
    if v is None or pd.isna(v) or not np.isfinite(float(v)):
        return None
    r = round(float(v), d)
    return int(r) if d == 0 else r


def source_unit(unit: str) -> Optional[str]:
    """Unit as the EIA reports it: counts have none, per-rig series omit 'per rig'."""
    if unit in COUNT_UNITS:
        return None
    return unit.replace(" per rig", "")


def series_map(cfg: dict) -> dict:
    """{series_id: (basin, column)} for everything read from the EIA (all basins but the reference)."""
    out = {}
    ref = cfg["reference"]
    for b, bc in cfg["basins"].items():
        if b == ref:
            continue
        for col, ic in cfg["indicators"].items():
            out[ic["prefix"] + bc["code"]] = (b, col)
        for col, fc in cfg["formation_indicators"].items():
            sid = fc["series"].get(b)
            if sid:
                out[sid] = (b, col)
    out[cfg["totals"]["us_gas_bcfd"]["series"]] = ("_us", "us_gas_bcfd")
    # The reference basin's crude series, read only to check that every basin comes from the same STEO release.
    out[cfg["indicators"]["oil_mbd"]["prefix"] + cfg["basins"][ref]["code"]] = ("_release", "oil_mbd")
    return out


def expected_unit(cfg: dict, col: str) -> Optional[str]:
    if col in cfg["indicators"]:
        return source_unit(cfg["indicators"][col]["unit"])
    if col in cfg["formation_indicators"]:
        return cfg["formation_indicators"][col]["unit"]
    if col == "us_gas_bcfd":
        return cfg["totals"]["us_gas_bcfd"]["unit"]
    raise KeyError(col)


# ───────────────────────────── extract ─────────────────────────────

class _Collector:
    """Stands in for etl.Corrida: collects what etl._fetch_serie reports per series."""

    def __init__(self) -> None:
        self.series: dict = {}

    def serie(self, sid: str, **info) -> None:
        self.series.setdefault(sid, {}).update(info)


def fetch_api(sids: list[str]) -> dict:
    import etl  # deferred: only needed on this path
    col = _Collector()
    out = {}
    for sid in sids:
        try:
            df = etl._fetch_serie(sid, "value", col)
        except (etl.EIAError, etl.EsquemaError) as e:
            raise SourceError(f"EIA API: {e}") from e
        info = col.series.get(sid, {})
        out[sid] = {"data": df, "unit": info.get("unit"),
                    "description": info.get("description"), "origin": info.get("source", "api")}
    return {"series": out, "origin": "api", "location": "https://api.eia.gov/v2/steo/data/",
            "release_updated": None, "fetched_at": _now()}


def _bulk_bytes(cfg: dict) -> tuple[bytes, str]:
    local = os.getenv("BASINS_BULK_FILE")
    if local:
        p = Path(local)
        if not p.exists():
            raise SourceError(f"BASINS_BULK_FILE not found: {local}")
        return p.read_bytes(), f"{cfg['source']['bulk']} (local copy: {p.name})"
    fresh = BULK_CACHE.exists() and (time.time() - BULK_CACHE.stat().st_mtime) < BULK_TTL_HOURS * 3600
    force = os.getenv("ETL_FORCE_REFRESH", "").lower() in ("1", "true", "yes")
    if fresh and not force:
        return BULK_CACHE.read_bytes(), cfg["source"]["bulk"] + " (cache)"
    last = None
    for attempt in range(1, 4):
        try:
            r = requests.get(cfg["source"]["bulk"], timeout=(20, 180),
                             headers={"User-Agent": "permian-analytics-pipeline"})
            if r.status_code == 200 and r.content[:2] == b"PK":
                BULK_CACHE.parent.mkdir(parents=True, exist_ok=True)
                BULK_CACHE.write_bytes(r.content)
                return r.content, cfg["source"]["bulk"]
            last = f"HTTP {r.status_code}" if r.status_code != 200 else "not a zip file"
        except requests.RequestException as e:
            last = type(e).__name__
        if attempt < 3:
            time.sleep(5 * 2 ** (attempt - 1))
    raise SourceError(f"EIA bulk STEO.zip: {last} after 3 attempts")


def parse_bulk(raw: bytes, sids: list[str], start: str) -> dict:
    """Reads the STEO bulk file (zip or JSON lines) and returns the wanted monthly series."""
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".txt")]
            if not names:
                raise SourceError("STEO.zip has no .txt file")
            text = z.read(names[0]).decode("utf-8")
    else:
        text = raw.decode("utf-8")
    want = {f"STEO.{s}.M": s for s in sids}
    out, updated = {}, []
    for line in text.splitlines():
        if '"series_id"' not in line or not any(k in line for k in ('.M"',)):
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        sid = want.get(d.get("series_id"))
        if not sid:
            continue
        rows = [(str(p), v) for p, v in (d.get("data") or [])]
        bad = [p for p, _ in rows if not (len(p) == 6 and p.isdigit())]
        if bad:
            raise InputError(f"{sid}: non-monthly periods in the bulk file, e.g. {bad[0]!r}")
        df = pd.DataFrame(rows, columns=["period", "value"])
        df["period"] = df["period"].str[:4] + "-" + df["period"].str[4:]
        if df["period"].duplicated().any():
            raise InputError(f"{sid}: duplicated months in the bulk file")
        df["value"] = pd.to_numeric(df["value"], errors="coerce")
        df = df[df["period"] >= start].sort_values("period").reset_index(drop=True)
        out[sid] = {"data": df, "unit": d.get("units"), "description": d.get("name"), "origin": "bulk"}
        if d.get("last_updated"):
            updated.append(d["last_updated"])
    return {"series": out, "release_updated": max(updated) if updated else None}


def fetch_bulk(cfg: dict, sids: list[str]) -> dict:
    raw, where = _bulk_bytes(cfg)
    res = parse_bulk(raw, sids, cfg["window"]["from"])
    res.update(origin="bulk", location=where, fetched_at=_now())
    return res


def fetch(cfg: dict, sids: list[str]) -> dict:
    mode = (os.getenv("BASINS_SOURCE") or "auto").lower()
    if mode == "api" or (mode == "auto" and os.getenv("EIA_API_KEY")):
        try:
            return fetch_api(sids)
        except SourceError as e:
            if mode == "api":
                raise
            log.warning("EIA API failed (%s); reading the EIA bulk file instead", e)
            res = fetch_bulk(cfg, sids)
            res["api_error"] = str(e)
            return res
    return fetch_bulk(cfg, sids)


# ───────────────────────────── transform ─────────────────────────────

def _check(checks: list, name: str, ok: bool, detail: str, level: str = "fail") -> None:
    checks.append({"check": name, "status": "pass" if ok else level, "detail": detail})


def permian_frame(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """The reference basin in the common structure, from permian.csv."""
    d = df.copy()
    d.index = pd.PeriodIndex(pd.to_datetime(d["period"]), freq="M")
    out = pd.DataFrame(index=d.index)
    for col, ic in cfg["indicators"].items():
        out[col] = pd.to_numeric(d[ic["permian_col"]], errors="coerce")
    for col, fc in cfg["formation_indicators"].items():
        out[col] = pd.to_numeric(d[fc["permian_col"]], errors="coerce")
    out["status"] = d["data_status"].values
    return out


def assemble(permian_df: pd.DataFrame, src: dict, cfg: dict, checks: list) -> tuple[dict, pd.Series, pd.Series, dict]:
    """Returns ({basin: frame}, us_oil, us_gas, lineage) on the common monthly index."""
    smap = series_map(cfg)
    ser = src["series"]
    start = pd.Period(cfg["window"]["from"], "M")

    missing = [s for s in smap if s not in ser or ser[s]["data"]["value"].notna().sum() == 0]
    _check(checks, "series_present", not missing,
           f"{len(smap) - len(missing)}/{len(smap)} EIA series returned with data" + (f"; missing: {', '.join(missing)}" if missing else ""))
    if missing:
        raise InputError("EIA series missing: " + ", ".join(missing))

    bad_units = []
    for sid, (b, col) in smap.items():
        exp, got = expected_unit(cfg, col), ser[sid]["unit"]
        if (exp or None) != (got or None):
            bad_units.append(f"{sid}: expected {exp!r}, got {got!r}")
    _check(checks, "units", not bad_units,
           "every series in its expected unit" if not bad_units else "; ".join(bad_units))
    if bad_units:
        raise InputError("unexpected units: " + "; ".join(bad_units))

    P = permian_frame(permian_df, cfg)
    P = P[P.index >= start]
    idx = P.index
    for sid, (b, col) in smap.items():
        s = ser[sid]["data"]
        pi = pd.PeriodIndex(s["period"], freq="M")
        idx = idx.union(pi[pi >= start])
    idx = pd.period_range(idx.min(), idx.max(), freq="M")

    frames = {cfg["reference"]: P.reindex(idx)}
    for b in cfg["basins"]:
        if b != cfg["reference"]:
            frames[b] = pd.DataFrame(index=idx, columns=list(cfg["indicators"]) + list(cfg["formation_indicators"]), dtype=float)
    extra = {}
    for sid, (b, col) in smap.items():
        s = ser[sid]["data"]
        v = pd.Series(s["value"].values, index=pd.PeriodIndex(s["period"], freq="M")).reindex(idx)
        if b.startswith("_"):
            extra[b] = v
        else:
            frames[b][col] = v.astype(float)

    us_oil = pd.Series(pd.to_numeric(permian_df[cfg["totals"]["us_oil_mbd"]["permian_col"]], errors="coerce").values,
                       index=pd.PeriodIndex(pd.to_datetime(permian_df["period"]), freq="M")).reindex(idx)
    us_gas = extra["_us"]

    # Reference basin from permian.csv vs the same series in this source: one STEO release?
    ref_src = extra["_release"]
    both = pd.concat([frames[cfg["reference"]]["oil_mbd"], ref_src], axis=1).dropna()
    diff = float((both.iloc[:, 0] - both.iloc[:, 1]).abs().max()) if len(both) else float("nan")
    tol = cfg["checks"]["release_tolerance"]
    same = bool(len(both)) and diff <= tol
    _check(checks, "same_steo_release", same,
           f"Permian crude in permian.csv and in this source differ by at most {diff:.4f} M b/d over {len(both)} months"
           + ("" if same else f" (tolerance {tol}): the Permian ETL and this module read different STEO releases; "
              "the next weekly run aligns them"), level="warn")

    lineage = {}
    for b, bc in cfg["basins"].items():
        rows = {}
        for col, ic in cfg["indicators"].items():
            sid = ic["prefix"] + bc["code"]
            rows[col] = {"series": sid, "via": "permian.csv (etl.py)" if b == cfg["reference"] else src["origin"],
                         "description": None if b == cfg["reference"] else ser[sid]["description"]}
        for col, fc in cfg["formation_indicators"].items():
            sid = fc["series"].get(b)
            rows[col] = {"series": sid, "via": None if not sid else ("permian.csv (etl.py)" if b == cfg["reference"] else src["origin"]),
                         "description": None if not sid or b == cfg["reference"] else ser[sid]["description"],
                         "why_missing": None if sid else fc["why_missing"].get(b)}
        lineage[b] = rows
    return frames, us_oil, us_gas, lineage


def assign_status(frames: dict, cfg: dict) -> dict:
    """forecast after the last month with rigs; estimate = the latest N actual months; actual before."""
    n = cfg["window"]["estimate_months"]
    out = {}
    for b, f in frames.items():
        f = f.copy()
        last = f["rigs"].last_valid_index()
        st = pd.Series("actual", index=f.index, dtype=object)
        if last is None:
            st[:] = None
        else:
            st[f.index > last] = "forecast"
            actual_idx = f.index[f.index <= last]
            st[actual_idx[-n:]] = "estimate"
        if b == cfg["reference"] and "status" in f:
            ref = f["status"]
            # permian.csv already carries the ETL's flag; it must agree with the same rule.
            mism = (ref.notna() & (ref != st)).sum()
            if mism:
                raise InputError(f"permian.csv data_status disagrees with the status rule in {int(mism)} months")
        f["status"] = st
        out[b] = f
    return out


def derive(frames: dict, us_oil: pd.Series, us_gas: pd.Series, cfg: dict) -> dict:
    by = cfg["window"]["index_base_year"]
    mcf = cfg["conversion"]["mcf_per_boe"]
    oil_all = pd.concat({b: f["oil_mbd"] for b, f in frames.items()}, axis=1)
    gas_all = pd.concat({b: f["gas_bcfd"] for b, f in frames.items()}, axis=1)
    oil_sum = oil_all.sum(axis=1, min_count=len(frames)).where(oil_all.notna().all(axis=1))
    gas_sum = gas_all.sum(axis=1, min_count=len(frames)).where(gas_all.notna().all(axis=1))
    out = {}
    for b, f in frames.items():
        f = f.copy()
        f["boe_kbd"] = f["oil_mbd"] * 1000 + f["gas_bcfd"] * 1000 / mcf
        f["gas_share_boe_pct"] = (f["gas_bcfd"] * 1000 / mcf) / f["boe_kbd"] * 100
        for c, base in (("oil", "oil_mbd"), ("gas", "gas_bcfd"), ("boe", "boe_kbd")):
            prev = f[base].shift(12)
            f[f"{c}_yoy_pct"] = (f[base] / prev - 1) * 100
            yr = f.loc[f.index.year == by, base]
            base_avg = yr.mean() if yr.notna().sum() == 12 else np.nan
            f[f"{c}_index"] = f[base] / base_avg * 100 if base_avg and np.isfinite(base_avg) else np.nan
        f["oil_share_us_pct"] = f["oil_mbd"] / us_oil * 100
        f["gas_share_us_pct"] = f["gas_bcfd"] / us_gas * 100
        f["oil_share_group_pct"] = f["oil_mbd"] / oil_sum * 100
        f["gas_share_group_pct"] = f["gas_bcfd"] / gas_sum * 100
        f["wells_drilled_per_rig"] = f["wells_drilled"] / f["rigs"].where(f["rigs"] > 0)
        avg12 = f["wells_completed"].rolling(12, min_periods=12).mean()
        f["duc_cover_months"] = f["ducs"] / avg12.where(avg12 > 0)
        f["net_oil_change_kbd"] = f["newwell_oil_kbd"] + f["existing_oil_change_kbd"]
        f["net_gas_change_mmcfd"] = f["newwell_gas_mmcfd"] + f["existing_gas_change_mmcfd"]
        out[b] = f.replace([np.inf, -np.inf], np.nan)
    return out


def quality_checks(frames: dict, us_oil: pd.Series, us_gas: pd.Series, cfg: dict, checks: list) -> None:
    neg = []
    for b, f in frames.items():
        for c in NON_NEGATIVE:
            if c in f and (f[c] < 0).any():
                neg.append(f"{b}.{c} ({int((f[c] < 0).sum())} months)")
    _check(checks, "non_negative", not neg, "production, rigs, wells and DUCs are never negative" if not neg else "; ".join(neg))

    gaps = []
    for b, f in frames.items():
        for c in list(cfg["indicators"]) + list(cfg["formation_indicators"]):
            s = f[c]
            first, last = s.first_valid_index(), s.last_valid_index()
            if first is None:
                continue
            inner = int(s.loc[first:last].isna().sum())
            if inner:
                gaps.append(f"{b}.{c}: {inner} empty month(s) between {first} and {last}")
    _check(checks, "continuity", not gaps, "no empty months inside any series" if not gaps else "; ".join(gaps[:8]), level="warn")

    tol = 1 + cfg["checks"]["us_total_tolerance_pct"] / 100
    over = []
    for col, tot, lab in (("oil_mbd", us_oil, "oil"), ("gas_bcfd", us_gas, "gas")):
        s = pd.concat({b: f[col] for b, f in frames.items()}, axis=1).sum(axis=1, min_count=len(frames))
        hist = frames[cfg["reference"]]["status"] != "forecast"
        bad = (s > tot * tol) & hist & tot.notna()
        if bad.any():
            over.append(f"{lab}: five-basin sum above the U.S. total in {int(bad.sum())} months (first {bad[bad].index[0]})")
    _check(checks, "below_us_total", not over,
           "the five basins add up to less than the U.S. total in every month" if not over else "; ".join(over))

    lasts = {b: f["rigs"].last_valid_index() for b, f in frames.items()}
    same = len({str(v) for v in lasts.values()}) == 1
    _check(checks, "same_last_actual_month", same,
           f"all basins report through {next(iter(lasts.values()))}" if same else
           "last month with data: " + ", ".join(f"{b} {v}" for b, v in lasts.items()), level="warn")

    start = pd.Period(cfg["window"]["from"], "M")
    late = [f"{b}.{c} starts {f[c].first_valid_index()}" for b, f in frames.items() for c in cfg["indicators"]
            if f[c].first_valid_index() is not None and f[c].first_valid_index() > start]
    _check(checks, "window_coverage", not late, f"every regional series starts at {start}" if not late else "; ".join(late), level="warn")

    jp = cfg["checks"]["jump_pct"] / 100
    jumps = []
    mins = {"oil_mbd": cfg["ranking"]["min_oil_mbd_for_oil_metrics"], "gas_bcfd": cfg["ranking"]["min_gas_bcfd_for_gas_metrics"]}
    for b, f in frames.items():
        hist = f[f["status"] != "forecast"]
        for c, floor in mins.items():
            prev = hist[c].shift(1)
            ch = (hist[c] / prev - 1).abs()
            bad = ch[(ch > jp) & (prev >= floor)]
            jumps += [f"{b}.{c} {p}: {ch[p]*100:+.0f}% m/m" for p in bad.index]
    _check(checks, "plausible_monthly_changes", not jumps,
           f"no month-on-month change above {cfg['checks']['jump_pct']}% in oil or gas" if not jumps else "; ".join(jumps[:8]), level="warn")


# ───────────────────────────── build ─────────────────────────────

def ranking_month(frames: dict) -> pd.Period:
    """Latest month that is not a forecast for every basin."""
    return min(f.index[f["status"].isin(["actual", "estimate"])].max() for f in frames.values())


def _rank(frames: dict, cfg: dict, col: str, rule: Optional[str], month: pd.Period) -> tuple[list, list]:
    mins = {"oil": ("oil_mbd", cfg["ranking"]["min_oil_mbd_for_oil_metrics"], "M b/d of crude oil"),
            "gas": ("gas_bcfd", cfg["ranking"]["min_gas_bcfd_for_gas_metrics"], "Bcf/d of marketed gas")}
    vals, excluded = [], []
    for b, f in frames.items():
        v = f.at[month, col] if month in f.index else np.nan
        if rule:
            bc, floor, what = mins[rule]
            base = f.at[month, bc]
            if pd.isna(base):
                excluded.append({"basin": b, "reason": "no value in the source for this month"})
                continue
            if base < floor:
                excluded.append({"basin": b, "reason": f"below the minimum base ({floor:g} {what})"})
                continue
        if pd.isna(v):
            excluded.append({"basin": b, "reason": "no value in the source for this month"})
            continue
        vals.append((b, float(v)))
    vals.sort(key=lambda t: -t[1])
    return vals, excluded


def rankings(frames: dict, cfg: dict, month: pd.Period) -> list[dict]:
    out = []
    prev_month = month - 12
    for rid, label, col, unit, d, rule in RANKINGS:
        vals, excluded = _rank(frames, cfg, col, rule, month)
        pv, _ = _rank(frames, cfg, col, rule, prev_month)
        prev_rank = {b: i + 1 for i, (b, _) in enumerate(pv)}
        out.append({
            "id": rid, "label": label, "column": col, "unit": unit, "decimals": d, "period": str(month),
            "status": frames[cfg["reference"]].at[month, "status"],
            "rule": None if not rule else (f"Basins with at least {cfg['ranking']['min_oil_mbd_for_oil_metrics']:g} M b/d of crude oil"
                                           if rule == "oil" else f"Basins with at least {cfg['ranking']['min_gas_bcfd_for_gas_metrics']:g} Bcf/d of marketed gas"),
            "entries": [{"basin": b, "rank": i + 1, "value": _f(v, max(d, 2)), "rank_year_earlier": prev_rank.get(b)}
                        for i, (b, v) in enumerate(vals)],
            "excluded": excluded,
            "year_earlier": str(prev_month),
        })
    return out


def availability(frames: dict, lineage: dict, cfg: dict) -> dict:
    out = {}
    for b, f in frames.items():
        hist = f[f["status"] != "forecast"]
        row = {}
        for c in list(cfg["indicators"]) + list(cfg["formation_indicators"]):
            s, sh = f[c], hist[c]
            lin = lineage[b][c]
            if sh.first_valid_index() is None:
                row[c] = {"series": lin["series"], "available": False, "why_missing": lin.get("why_missing")}
                continue
            row[c] = {"series": lin["series"], "available": True,
                      "first": str(sh.first_valid_index()), "last_actual": str(sh.last_valid_index()),
                      "months": int(sh.notna().sum()),
                      "forecast_to": str(s.last_valid_index()) if s.last_valid_index() > sh.last_valid_index() else None}
        out[b] = row
    return out


SERIES_COLS = ["oil_mbd", "gas_bcfd", "boe_kbd", "gas_share_boe_pct", "rigs", "wells_drilled", "wells_completed", "ducs",
               "duc_cover_months", "wells_drilled_per_rig", "newwell_oil_per_rig_kbd", "newwell_gas_per_rig_mmcfd",
               "net_oil_change_kbd", "net_gas_change_mmcfd", "oil_index", "gas_index", "boe_index",
               "oil_yoy_pct", "gas_yoy_pct", "boe_yoy_pct", "oil_share_us_pct", "gas_share_us_pct",
               "tight_oil_mbd", "shale_gas_bcfd"]


def _decimals(cfg: dict) -> dict:
    d = {c: ic["decimals"] for c, ic in cfg["indicators"].items()}
    d.update({c: fc["decimals"] for c, fc in cfg["formation_indicators"].items()})
    d.update({n: dd for n, _, dd, _ in DERIVED})
    return d


def _series_payload(f: pd.DataFrame, dec: dict) -> dict:
    h = f[f["status"].isin(["actual", "estimate"])]
    out = {"period": [str(p) for p in h.index], "status": list(h["status"])}
    for c in SERIES_COLS:
        out[c] = [_f(v, dec.get(c, 2)) for v in h[c]]
    return out


def monthly_table(frames: dict, cfg: dict) -> pd.DataFrame:
    cols = list(cfg["indicators"]) + list(cfg["formation_indicators"]) + [n for n, *_ in DERIVED]
    rows = []
    for b, f in frames.items():
        t = f[["status"] + cols].copy()
        t.insert(0, "basin", b)
        t.insert(0, "period", [str(p) for p in f.index])
        rows.append(t[t["status"].notna()])
    df = pd.concat(rows, ignore_index=True).sort_values(["period", "basin"], kind="stable").reset_index(drop=True)
    dec = _decimals(cfg)
    for c in cols:
        df[c] = df[c].astype(float).round(9).round(dec.get(c, 4))
    return df


def fingerprint(table: pd.DataFrame) -> str:
    return hashlib.sha256(table.to_csv(index=False, na_rep="").encode("utf-8")).hexdigest()[:16]


def build(permian_df: pd.DataFrame, src: dict, cfg: dict) -> tuple[dict, pd.DataFrame, list]:
    checks: list = []
    frames, us_oil, us_gas, lineage = assemble(permian_df, src, cfg, checks)
    frames = assign_status(frames, cfg)
    frames = derive(frames, us_oil, us_gas, cfg)
    quality_checks(frames, us_oil, us_gas, cfg, checks)
    month = ranking_month(frames)
    dec = _decimals(cfg)
    ref = cfg["reference"]

    def span(f, status):
        s = f.index[f["status"] == status]
        return [str(s.min()), str(s.max())] if len(s) else None

    basins = {}
    for b, bc in cfg["basins"].items():
        f = frames[b]
        snap = {c: _f(f.at[month, c], max(dec.get(c, 2), 2)) for c in SERIES_COLS + ["oil_share_group_pct", "gas_share_group_pct"]}
        basins[b] = {**{k: bc[k] for k in ("label", "code", "color", "location", "plays", "note")},
                     "reference": b == ref, "estimate": span(f, "estimate"), "forecast": span(f, "forecast"),
                     "snapshot": snap, "series": _series_payload(f, dec), "lineage": lineage[b]}
    us_hist = frames[ref]["status"].isin(["actual", "estimate"])
    payload = {
        "basins": basins,
        "order": list(cfg["basins"]),
        "ranking_month": str(month),
        "ranking_status": frames[ref].at[month, "status"],
        "rankings": rankings(frames, cfg, month),
        "availability": availability(frames, lineage, cfg),
        "us_totals": {"period": [str(p) for p in us_oil.index[us_hist]],
                      "us_oil_mbd": [_f(v, 4) for v in us_oil[us_hist]],
                      "us_gas_bcfd": [_f(v, 3) for v in us_gas[us_hist]],
                      "series": {"us_oil_mbd": cfg["totals"]["us_oil_mbd"]["series"], "us_gas_bcfd": cfg["totals"]["us_gas_bcfd"]["series"]}},
        "indicators": {c: {k: ic[k] for k in ("label", "unit", "short", "group", "definition", "prefix")} for c, ic in cfg["indicators"].items()},
        "formation_indicators": {c: {k: fc[k] for k in ("label", "unit", "short", "definition")} for c, fc in cfg["formation_indicators"].items()},
        "derived": [{"name": n, "unit": u, "description": d} for n, u, _, d in DERIVED],
        "caveats": CAVEATS,
        "guardrails": GUARDRAILS,
        "config": {k: cfg[k] for k in ("window", "conversion", "ranking", "checks", "source")},
    }
    return payload, monthly_table(frames, cfg), checks


PAGE = Path("docs/basins.html")
SUMMARY_RE = re.compile(r"(<!--BASINS_SUMMARY-->).*?(<!--/BASINS_SUMMARY-->)", re.S)


SUMMARY_FIELDS = (("oil_mbd", ".2f", "million b/d of crude oil", "crude oil"),
                  ("gas_bcfd", ".1f", "Bcf/d of marketed gas", "marketed gas"),
                  ("rigs", ".0f", "rigs", "rigs"))


def summary_html(payload: dict) -> str:
    """Static text for readers and crawlers without JavaScript."""
    parts = []
    for b in payload["order"]:
        s = payload["basins"][b]["snapshot"]
        vals = [f"{s[c]:{fmt}} {unit}" if s[c] is not None else f"{what} not reported"
                for c, fmt, unit, what in SUMMARY_FIELDS]
        parts.append(f"{payload['basins'][b]['label']} " + ", ".join(vals))
    st = " (estimate)" if payload["ranking_status"] == "estimate" else ""
    return ('<noscript><p class="noscript-summary">' + html.escape(
        f"EIA Short-Term Energy Outlook regional data, {payload['ranking_month']}{st}: " + "; ".join(parts) + ".")
        + ' The interactive charts need JavaScript. The monthly data for the five basins are on the '
        '<a href="open-data.html#us-shale-basins-monthly">Open data</a> page (CSV and JSON).</p></noscript>')


def _write_summary(payload: dict) -> None:
    if not PAGE.exists():
        return
    txt = PAGE.read_text(encoding="utf-8")
    new, n = SUMMARY_RE.subn(lambda m: m.group(1) + summary_html(payload) + m.group(2), txt)
    if n == 0:
        log.warning("%s has no BASINS_SUMMARY markers; summary not written", PAGE)
    elif new != txt:
        _atomic_write(PAGE, new)


def _log_run(entry: dict) -> None:
    OUT_LOG.parent.mkdir(parents=True, exist_ok=True)
    lines = OUT_LOG.read_text(encoding="utf-8").splitlines() if OUT_LOG.exists() else []
    lines.append(json.dumps(entry, ensure_ascii=False))
    _atomic_write(OUT_LOG, "\n".join(lines[-LOG_KEEP:]) + "\n")


def _write_js(payload: dict) -> None:
    _atomic_write(OUT_JS, "window.PERMIAN_BASINS = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n")


def run(cfg: Optional[dict] = None) -> dict:
    """Builds and writes the multi-basin module. Returns the run record."""
    cfg = cfg or load_config()
    started = _now()
    prev = _read_json(OUT_JSON)
    record = {"stage": "basins", "started_at": started, "outcome": None, "reason": None}

    def keep_previous(reason: str, checks=None) -> dict:
        record.update(outcome="kept_previous" if prev else "failed", reason=reason, finished_at=_now())
        if prev:
            prev["last_attempt"] = {"at": started, "outcome": record["outcome"], "reason": reason, "checks": checks}
            _atomic_write(OUT_JSON, json.dumps(prev, ensure_ascii=False, indent=1))
            _write_js(prev)
        _log_run(record)
        log.warning("Multi-basin module not updated: %s", reason)
        return record

    try:
        permian_df = pd.read_csv(PERMIAN_CSV)
    except OSError as e:
        return keep_previous(f"Permian data unavailable: {e}")
    meta = _read_json(PERMIAN_META) or {}
    lin = {l.get("column"): l.get("eia_series") for l in meta.get("linaje", [])}
    code = cfg["basins"][cfg["reference"]]["code"]
    wrong = [f"{ic['permian_col']}={lin.get(ic['permian_col'])}" for ic in cfg["indicators"].values()
             if lin and lin.get(ic["permian_col"]) != ic["prefix"] + code]
    wrong += [f"{fc['permian_col']}={lin.get(fc['permian_col'])}" for fc in cfg["formation_indicators"].values()
              if lin and lin.get(fc["permian_col"]) != fc["series"][cfg["reference"]]]
    if wrong:
        return keep_previous("permian.csv columns do not match the expected EIA series: " + ", ".join(wrong))

    sids = sorted(series_map(cfg))
    try:
        src = fetch(cfg, sids)
    except SourceError as e:
        return keep_previous(f"EIA source unavailable: {e}")
    try:
        payload, table, checks = build(permian_df, src, cfg)
    except InputError as e:
        return keep_previous(str(e))
    failed = [c for c in checks if c["status"] == "fail"]
    if failed:
        return keep_previous("input failed checks: " + ", ".join(c["check"] for c in failed), checks)

    fps = {"permian": intelligence.fingerprint(permian_df), "basins": fingerprint(table)}
    unchanged = prev and prev.get("fingerprints") == fps
    status = "warn" if any(c["status"] == "warn" for c in checks) else "pass"
    payload.update({
        "module": "basins",
        "version": 1,
        "generated_at": prev["generated_at"] if unchanged else _now(),
        "fingerprints": fps,
        "source": {"origin": src["origin"], "location": src["location"],
                   "release_updated": src.get("release_updated"),
                   "fetched_at": prev["source"]["fetched_at"] if unchanged and prev.get("source") else src["fetched_at"],
                   "api_error": src.get("api_error"), "series": len(sids)},
        "checks": checks,
        "checks_status": status,
        "last_attempt": {"at": prev["last_attempt"]["at"] if unchanged and prev.get("last_attempt") else started,
                         "outcome": "published", "reason": f"checks {status}"},
    })
    _atomic_write(OUT_CSV, table.to_csv(index=False, na_rep=""))
    _atomic_write(OUT_JSON, json.dumps(payload, ensure_ascii=False, indent=1))
    _write_js(payload)
    _write_summary(payload)
    record.update(outcome="published" if not unchanged else "unchanged", reason=f"checks {status}; source: {src['origin']}",
                  fingerprints=fps, finished_at=_now())
    _log_run(record)
    log.info("Multi-basin module %s (ranking month %s, source %s, checks %s)",
             record["outcome"], payload["ranking_month"], src["origin"], status)
    return record


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    rec = run()
    # 0 = published, unchanged or previous output kept; 1 = nothing to publish at all.
    return 0 if rec["outcome"] in ("published", "unchanged", "kept_previous") else 1


if __name__ == "__main__":
    sys.exit(main())
