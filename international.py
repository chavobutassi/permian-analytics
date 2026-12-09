"""
International comparison — Permian (EIA STEO) vs Vaca Muerta (Argentina).

Connects the two portfolio projects on a common, documented basis:

  Permian       data/processed/permian.csv (this repo's ETL, EIA STEO)
  Vaca Muerta   CSVs published by chavobutassi/vaca-muerta-analytics
                (Secretaría de Energía, well-level production, Capítulo IV)

Outputs
  data/processed/international_monthly.csv   normalized monthly series, both basins (lineage)
  data/processed/international.json          comparison, findings, checks, run record
  data/processed/international_log.jsonl     one line per run (also failed ones)
  docs/international.js                      window.PERMIAN_INTL for docs/compare.html

Rules (same as the Energy Intelligence module)
  * Every finding carries the indicators and periods behind it.
  * Descriptions and arithmetic only: no causes, no forecasts. EIA forecast
    months are excluded from every comparison.
  * Definitions differ between the two sources; the differences are listed
    with the data and the series are not reconciled.

A Vaca Muerta outage never breaks the Permian pipeline: the last good
comparison is kept and the run is recorded as kept_previous.

Local use
  python international.py                      # downloads the Vaca Muerta CSVs
  VM_DATA_DIR=../vaca-muerta-analytics/docs/data python international.py
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
import requests

import intelligence

log = logging.getLogger("international")

CONFIG = Path("international_config.json")
PERMIAN_CSV = Path("data/processed/permian.csv")
VM_CACHE = Path("data/raw/vaca_muerta")
OUT_CSV = Path("data/processed/international_monthly.csv")
OUT_JSON = Path("data/processed/international.json")
OUT_LOG = Path("data/processed/international_log.jsonl")
OUT_JS = Path("docs/international.js")
LOG_KEEP = 300

ATTEMPTS = 3
BACKOFF = 5
RETRYABLE = {408, 425, 429, 500, 502, 503, 504}

VM_PROD_COLS = {"anio_mes", "empresa_grupo", "petroleo_m3", "gas_mm3", "pozos_activos"}
VM_WELL_COLS = {"anio_mes_inicio", "empresa_grupo", "pozos_nuevos"}

BASINS = ("permian", "vaca_muerta")
SERIES = ["oil_kbd", "gas_bcfd", "new_wells", "rigs", "producing_wells"]


class SourceError(Exception):
    """The Vaca Muerta source could not be read (network or missing file)."""


class InputError(Exception):
    """An input failed a blocking quality check."""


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


def _f(v, d=1) -> Optional[float]:
    if v is None or (isinstance(v, float) and not np.isfinite(v)) or pd.isna(v):
        return None
    return round(float(v), d)


def _sg(v: float, d: int = 1) -> str:
    """Signed number with a true minus sign."""
    s = f"{abs(v):,.{d}f}"
    return ("+" if v > 0 else "−" if v < 0 else "") + s


def _n(v: float, d: int = 0) -> str:
    return f"{v:,.{d}f}"


# ───────────────────────────── extract ─────────────────────────────

def _get(url: str) -> bytes:
    """GET with retries on transient errors only; other HTTP errors fail fast."""
    last = None
    for attempt in range(1, ATTEMPTS + 1):
        try:
            r = requests.get(url, timeout=30, headers={"User-Agent": "permian-analytics-pipeline"})
            if r.status_code == 200:
                return r.content
            if r.status_code not in RETRYABLE:
                raise SourceError(f"HTTP {r.status_code} for {url}")
            last = f"HTTP {r.status_code}"
        except (requests.Timeout, requests.ConnectionError) as e:
            last = type(e).__name__
        if attempt < ATTEMPTS:
            wait = BACKOFF * 2 ** (attempt - 1) + random.uniform(0, 1)
            log.warning("Vaca Muerta source: %s (attempt %d/%d), retrying in %.0fs", last, attempt, ATTEMPTS, wait)
            time.sleep(wait)
    raise SourceError(f"{last} after {ATTEMPTS} attempts for {url}")


def fetch_vm(cfg: dict) -> dict:
    """Raw bytes of the Vaca Muerta files, plus where they came from.

    Order: VM_DATA_DIR (local clone) → download → local cache of the last download.
    """
    vm = cfg["vaca_muerta"]
    files = vm["files"]
    local = os.environ.get("VM_DATA_DIR")
    if local:
        d = Path(local)
        try:
            raw = {k: (d / name).read_bytes() for k, name in files.items()}
        except OSError as e:
            raise SourceError(f"VM_DATA_DIR: {e}") from e
        return {"raw": raw, "origin": "local", "location": str(d), "fetched_at": _now()}
    try:
        raw = {k: _get(vm["base_url"] + name) for k, name in files.items()}
        VM_CACHE.mkdir(parents=True, exist_ok=True)
        for k, name in files.items():
            (VM_CACHE / name).write_bytes(raw[k])
        (VM_CACHE / "_fetched_at").write_text(_now(), encoding="utf-8")
        return {"raw": raw, "origin": "download", "location": vm["base_url"], "fetched_at": _now()}
    except SourceError as e:
        cached = all((VM_CACHE / name).exists() for name in files.values())
        if not cached:
            raise
        log.warning("Vaca Muerta download failed (%s); using the cached copy", e)
        at = (VM_CACHE / "_fetched_at").read_text(encoding="utf-8") if (VM_CACHE / "_fetched_at").exists() else None
        raw = {k: (VM_CACHE / name).read_bytes() for k, name in files.items()}
        return {"raw": raw, "origin": "cache", "location": str(VM_CACHE), "fetched_at": at, "download_error": str(e)}


# ───────────────────────────── checks ─────────────────────────────

def _check(checks: list, name: str, ok: bool, detail: str, level: str = "fail") -> None:
    checks.append({"check": name, "status": "pass" if ok else level, "detail": detail})


def vm_checks(prod: pd.DataFrame, wells: pd.DataFrame, monthly: Optional[pd.DataFrame],
              cfg: dict, today: Optional[pd.Timestamp] = None,
              previous: Optional[pd.DataFrame] = None) -> list[dict]:
    """Quality checks on the Vaca Muerta input. 'fail' blocks publication; 'warn' is reported."""
    checks: list[dict] = []
    today = today or pd.Timestamp.now(tz="UTC").tz_localize(None)
    miss_p, miss_w = VM_PROD_COLS - set(prod.columns), VM_WELL_COLS - set(wells.columns)
    _check(checks, "schema", not miss_p and not miss_w,
           "all expected columns present" if not (miss_p or miss_w) else
           f"missing columns: {sorted(miss_p | miss_w)}")
    if miss_p or miss_w:
        return checks

    num = ["petroleo_m3", "gas_mm3", "pozos_activos"]
    bad_num = int(prod[num].apply(pd.to_numeric, errors="coerce").isna().sum().sum()
                  - prod[num].isna().sum().sum())
    nulls = int(prod[["anio_mes", "empresa_grupo"] + num].isna().sum().sum())
    _check(checks, "nulls", nulls == 0 and bad_num == 0,
           f"{nulls} empty and {bad_num} non-numeric values in key columns")
    dup_p = int(prod.duplicated(["anio_mes", "empresa_grupo"]).sum())
    dup_w = int(wells.duplicated(["anio_mes_inicio", "empresa_grupo"]).sum())
    _check(checks, "duplicates", dup_p == 0 and dup_w == 0,
           f"{dup_p} repeated month×company rows in production, {dup_w} in new wells")
    neg = int((prod[num].apply(pd.to_numeric, errors="coerce") < 0).sum().sum()
              + (pd.to_numeric(wells["pozos_nuevos"], errors="coerce") < 0).sum())
    _check(checks, "negatives", neg == 0, f"{neg} negative values")
    months = pd.to_datetime(prod["anio_mes"], format="%Y-%m", errors="coerce")
    bad_m = int(months.isna().sum())
    future = int((months > today).sum())
    _check(checks, "dates", bad_m == 0 and future == 0, f"{bad_m} unparseable and {future} future months")
    if monthly is None or monthly.empty:
        return checks

    full = pd.period_range(monthly.index.min(), monthly.index.max(), freq="M")
    gaps = [str(p) for p in full if p not in monthly.index]
    recent_gaps = [g for g in gaps if pd.Period(g) >= monthly.index.max() - 35]
    _check(checks, "continuity", not recent_gaps,
           f"{len(gaps)} missing months in total, {len(recent_gaps)} in the last 36"
           + (f" ({', '.join(recent_gaps[:6])})" if recent_gaps else ""))

    last = monthly.index.max()
    age = (today - last.to_timestamp(how="end")).days
    _check(checks, "freshness", age <= cfg["vaca_muerta"]["stale_days"],
           f"latest month {last}, {age} days after its end (warning above {cfg['vaca_muerta']['stale_days']})", "warn")

    lo, hi = cfg["plausibility"]["vm_oil_kbd"]
    glo, ghi = cfg["plausibility"]["vm_gas_bcfd"]
    o, g = monthly["oil_kbd"].iloc[-1], monthly["gas_bcfd"].iloc[-1]
    _check(checks, "units", lo <= o <= hi and glo <= g <= ghi,
           f"latest oil {o:,.0f} kb/d (expected {lo}–{hi}), gas {g:.2f} Bcf/d (expected {glo}–{ghi}); "
           "oil converted from m³ at 6.2898 bbl/m³, gas from thousand m³ at 35.3147 ft³/m³")

    jp, jmin = cfg["plausibility"]["jump_pct"], cfg["plausibility"]["jump_min_oil_kbd"]
    ch = monthly["oil_kbd"].pct_change() * 100
    jumps = [str(p) for p, v in ch.items() if abs(v) >= jp and monthly["oil_kbd"].shift(1).get(p, 0) >= jmin]
    _check(checks, "anomalies", not jumps,
           f"{len(jumps)} months with total oil moving ±{jp}% or more m/m" + (f" ({', '.join(jumps[:6])})" if jumps else ""), "warn")

    sp = new_well_spikes(monthly)
    _check(checks, "new_well_spikes", not sp,
           f"{len(sp)} month(s) with wells brought online at 4× or more the surrounding median"
           + (" (" + ", ".join(f"{x['period']}: {x['value']:.0f} vs median {x['median']:.0f}" for x in sp[:4]) + "); shown as reported, not adjusted" if sp else ""),
           "warn")

    if previous is not None and not previous.empty:
        common = monthly.index.intersection(previous.index)
        common = [p for p in common if p <= monthly.index.max() - cfg["vaca_muerta"]["provisional_months"]]
        if common:
            a, b = monthly.loc[common, "oil_kbd"], previous.loc[common, "oil_kbd"]
            rel = ((a - b).abs() / b.where(b > 0)).fillna(0) * 100
            worst = rel.idxmax()
            _check(checks, "revisions", rel.max() < 5,
                   f"largest change vs the previous version in a non-provisional month: {rel.max():.1f}% ({worst})", "warn")
        shrunk = previous.index.max() > monthly.index.max()
        _check(checks, "history", not shrunk,
               f"latest month {monthly.index.max()} (previous version: {previous.index.max()})")
    return checks


def new_well_spikes(m: pd.DataFrame, factor: float = 4, floor: float = 60) -> list[dict]:
    """Months where wells brought online jump to `factor`× the centered 13-month median.

    Reported, never adjusted: the comparison shows the source as it is and names the months.
    """
    s = m["new_wells"].dropna()
    if len(s) < 13:
        return []
    med = s.rolling(13, center=True, min_periods=7).median()
    pw = m["producing_wells"].diff()
    out = []
    for p, v in s.items():
        if v >= floor and med.get(p, np.nan) > 0 and v >= factor * med[p]:
            out.append({"period": str(p), "value": float(v), "median": float(med[p]),
                        "producing_wells_change": _f(pw.get(p), 0)})
    return out


# ───────────────────────────── transform ─────────────────────────────

def normalize_vm(raw: dict, cfg: dict, today=None, previous=None) -> tuple[pd.DataFrame, list, dict]:
    """Monthly Vaca Muerta series in common units, plus the checks and source metadata."""
    try:
        prod = pd.read_csv(io.BytesIO(raw["production"]), encoding="utf-8-sig", dtype={"anio_mes": str})
        wells = pd.read_csv(io.BytesIO(raw["new_wells"]), encoding="utf-8-sig", dtype={"anio_mes_inicio": str})
        meta = json.loads(raw["metadata"].decode("utf-8-sig")) if raw.get("metadata") else {}
    except (ValueError, UnicodeDecodeError) as e:
        raise InputError(f"unreadable Vaca Muerta file: {e}") from e

    pre = vm_checks(prod, wells, None, cfg, today)
    if any(c["status"] == "fail" for c in pre):
        return pd.DataFrame(), pre, meta

    u = cfg["units"]
    for c in ["petroleo_m3", "gas_mm3", "pozos_activos"]:
        prod[c] = pd.to_numeric(prod[c], errors="coerce")
    prod["period"] = pd.PeriodIndex(prod["anio_mes"], freq="M")
    m = prod.groupby("period").agg(oil_m3=("petroleo_m3", "sum"), gas_km3=("gas_mm3", "sum"),
                                   producing_wells=("pozos_activos", "sum"))
    days = m.index.days_in_month
    m["oil_kbd"] = m["oil_m3"] * u["bbl_per_m3"] / days / 1e3
    # gas_mm3 is thousand m³ (see vaca_muerta_pipeline.py): ×1000 m³ × ft³/m³ ÷ days ÷ 1e9 → Bcf/d
    m["gas_bcfd"] = m["gas_km3"] * 1e3 * u["ft3_per_m3"] / days / 1e9

    wells["period"] = pd.PeriodIndex(wells["anio_mes_inicio"], freq="M")
    nw = pd.to_numeric(wells["pozos_nuevos"], errors="coerce").groupby(wells["period"]).sum()
    m["new_wells"] = nw.reindex(m.index).fillna(0)
    # The source starts in 2006: wells already producing then show up as "new" in its first
    # months (left-censoring), so the series is used only from new_wells_from on.
    m.loc[m.index < pd.Period(cfg["vaca_muerta"]["new_wells_from"], "M"), "new_wells"] = np.nan
    m["rigs"] = np.nan

    n = cfg["vaca_muerta"]["provisional_months"]
    m["status"] = "reported"
    m.iloc[-n:, m.columns.get_loc("status")] = "provisional"

    checks = vm_checks(prod, wells, m, cfg, today, previous)
    return m[SERIES + ["status"]], checks, meta


def normalize_permian(df: pd.DataFrame) -> pd.DataFrame:
    """Permian monthly series in the same units; EIA forecast months are dropped."""
    d = df.copy()
    d["period"] = pd.PeriodIndex(pd.to_datetime(d["period"]), freq="M")
    status = d["data_status"] if "data_status" in d.columns else pd.Series("actual", index=d.index)
    d = d[status != "forecast"].set_index("period").sort_index()
    out = pd.DataFrame(index=d.index)
    out["oil_kbd"] = d["crude_oil_prod"] * 1e3
    out["gas_bcfd"] = d.get("gas_marketed_prod")
    out["new_wells"] = d.get("new_wells_completed")
    out["rigs"] = d.get("active_rigs")
    out["producing_wells"] = np.nan
    out["status"] = status[status != "forecast"].values
    return out


def derive(m: pd.DataFrame, base_year: int) -> pd.DataFrame:
    """Rolling, growth and ratio metrics for one basin (monthly index)."""
    m = m.copy()
    full = pd.period_range(m.index.min(), m.index.max(), freq="M")
    m = m.reindex(full)
    m["oil_12m"] = m["oil_kbd"].rolling(12, min_periods=12).mean()
    m["gas_12m"] = m["gas_bcfd"].rolling(12, min_periods=12).mean()
    m["new_wells_12m"] = m["new_wells"].rolling(12, min_periods=12).sum()
    m["oil_yoy_pct"] = (m["oil_kbd"] / m["oil_kbd"].shift(12) - 1) * 100
    m["gas_yoy_pct"] = (m["gas_bcfd"] / m["gas_bcfd"].shift(12) - 1) * 100
    m["new_wells_12m_yoy_pct"] = (m["new_wells_12m"] / m["new_wells_12m"].shift(12) - 1) * 100
    nw = m["new_wells_12m"].where(m["new_wells_12m"] > 0)
    # Current output ÷ wells brought online in the last 12 months (b/d per well): a ratio
    # of the whole basin's output to recent activity, not a measure of well performance.
    m["oil_per_new_well_12m"] = m["oil_12m"] * 1e3 / nw
    # Year-on-year change in 12-month average output ÷ wells brought online in that year.
    m["net_add_per_new_well_12m"] = (m["oil_12m"] - m["oil_12m"].shift(12)) * 1e3 / nw
    m["oil_per_producing_well"] = m["oil_kbd"] * 1e3 / m["producing_wells"].where(m["producing_wells"] > 0)
    base = m.loc[[p for p in m.index if p.year == base_year], "oil_kbd"]
    m["oil_index"] = m["oil_kbd"] / base.mean() * 100 if len(base) == 12 and base.mean() > 0 else np.nan
    return m


# ───────────────────────────── findings ─────────────────────────────

def _ev(basin, label, metric, period, value, unit, ref_period=None, ref_value=None, result=None, result_unit=None):
    e = {"basin": basin, "label": label, "metric": metric, "period": str(period), "value": _f(value, 3), "unit": unit}
    if ref_period is not None:
        e.update(ref_period=str(ref_period), ref_value=_f(ref_value, 3))
    if result is not None:
        e.update(result=_f(result, 3), result_unit=result_unit)
    return e


def _latest(m: pd.DataFrame, col: str) -> Optional[pd.Period]:
    s = m[col].dropna()
    return s.index.max() if len(s) else None


def _streak(s: pd.Series) -> int:
    """Consecutive latest months with the series above zero (positive) or below (negative)."""
    s = s.dropna()
    if s.empty or s.iloc[-1] == 0:
        return 0
    sign = np.sign(s.iloc[-1])
    n = 0
    for v in s.iloc[::-1]:
        if np.sign(v) != sign:
            break
        n += 1
    return int(n * sign)


def findings(d: dict, cfg: dict) -> list[dict]:
    P, V = d["permian"], d["vaca_muerta"]
    L = {"permian": cfg["permian"]["label"], "vaca_muerta": cfg["vaca_muerta"]["label"]}
    out: list[dict] = []

    def add(topic, label, text, evidence, kind="measured"):
        out.append({"id": f"f{len(out)+1}", "topic": topic, "topic_label": label, "kind": kind,
                    "text": text, "evidence": evidence})

    common = min(_latest(P, "oil_kbd"), _latest(V, "oil_kbd"))
    # 1. Scale, same month
    po, vo = P.at[common, "oil_kbd"], V.at[common, "oil_kbd"]
    add("scale", "Scale",
        f"In <b>{common}</b>, Vaca Muerta produced <b>{_n(vo)} kb/d</b> of oil, <b>{vo/po*100:.1f}%</b> of the Permian's "
        f"<b>{_n(po)} kb/d</b> (latest month both basins report).",
        [_ev("vaca_muerta", "Oil production", "oil_kbd", common, vo, "kb/d"),
         _ev("permian", "Oil production", "oil_kbd", common, po, "kb/d", result=vo / po * 100, result_unit="% VM of Permian")])
    pg, vg = P.at[common, "gas_bcfd"], V.at[common, "gas_bcfd"]
    if pd.notna(pg) and pd.notna(vg) and pg > 0:
        add("scale", "Scale",
            f"Gas in <b>{common}</b>: Vaca Muerta <b>{vg:.2f} Bcf/d</b>, Permian <b>{pg:.2f} Bcf/d</b> "
            f"(<b>{vg/pg*100:.1f}%</b>). The Permian figure is marketed gas; Vaca Muerta's is reported production, so the ratio is indicative.",
            [_ev("vaca_muerta", "Gas production", "gas_bcfd", common, vg, "Bcf/d"),
             _ev("permian", "Marketed gas", "gas_bcfd", common, pg, "Bcf/d", result=vg / pg * 100, result_unit="% VM of Permian")])

    # 2. Share trajectory
    back = common - 12 * cfg["comparison"]["cagr_years"]
    if back in P.index and back in V.index and pd.notna(P.at[back, "oil_kbd"]) and pd.notna(V.at[back, "oil_kbd"]):
        r0 = V.at[back, "oil_kbd"] / P.at[back, "oil_kbd"] * 100
        r1 = vo / po * 100
        add("scale", "Scale",
            f"Vaca Muerta's oil output went from <b>{r0:.1f}%</b> of the Permian's in {back} to <b>{r1:.1f}%</b> in {common}.",
            [_ev("vaca_muerta", "Oil, % of Permian", "oil_ratio", common, r1, "%", back, r0)])

    # 3. Growth y/y, each basin's latest month
    parts, ev = [], []
    for b, m in (("permian", P), ("vaca_muerta", V)):
        p = _latest(m, "oil_yoy_pct")
        if p is None:
            continue
        y = m.at[p, "oil_yoy_pct"]
        st = m.at[p, "status"]
        tag = f", {st}" if st in ("estimate", "provisional") else ""
        parts.append(f"{L[b]} <b>{_sg(y)}%</b> ({p}{tag}, vs {p-12})")
        ev.append(_ev(b, "Oil production", "oil_kbd", p, m.at[p, "oil_kbd"], "kb/d", p - 12, m.at[p - 12, "oil_kbd"], y, "% y/y"))
    if parts:
        add("growth", "Growth", "Oil output year on year: " + "; ".join(parts) + ".", ev)

    # 4. Multi-year growth on 12-month averages
    k = cfg["comparison"]["cagr_years"]
    parts, ev = [], []
    for b, m in (("permian", P), ("vaca_muerta", V)):
        p = _latest(m, "oil_12m")
        if p is None or (p - 12 * k) not in m.index or pd.isna(m.at[p - 12 * k, "oil_12m"]):
            continue
        a, z = m.at[p - 12 * k, "oil_12m"], m.at[p, "oil_12m"]
        cagr = ((z / a) ** (1 / k) - 1) * 100
        parts.append(f"{L[b]} <b>{_sg(cagr)}%</b> a year ({_n(a)} → {_n(z)} kb/d)")
        ev.append(_ev(b, "Oil, 12-month average", "oil_12m", p, z, "kb/d", p - 12 * k, a, cagr, f"% a year over {k} years"))
    if parts:
        add("growth", "Growth",
            f"Compound growth of 12-month average oil output over {k} years: " + "; ".join(parts) + ".", ev, "arithmetic")

    # 5. Indexed to base year
    by = cfg["comparison"]["index_base_year"]
    parts, ev = [], []
    for b, m in (("permian", P), ("vaca_muerta", V)):
        p = _latest(m, "oil_index")
        if p is None:
            continue
        parts.append(f"{L[b]} <b>{m.at[p,'oil_index']:.0f}</b> ({p})")
        ev.append(_ev(b, f"Oil, index {by} average = 100", "oil_index", p, m.at[p, "oil_index"], "index"))
    if parts:
        add("growth", "Growth", f"Oil output indexed to each basin's {by} average (= 100): " + "; ".join(parts) + ".", ev, "arithmetic")

    # 6. Growth streaks
    parts, ev = [], []
    for b, m in (("permian", P), ("vaca_muerta", V)):
        s = _streak(m["oil_yoy_pct"])
        p = _latest(m, "oil_yoy_pct")
        if p is None or s == 0:
            continue
        parts.append(f"{L[b]} <b>{abs(s)}</b> months {'above' if s > 0 else 'below'} the year-earlier level")
        ev.append(_ev(b, "Oil y/y, consecutive months", "oil_yoy_streak", p, s, "months"))
    if parts:
        add("growth", "Growth", "Run up to the latest month: " + "; ".join(parts) + ".", ev)

    # 7. Activity
    pn, vn = _latest(P, "new_wells_12m"), _latest(V, "new_wells_12m")
    if pn is not None and vn is not None:
        a, z = P.at[pn, "new_wells_12m"], V.at[vn, "new_wells_12m"]
        ya, yz = P.at[pn, "new_wells_12m_yoy_pct"], V.at[vn, "new_wells_12m_yoy_pct"]
        txt = (f"Wells brought online in the last 12 months: Permian <b>{_n(a)}</b> (EIA completions, to {pn}"
               + (f", {_sg(ya)}% vs the prior 12 months" if pd.notna(ya) else "") + f"); Vaca Muerta <b>{_n(z)}</b> (wells with a first production month, to {vn}"
               + (f", {_sg(yz)}%" if pd.notna(yz) else "") + f"). The Permian figure is <b>{a/z:.0f}×</b> Vaca Muerta's.")
        add("activity", "Drilling activity", txt,
            [_ev("permian", "New wells completed, 12 months", "new_wells_12m", pn, a, "wells", pn - 12, P.at[pn - 12, "new_wells_12m"], ya, "% vs prior 12 months"),
             _ev("vaca_muerta", "New producing wells, 12 months", "new_wells_12m", vn, z, "wells", vn - 12, V.at[vn - 12, "new_wells_12m"], yz, "% vs prior 12 months")])
    pr = _latest(P, "rigs")
    if pr is not None:
        add("activity", "Drilling activity",
            f"Rig count: the Permian had <b>{_n(P.at[pr,'rigs'])}</b> active rigs in {pr}. No basin-level rig series for Vaca Muerta is in "
            "either project's data, so rigs are not compared.",
            [_ev("permian", "Active rigs", "rigs", pr, P.at[pr, "rigs"], "rigs")], "data_caveat")

    # 8. Productivity ratios
    parts, ev = [], []
    for b, m in (("permian", P), ("vaca_muerta", V)):
        p = _latest(m, "oil_per_new_well_12m")
        if p is None:
            continue
        parts.append(f"{L[b]} <b>{_n(m.at[p,'oil_per_new_well_12m'])} b/d</b> ({p})")
        ev.append(_ev(b, "Oil output per well brought online, 12 months", "oil_per_new_well_12m", p, m.at[p, "oil_per_new_well_12m"], "b/d per well"))
    if parts:
        add("productivity", "Productivity",
            "Average oil output of the last 12 months per well brought online in those months: " + "; ".join(parts)
            + ". This ratio compares a basin's whole output with its recent activity; it is not the output of the new wells.", ev, "arithmetic")
    parts, ev = [], []
    for b, m in (("permian", P), ("vaca_muerta", V)):
        p = _latest(m, "net_add_per_new_well_12m")
        if p is None:
            continue
        parts.append(f"{L[b]} <b>{_sg(m.at[p,'net_add_per_new_well_12m'], 0)} b/d</b> ({p})")
        ev.append(_ev(b, "Net growth per well brought online, 12 months", "net_add_per_new_well_12m", p, m.at[p, "net_add_per_new_well_12m"], "b/d per well"))
    if parts:
        add("productivity", "Productivity",
            "Net change in 12-month average oil output, year on year, per well brought online in that year: " + "; ".join(parts)
            + ". Net growth is what new wells add minus what existing wells lose, so this ratio reflects the decline of each basin's existing production as well as its new wells.", ev, "arithmetic")
    vp = _latest(V, "oil_per_producing_well")
    if vp is not None:
        add("productivity", "Productivity",
            f"Vaca Muerta: <b>{_n(V.at[vp,'oil_per_producing_well'])} b/d</b> of oil per producing well in {vp} "
            f"({_n(V.at[vp,'producing_wells'])} wells reporting). The EIA STEO has no producing-well count for the Permian, so this is not compared.",
            [_ev("vaca_muerta", "Oil per producing well", "oil_per_producing_well", vp, V.at[vp, "oil_per_producing_well"], "b/d per well")], "data_caveat")
    return out


def _spike_findings(spikes: list[dict]) -> list[dict]:
    out = []
    for i, x in enumerate(spikes):
        pw = x.get("producing_wells_change")
        out.append({"id": f"s{i+1}", "topic": "activity", "topic_label": "Drilling activity", "kind": "data_caveat",
                    "text": (f"Vaca Muerta, <b>{x['period']}</b>: <b>{x['value']:.0f}</b> wells with a first production month, "
                             f"{x['value']/x['median']:.0f}× the median of the surrounding months ({x['median']:.0f})."
                             + (f" The producing-well count changes by <b>{pw:+.0f}</b> the same month, consistent with many wells entering the source at once"
                                " rather than a month of unusual activity." if pw is not None else "")
                             + " The value is shown as reported; 12-month totals that include this month are affected."),
                    "evidence": [_ev("vaca_muerta", "Wells brought online", "new_wells", x["period"], x["value"], "wells",
                                     result=x["median"], result_unit="median of surrounding months")]})
    return out


CAVEATS = [
    "<b>Sources and coverage differ.</b> Permian: EIA STEO regional estimates (Permian region, Texas and New Mexico). "
    "Vaca Muerta: operator-reported well-level production in the Neuquina basin, filtered to the Vaca Muerta formation "
    "(or unconventional wells without a formation) by the Vaca Muerta Analytics pipeline.",
    "<b>Oil.</b> Permian crude oil includes lease condensate (EIA definition). Vaca Muerta oil is the reported 'petróleo' volume in m³, "
    "converted at 6.2898 bbl/m³ and divided by the days in each month.",
    "<b>Gas.</b> Permian: marketed natural gas (Bcf/d). Vaca Muerta: reported gas production in thousand m³, converted at 35.3147 ft³/m³. "
    "Marketed and reported volumes are not the same measure, so gas ratios are indicative.",
    "<b>New wells.</b> Permian: EIA estimate of new wells completed per month. Vaca Muerta: wells by their first month with reported "
    "production (a proxy for wells brought online, used from 2012 because the source starts in 2006). Neither is a rig or spud count.",
    "<b>Recent months.</b> The 3 latest Permian actual months are flagged as estimates and the 3 latest Vaca Muerta months as provisional "
    "(late or amended operator reports). Both conventions are this project's, not labels from the sources.",
    "<b>Not compared.</b> Rig counts (no Vaca Muerta series), producing wells (no Permian series), EIA forecast months, and any cause of "
    "the differences: the comparison describes the data, it does not explain it.",
]

GUARDRAILS = [
    "Every finding names the indicators and the periods behind it.",
    "Descriptions and arithmetic only: no assigned causes and no forecasts.",
    "EIA forecast months are excluded from every comparison.",
    "Series with different definitions are shown side by side, never merged or reconciled.",
]


# ───────────────────────────── build ─────────────────────────────

def vm_fingerprint(m: pd.DataFrame) -> str:
    d = m.copy()
    d.index = d.index.astype(str)
    return hashlib.sha256(d.round(6).to_csv(na_rep="").encode("utf-8")).hexdigest()[:16]


def _series_payload(m: pd.DataFrame, start: pd.Period) -> dict:
    m = m[m.index >= start]
    cols = ["oil_kbd", "gas_bcfd", "new_wells", "rigs", "producing_wells", "oil_12m", "new_wells_12m",
            "oil_yoy_pct", "oil_index", "oil_per_new_well_12m", "net_add_per_new_well_12m", "oil_per_producing_well"]
    out = {"period": [str(p) for p in m.index], "status": [s if isinstance(s, str) else None for s in m["status"]]}
    for c in cols:
        d = 0 if c in ("new_wells", "rigs", "producing_wells", "new_wells_12m") else (3 if c == "gas_bcfd" else 2)
        out[c] = [_f(v, d) for v in m[c]]
    return out


def _snapshot(m: pd.DataFrame, b: str) -> dict:
    snap = {}
    for c in ["oil_kbd", "gas_bcfd", "oil_yoy_pct", "oil_12m", "new_wells_12m", "new_wells_12m_yoy_pct",
              "oil_per_new_well_12m", "net_add_per_new_well_12m", "rigs", "producing_wells", "oil_per_producing_well", "oil_index"]:
        p = _latest(m, c)
        snap[c] = None if p is None else {"period": str(p), "value": _f(m.at[p, c], 3),
                                          "status": m.at[p, "status"] if isinstance(m.at[p, "status"], str) else None}
    return snap


def build(permian_df: pd.DataFrame, vm: pd.DataFrame, cfg: dict) -> dict:
    by = cfg["comparison"]["index_base_year"]
    P = derive(normalize_permian(permian_df), by)
    V = derive(vm, by)
    d = {"permian": P, "vaca_muerta": V}
    start = pd.Period(cfg["comparison"]["from"], "M")

    def span(m, status):
        s = m.index[m["status"] == status]
        return [str(s.min()), str(s.max())] if len(s) else None

    basins = {}
    for b, m in d.items():
        c = cfg[b]
        basins[b] = {
            "label": c["label"], "country": c["country"], "project": c["project"],
            "project_url": c["project_url"], "dashboard_url": c["dashboard_url"], "source": c["source"],
            "latest": str(_latest(m, "oil_kbd")),
            "flagged": span(m, "estimate" if b == "permian" else "provisional"),
            "flag_label": "estimate" if b == "permian" else "provisional",
            "snapshot": _snapshot(m, b),
            "series": _series_payload(m, start),
        }
    spikes = new_well_spikes(vm)
    return {"basins": basins, "findings": findings(d, cfg) + _spike_findings(spikes), "caveats": CAVEATS, "guardrails": GUARDRAILS,
            "vm_new_well_spikes": spikes,
            "common_latest": str(min(_latest(P, "oil_kbd"), _latest(V, "oil_kbd"))),
            "config": {k: cfg[k] for k in ("comparison", "units")}}


def _monthly_csv(permian_df: pd.DataFrame, vm: pd.DataFrame) -> str:
    p = normalize_permian(permian_df).assign(basin="permian")
    v = vm.assign(basin="vaca_muerta")
    t = pd.concat([p, v]).reset_index(names="period")
    t["period"] = t["period"].astype(str)
    return t[["period", "basin"] + SERIES + ["status"]].round(4).to_csv(index=False, na_rep="")


def _previous_vm() -> Optional[pd.DataFrame]:
    if not OUT_CSV.exists():
        return None
    t = pd.read_csv(OUT_CSV)
    t = t[t["basin"] == "vaca_muerta"]
    if t.empty:
        return None
    t.index = pd.PeriodIndex(t["period"], freq="M")
    return t


def _log_run(entry: dict) -> None:
    OUT_LOG.parent.mkdir(parents=True, exist_ok=True)
    lines = OUT_LOG.read_text(encoding="utf-8").splitlines() if OUT_LOG.exists() else []
    lines.append(json.dumps(entry, ensure_ascii=False))
    _atomic_write(OUT_LOG, "\n".join(lines[-LOG_KEEP:]) + "\n")


def _write_js(payload: dict) -> None:
    _atomic_write(OUT_JS, "window.PERMIAN_INTL = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n")


def run(cfg: Optional[dict] = None, today=None) -> dict:
    """Builds and writes the comparison. Returns the run record."""
    cfg = cfg or load_config()
    started = _now()
    prev = _read_json(OUT_JSON)
    record = {"stage": "international", "started_at": started, "outcome": None, "reason": None}

    def keep_previous(reason: str, checks=None) -> dict:
        record.update(outcome="kept_previous" if prev else "failed", reason=reason, finished_at=_now())
        if prev:
            prev["last_attempt"] = {"at": started, "outcome": record["outcome"], "reason": reason, "checks": checks}
            _atomic_write(OUT_JSON, json.dumps(prev, ensure_ascii=False, indent=1))
            _write_js(prev)
        _log_run(record)
        log.warning("International comparison not updated: %s", reason)
        return record

    try:
        permian_df = pd.read_csv(PERMIAN_CSV)
    except OSError as e:
        return keep_previous(f"Permian data unavailable: {e}")
    try:
        src = fetch_vm(cfg)
    except SourceError as e:
        return keep_previous(f"Vaca Muerta source unavailable: {e}")
    try:
        vm, checks, vm_meta = normalize_vm(src["raw"], cfg, today, _previous_vm())
    except InputError as e:
        return keep_previous(str(e))
    failed = [c for c in checks if c["status"] == "fail"]
    if failed:
        return keep_previous("Vaca Muerta input failed checks: " + ", ".join(c["check"] for c in failed), checks)

    fp_p, fp_v = intelligence.fingerprint(permian_df), vm_fingerprint(vm)
    payload = build(permian_df, vm, cfg)
    unchanged = prev and prev.get("fingerprints") == {"permian": fp_p, "vaca_muerta": fp_v}
    status = "warn" if any(c["status"] == "warn" for c in checks) else "pass"
    payload.update({
        "module": "international",
        "version": 1,
        "generated_at": prev["generated_at"] if unchanged else _now(),
        "fingerprints": {"permian": fp_p, "vaca_muerta": fp_v},
        "vm_source": {"origin": src["origin"], "location": src["location"], "fetched_at": src["fetched_at"],
                      "pipeline_run_utc": vm_meta.get("ejecutado_utc"), "period_to": vm_meta.get("periodo_hasta"),
                      "wells": vm_meta.get("pozos"), "download_error": src.get("download_error")},
        "checks": checks,
        "checks_status": status,
        "last_attempt": {"at": started, "outcome": "published", "reason": f"checks {status}"},
    })
    _atomic_write(OUT_CSV, _monthly_csv(permian_df, vm))
    _atomic_write(OUT_JSON, json.dumps(payload, ensure_ascii=False, indent=1))
    _write_js(payload)
    record.update(outcome="published", reason=f"checks {status}; VM source: {src['origin']}",
                  fingerprints=payload["fingerprints"], finished_at=_now())
    _log_run(record)
    log.info("International comparison published (Permian %s, Vaca Muerta %s, checks %s)",
             payload["basins"]["permian"]["latest"], payload["basins"]["vaca_muerta"]["latest"], status)
    return record


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    rec = run()
    # 0 = published or previous comparison kept; 1 = nothing to publish at all.
    return 0 if rec["outcome"] in ("published", "kept_previous") else 1


if __name__ == "__main__":
    sys.exit(main())
