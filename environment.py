"""
Environmental & operational intelligence — seismicity, gas flaring and methane in the Permian Basin.

Area
  The Permian Basin outline and its sub-basins published by the EIA (December 2017),
  stored in data/reference/permian_boundary.json. Point data (earthquakes, flares,
  injection/disposal wells) are assigned to the basin and to a sub-basin by
  point-in-polygon. Rebuild the reference file from the EIA zip with
      python environment.py --boundary PermianBasin_Boundary_Structural_Tectonic.zip

Sources (all public; terms in environment_config.json and METHODOLOGY.md §6c)
  seismicity  TexNet Earthquake Catalog (BEG, UT Austin), CSV API, one file per year since 2017.
              Terms: cite the source; only derived counts and maps are published.
  flaring     World Bank GFMR flare volume estimates by flare location (VIIRS, NOAA / Payne
              Institute), annual, 2012 onwards. CC BY 4.0 (World Bank Data Catalog).
  methane     EPA GHGRP Subpart W, onshore petroleum and natural gas production, through
              Envirofacts: CH4, CO2 and N2O by basin and emission source, 2015 onwards.
  injection   Railroad Commission of Texas, public GIS layer "Injection/Disposal" (locations only:
              no volumes, dates or depths).
  production  EIA STEO Permian region, read from data/processed/permian.csv (this project's ETL).

Outputs
  data/processed/env_seismicity_monthly.csv   earthquake counts by month, magnitude class and sub-basin
  data/processed/env_flaring_annual.csv       flared volume, sites, share of U.S., intensity, by year
  data/processed/env_methane_basins.csv       GHGRP Subpart W emissions by basin and year (CH4, CO2, N2O apart)
  data/processed/env_methane_sources.csv      Permian GHGRP emissions by emission source and year
  data/processed/environment.json             everything above plus maps, context, alerts, checks, run record
  data/processed/environment_log.jsonl        one line per run
  docs/environment.js                         window.PERMIAN_ENV for docs/environment.html
  docs/environment.html                       static <noscript> summary between ENV_SUMMARY markers

Rules
  * Each source is a separate component: if one source fails or fails a blocking check,
    the previous version of that component is kept and the reason is shown; the others update.
  * Units are never mixed: CH4, CO2 and N2O stay separate (no CO2 equivalent); flared gas
    stays in cubic metres; ratios are labelled with both units.
  * Counts, sums and ratios only. Earthquakes are never attributed to a well, an operator or
    an activity; co-location of earthquakes and injection wells is shown as context, not cause.

    python environment.py
"""
from __future__ import annotations

import hashlib
import html
import io
import json
import logging
import os
import re
import struct
import sys
import time
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
import requests

log = logging.getLogger("environment")

CONFIG = Path("environment_config.json")
PERMIAN_CSV = Path("data/processed/permian.csv")
RAW = Path("data/raw/environment")
OUT_SEIS = Path("data/processed/env_seismicity_monthly.csv")
OUT_FLARE = Path("data/processed/env_flaring_annual.csv")
OUT_CH4 = Path("data/processed/env_methane_basins.csv")
OUT_CH4_SRC = Path("data/processed/env_methane_sources.csv")
OUT_JSON = Path("data/processed/environment.json")
OUT_LOG = Path("data/processed/environment_log.jsonl")
OUT_JS = Path("docs/environment.js")
PAGE = Path("docs/environment.html")
LOG_KEEP = 300
TTL_HOURS = 20
UA = "permian-analytics/1.0 (+https://github.com/chavobutassi/permian-analytics)"

COMPONENTS = ["seismicity", "flaring", "methane", "injection"]
OUTSIDE = "outside"  # key for points inside the basin but outside the five EIA sub-basins

SUBBASIN_KEYS = {"Delaware Basin": "delaware", "Midland Basin": "midland", "Central Basin Platform": "cbp",
                 "Val Verde Basin": "val_verde", "Ozona Arch": "ozona"}

# GHGRP Subpart W emission sources, by the paragraph of 40 CFR 98.236 they are reported under.
W_SOURCES = {
    "98.236(b)": "Natural gas pneumatic devices",
    "98.236(c)": "Natural gas driven pneumatic pumps",
    "98.236(d)": "Acid gas removal units",
    "98.236(e)": "Dehydrators",
    "98.236(f)": "Well venting for liquids unloading",
    "98.236(g)": "Completions and workovers with hydraulic fracturing",
    "98.236(g,h)": "Gas well completions and workovers (label used until 2015)",
    "98.236(h)": "Completions and workovers without hydraulic fracturing",
    "98.236(i)": "Blowdown vent stacks",
    "98.236(j)": "Atmospheric storage tanks",
    "98.236(k)": "Transmission storage tanks",
    "98.236(l)": "Well testing",
    "98.236(m)": "Associated gas venting and flaring",
    "98.236(n)": "Flare stacks",
    "98.236(o)": "Centrifugal compressors",
    "98.236(p)": "Reciprocating compressors",
    "98.236(q,r)": "Equipment leaks",
    "98.236(s)": "Offshore production",
    "98.236(w)": "Enhanced oil recovery injection pumps",
    "98.236(x)": "Enhanced oil recovery hydrocarbon liquids",
    "98.236(z)": "Combustion equipment",
}

GUARDRAILS = [
    "Correlation is not causation. Earthquakes and injection/disposal wells are shown on the same map and in the same table so that readers can see where they coincide; this module does not attribute any earthquake to a well, an operator or an activity, and draws no conclusion about cause.",
    "Earthquake counts depend on the network: TexNet added stations from 2017, so more small earthquakes are detected in later years. Compare counts at magnitude 3.0 and above across years; counts at 2.0 and above are best compared within recent years.",
    "CH4, CO2 and N2O are kept in their own units (metric tons of each gas). No CO2-equivalent total is computed, because that requires choosing a global warming potential.",
    "Flared gas is a satellite-based estimate (VIIRS) in cubic metres of gas; it is not a measured or reported volume. Ratios to oil or gas production combine two sources with different geographic definitions and are labelled indicative.",
    "Alerts are rule-based signals with stated thresholds and evidence. They flag changes worth a look; they do not explain them.",
    "Nothing is filled in or modelled: a value that a source does not publish stays empty.",
]


class SourceError(Exception):
    """A source could not be read."""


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
    r = round(round(float(v), 9), d)
    return int(r) if d == 0 else r


def _pct(new, old) -> Optional[float]:
    if new is None or old is None or pd.isna(new) or pd.isna(old) or old == 0:
        return None
    return (float(new) / float(old) - 1) * 100


def _known_sum(s: pd.Series) -> float:
    """Sum of the reported values; NaN (unknown) when none is reported, instead of zero."""
    return s.sum(min_count=1)


def _check(checks: list, name: str, ok: bool, detail: str, level: str = "fail") -> None:
    checks.append({"check": name, "status": "pass" if ok else level, "detail": detail})


def _round_table(df: pd.DataFrame, decimals: dict) -> pd.DataFrame:
    df = df.copy()
    for c, d in decimals.items():
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float).round(9).round(d)
    return df


def fingerprint(table: pd.DataFrame) -> str:
    return hashlib.sha256(table.to_csv(index=False, na_rep="").encode("utf-8")).hexdigest()[:16]


# ───────────────────────────── area ─────────────────────────────

def _read_shp(raw: bytes) -> list[list[list[tuple[float, float]]]]:
    """Polygons of an ESRI shapefile (type 5), as lists of rings of (lon, lat)."""
    if struct.unpack("<i", raw[32:36])[0] != 5:
        raise InputError("boundary shapefile is not a polygon layer")
    pos, out = 100, []
    while pos < len(raw):
        _, length = struct.unpack(">2i", raw[pos:pos + 8])
        rec = raw[pos + 8:pos + 8 + 2 * length]
        pos += 8 + 2 * length
        nparts, npts = struct.unpack("<2i", rec[36:44])
        parts = list(struct.unpack(f"<{nparts}i", rec[44:44 + 4 * nparts])) + [npts]
        flat = struct.unpack(f"<{2 * npts}d", rec[44 + 4 * nparts:44 + 4 * nparts + 16 * npts])
        pts = [(flat[i], flat[i + 1]) for i in range(0, len(flat), 2)]
        out.append([pts[parts[i]:parts[i + 1]] for i in range(nparts)])
    return out


def _read_dbf(raw: bytes) -> list[dict]:
    n, hlen, rlen = struct.unpack("<IHH", raw[4:12])
    fields, pos = [], 32
    while raw[pos] != 0x0D:
        name = raw[pos:pos + 11].split(b"\0")[0].decode("ascii")
        fields.append((name, raw[pos + 16]))
        pos += 32
    rows = []
    for i in range(n):
        rec, off, row = raw[hlen + i * rlen:hlen + (i + 1) * rlen], 1, {}
        for name, flen in fields:
            row[name] = rec[off:off + flen].decode("latin-1").strip()
            off += flen
        rows.append(row)
    return rows


def boundary_from_zip(zip_path: Path, source: dict) -> dict:
    """Builds the reference file from the EIA zip (extent + sub-basins), coordinates rounded to 4 decimals (~10 m)."""
    raw = Path(zip_path).read_bytes()
    z = zipfile.ZipFile(io.BytesIO(raw))

    def layer(stem):
        shp = _read_shp(z.read(stem + ".shp"))
        dbf = _read_dbf(z.read(stem + ".dbf"))
        return [(d, [[[round(x, 4), round(y, 4)] for x, y in ring] for ring in rings]) for d, rings in zip(dbf, shp)]

    ext = layer("PermianBasin_Extent_201712")
    subs = layer("Permian_SubBasins_201712")
    return {
        "name": "Permian Basin",
        "source": {**source, "files": ["PermianBasin_Extent_201712", "Permian_SubBasins_201712"],
                   "zip_sha256": hashlib.sha256(raw).hexdigest(), "created": "2017-12",
                   "credit": "EIA based on DrillingInfo Inc., Bureau of Economic Geology, and U.S. Geological Survey"},
        "crs": "WGS 84 (EPSG:4326), longitude/latitude",
        "extent": {"area_km2": float(ext[0][0]["Area_sq_km"]), "rings": ext[0][1]},
        "subbasins": [{"key": SUBBASIN_KEYS[d["Name"]], "name": d["Name"], "area_km2": round(float(d["Area_sq_km"]), 1),
                       "rings": rings} for d, rings in subs],
    }


def load_boundary(cfg: dict) -> dict:
    b = _read_json(Path(cfg["area"]["boundary_file"]))
    if not b or not b.get("extent"):
        raise InputError(f"boundary file {cfg['area']['boundary_file']} missing or unreadable")
    return b


def in_polygon(lon: np.ndarray, lat: np.ndarray, rings: list) -> np.ndarray:
    """Even-odd ray casting over every ring (holes and multi-part polygons included)."""
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    inside = np.zeros(lon.shape, bool)
    for ring in rings:
        r = np.asarray(ring, float)
        x1, y1 = r[:, 0], r[:, 1]
        x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
        for a, b, c, d in zip(x1, y1, x2, y2):
            if b == d:
                continue
            crosses = (b > lat) != (d > lat)
            xint = (c - a) * (lat - b) / (d - b) + a
            inside ^= crosses & (lon < xint)
    return inside


def assign_area(lon, lat, boundary: dict) -> tuple[np.ndarray, np.ndarray]:
    """(inside the basin, sub-basin key or OUTSIDE / '' when outside the basin)."""
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    inb = in_polygon(lon, lat, boundary["extent"]["rings"])
    sub = np.where(inb, OUTSIDE, "").astype(object)
    for s in boundary["subbasins"]:
        m = inb & (sub == OUTSIDE) & in_polygon(lon, lat, s["rings"])
        sub[m] = s["key"]
    return inb, sub


def grid_cell(v: np.ndarray, deg: float) -> np.ndarray:
    """Centre of the grid cell (deg × deg) holding each coordinate."""
    return np.round((np.floor(np.asarray(v, float) / deg) + 0.5) * deg, 4)


# ───────────────────────────── fetch ─────────────────────────────

def _get(url: str, timeout: int = 180, tries: int = 4, params: Optional[dict] = None, post: bool = False) -> bytes:
    err = None
    for i in range(tries):
        try:
            if post:
                r = requests.post(url, data=params, timeout=timeout, headers={"User-Agent": UA})
            else:
                r = requests.get(url, params=params, timeout=timeout, headers={"User-Agent": UA})
            if r.status_code == 200 and r.content:
                return r.content
            err = f"HTTP {r.status_code}"
            if r.status_code in (400, 401, 403, 404):
                break
        except requests.RequestException as e:
            err = type(e).__name__
            # The published reason stays short; the workflow log keeps the cause.
            log.warning("Attempt %d of %d failed for %s: %r", i + 1, tries, url.split("?")[0], e)
        time.sleep(min(2 ** i * 2, 20))
    raise SourceError(f"{url.split('?')[0]}: {err}")


def _cached(name: str, url: str, ttl_hours: float = TTL_HOURS) -> tuple[bytes, dict]:
    """Downloads url, or reads data/raw/environment/<name> if it is younger than ttl_hours."""
    p = RAW / name
    if p.exists() and time.time() - p.stat().st_mtime < ttl_hours * 3600:
        return p.read_bytes(), {"from_cache": True}
    data = _get(url)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, p)
    return data, {"from_cache": False}


TEXNET_COLS = {"EventID": "event_id", "Evaluation Status": "review", "Origin Date": "date", "Origin Time": "time",
               "Local Magnitude": "ml", "Latitude (WGS84)": "lat", "Longitude (WGS84)": "lon",
               "Depth of Hypocenter (Km.  Rel to MSL)": "depth_km", "EventType": "event_type"}


def parse_texnet(raw: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw), dtype=str)
    missing = [c for c in TEXNET_COLS if c not in df.columns]
    if missing:
        raise InputError("TexNet CSV is missing columns: " + ", ".join(missing))
    df = df[list(TEXNET_COLS)].rename(columns=TEXNET_COLS)
    for c in ("ml", "lat", "lon", "depth_km"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def fetch_texnet(cfg: dict, today: date) -> pd.DataFrame:
    s = cfg["sources"]["texnet"]
    frames = []
    for y in range(s["start_year"], today.year + 1):
        url = s["download"].format(min_mag=s["min_magnitude_download"], year=y)
        raw, _ = _cached(f"texnet_{y}.csv", url)
        frames.append(parse_texnet(raw).assign(file_year=y))
    return pd.concat(frames, ignore_index=True)


def fetch_ggfr(cfg: dict) -> pd.DataFrame:
    s = cfg["sources"]["ggfr"]
    raw, _ = _cached("ggfr_flares.xlsx", s["download"], ttl_hours=24 * 6)
    try:
        df = pd.read_excel(io.BytesIO(raw), sheet_name=s["sheet"], engine="openpyxl")
    except Exception as e:  # noqa: BLE001 — any reader error means the file is not what we expect
        raise SourceError(f"GFMR workbook unreadable: {type(e).__name__}: {e}") from e
    need = ["id", "lat", "lon", "Country", "Year", "Field type", "Flaring Vol (million m3)"]
    miss = [c for c in need if c not in df.columns]
    if miss:
        raise InputError("GFMR workbook is missing columns: " + ", ".join(miss))
    df = df[df["Country"].astype(str).str.strip() == "United States"][need].copy()
    df.columns = ["site", "lat", "lon", "country", "year", "field_type", "volume_mcm"]
    return df


def fetch_epa(cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    s = cfg["sources"]["epa_w"]
    em_raw, _ = _cached("ghgrp_w_onshore_production.csv", s["emissions"])
    ov_raw, _ = _cached("ghgrp_w_overview_permian.csv", s["overview"])
    em = pd.read_csv(io.BytesIO(em_raw), dtype=str)
    ov = pd.read_csv(io.BytesIO(ov_raw), dtype=str)
    need = ["basin_associated_with_facility", "industry_segment", "facility_id", "reporting_category", "reporting_year",
            "total_reported_ch4_emissions", "total_reported_co2_emissions", "total_reported_n2o_emissions"]
    miss = [c for c in need if c not in em.columns]
    miss += [f"overview.{c}" for c in ("industry_segment", "reporting_year", "facility_id", "oil_prod_cal_year_for_sales")
             if c not in ov.columns]
    if miss:
        raise InputError("Envirofacts tables are missing columns: " + ", ".join(miss))
    return em, ov


def fetch_rrc(cfg: dict, boundary: dict) -> pd.DataFrame:
    s = cfg["sources"]["rrc"]
    cache = RAW / "rrc_injection_disposal.csv"
    if cache.exists() and time.time() - cache.stat().st_mtime < TTL_HOURS * 3600:
        return pd.read_csv(cache, dtype={"api": str})
    xs = [p[0] for r in boundary["extent"]["rings"] for p in r]
    ys = [p[1] for r in boundary["extent"]["rings"] for p in r]
    env = f"{min(xs)},{min(ys)},{max(xs)},{max(ys)}"
    base = {"where": "1=1", "geometry": env, "geometryType": "esriGeometryEnvelope", "inSR": "4326",
            "spatialRel": "esriSpatialRelIntersects", "f": "json"}

    def q(extra):
        try:
            return json.loads(_get(s["url"] + "/query", params={**base, **extra}, timeout=120, post=True))
        except ValueError as e:
            raise SourceError(f"RRC GIS answered with invalid JSON: {e}") from e

    ids = q({"returnIdsOnly": "true"}).get("objectIds")
    if not isinstance(ids, list):
        raise SourceError("RRC GIS did not return the feature ids")
    ids = sorted(set(ids))  # the service lists some ids twice
    rows, n = [], s["page_size"] // 2  # half a page: an id listed twice returns two features
    for i in range(0, len(ids), n):
        page = q({"objectIds": ",".join(str(x) for x in ids[i:i + n]), "outFields": "OBJECTID,API", "outSR": "4326"})
        feats = page.get("features")
        if feats is None or page.get("exceededTransferLimit"):
            raise SourceError(f"RRC GIS batch {i // n + 1}: {page.get('error', 'no features or truncated page')}")
        rows += [{"objectid": f["attributes"]["OBJECTID"], "api": f["attributes"].get("API"),
                  "lon": (f.get("geometry") or {}).get("x"), "lat": (f.get("geometry") or {}).get("y")} for f in feats]
    df = pd.DataFrame(rows, columns=["objectid", "api", "lon", "lat"]).drop_duplicates("objectid")
    if len(df) != len(ids):
        raise SourceError(f"RRC GIS returned {len(df)} features, expected {len(ids)}")
    df = df.sort_values("objectid").reset_index(drop=True)
    cache.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(cache, index=False)
    return df


# ───────────────────────────── seismicity ─────────────────────────────

SEIS_CLASSES = ("ml2", "ml3", "ml4")


def build_seismicity(ev: pd.DataFrame, boundary: dict, cfg: dict, today: date) -> tuple[dict, pd.DataFrame, list]:
    sc = cfg["seismicity"]
    checks: list = []
    start = cfg["sources"]["texnet"]["start_year"]
    ev = ev.drop_duplicates("event_id").copy()
    ev["date"] = pd.to_datetime(ev["date"], errors="coerce", format="%Y-%m-%d")
    per_year = ev.groupby(ev["date"].dt.year).size()
    years = list(range(start, today.year + 1))
    thin = [str(y) for y in years[:-1] if per_year.get(y, 0) < cfg["checks"]["min_texnet_events_per_year"]]
    _check(checks, "texnet_years", not thin,
           f"{len(ev):,} events (all Texas, ML ≥ {cfg['sources']['texnet']['min_magnitude_download']}) in {len(per_year)} yearly files"
           + (f"; too few events in {', '.join(thin)}" if thin else ""))
    bad = ev["date"].isna() | ev["ml"].isna() | ev["lat"].isna() | ev["lon"].isna()
    _check(checks, "texnet_fields", bad.mean() < 0.01, f"{int(bad.sum())} events without date, magnitude or coordinates (dropped)")
    ev = ev[~bad & (ev["event_type"].str.lower() == "earthquake")]
    inb, sub = assign_area(ev["lon"], ev["lat"], boundary)
    ev = ev[inb].copy()
    ev["sub"] = sub[inb]
    ev["period"] = ev["date"].dt.strftime("%Y-%m")
    ev["reviewed"] = ev["review"].str.lower().eq("final")
    as_of = ev["date"].max()
    _check(checks, "texnet_in_basin", len(ev) > 0 and as_of.year >= today.year - 1,
           f"{len(ev):,} events inside the EIA Permian outline; latest {as_of.date() if len(ev) else '—'}")
    if not len(ev):
        return {}, pd.DataFrame(), checks

    as_of_m = as_of.strftime("%Y-%m")
    months = pd.period_range(f"{start}-01", as_of_m, freq="M").strftime("%Y-%m")
    keys = [s["key"] for s in boundary["subbasins"]] + [OUTSIDE]
    t = pd.DataFrame({"period": months})
    t["status"] = np.where(t["period"] == as_of_m, "partial", "complete")
    for m, c in zip(sc["magnitude_classes"], SEIS_CLASSES):
        t["events_" + c] = t["period"].map(ev[ev["ml"] >= m].groupby("period").size()).fillna(0).astype(int)
    t["max_ml"] = t["period"].map(ev.groupby("period")["ml"].max())
    m2 = ev[ev["ml"] >= sc["magnitude_classes"][0]]
    for k in keys:
        t[f"ml2_{k}"] = t["period"].map(m2[m2["sub"] == k].groupby("period").size()).fillna(0).astype(int)
    rev = m2.groupby("period")["reviewed"].agg(["size", "sum"])
    t["unreviewed_pct"] = t["period"].map((1 - rev["sum"] / rev["size"]) * 100).fillna(0)
    t = _round_table(t, {"max_ml": 1, "unreviewed_pct": 1})

    # Annual summary
    ann = []
    for y in years:
        e = ev[ev["date"].dt.year == y]
        ann.append({"year": y, "complete": y < as_of.year,
                    **{"events_" + c: int((e["ml"] >= m).sum()) for m, c in zip(sc["magnitude_classes"], SEIS_CLASSES)},
                    "max_ml": _f(e["ml"].max(), 1),
                    "by_sub": {k: int(((e["ml"] >= sc["magnitude_classes"][0]) & (e["sub"] == k)).sum()) for k in keys}})

    # Rolling windows of complete months
    w = sc["window_months"]
    comp = t[t["status"] == "complete"]
    last, prev = comp.tail(w), comp.iloc[-2 * w:-w]
    window = {"months": w, "last": [last["period"].iloc[0], last["period"].iloc[-1]],
              "previous": [prev["period"].iloc[0], prev["period"].iloc[-1]] if len(prev) == w else None}
    for c in SEIS_CLASSES:
        window["last_" + c] = int(last["events_" + c].sum())
        window["previous_" + c] = int(prev["events_" + c].sum()) if len(prev) == w else None
        window["change_pct_" + c] = _f(_pct(window["last_" + c], window["previous_" + c]), 1)
    p0, p1 = pd.Period(window["last"][0], "M").start_time, pd.Period(window["last"][1], "M").end_time
    lw = ev[(ev["date"] >= p0) & (ev["date"] <= p1)]
    window["by_sub_ml2"] = {k: int(((lw["ml"] >= sc["magnitude_classes"][0]) & (lw["sub"] == k)).sum()) for k in keys}
    window["by_sub_ml3"] = {k: int(((lw["ml"] >= sc["magnitude_classes"][1]) & (lw["sub"] == k)).sum()) for k in keys}

    # Map points: ML >= map_min_magnitude, all years (derived map, the event list is not published as a dataset)
    mp = ev[ev["ml"] >= sc["map_min_magnitude"]].sort_values(["date", "time", "event_id"])
    points = {"date": mp["date"].dt.strftime("%Y-%m-%d").tolist(), "lat": [_f(v, 3) for v in mp["lat"]],
              "lon": [_f(v, 3) for v in mp["lon"]], "ml": [_f(v, 1) for v in mp["ml"]],
              "depth_km": [_f(v, 1) for v in mp["depth_km"]], "sub": mp["sub"].tolist(),
              "reviewed": mp["reviewed"].tolist()}

    big_m, days = cfg["alerts"]["seismic_large_magnitude"], cfg["alerts"]["seismic_recent_days"]
    recent = ev[ev["date"] > as_of - pd.Timedelta(days=days)]
    large = recent[recent["ml"] >= big_m].sort_values(["date", "time"])
    rm2 = recent[recent["ml"] >= sc["magnitude_classes"][0]]
    block = {
        "as_of": str(as_of.date()),
        "first_month": months[0],
        "annual": ann,
        "window": window,
        "points": points,
        "recent": {"days": days, "events_ml2": int(len(rm2)), "unreviewed_pct_ml2": _f((1 - rm2["reviewed"].mean()) * 100 if len(rm2) else 0, 1),
                   "large": [{"date": str(r.date.date()), "ml": _f(r.ml, 1), "sub": r.sub, "lat": _f(r.lat, 2), "lon": _f(r.lon, 2)}
                             for r in large.itertuples()]},
        "magnitude_classes": sc["magnitude_classes"],
        "magnitude": "Local magnitude (ML) as published by TexNet",
    }
    return block, t, checks


# ───────────────────────────── flaring ─────────────────────────────

def annual_production(permian_df: pd.DataFrame) -> pd.DataFrame:
    """Annual averages of Permian crude oil (M b/d) and marketed gas (Bcf/d) for complete years of non-forecast months."""
    p = permian_df.copy()
    p["year"] = pd.to_datetime(p["period"]).dt.year
    p = p[p["data_status"] != "forecast"]
    g = p.groupby("year").agg(months=("period", "size"), oil_mbd=("crude_oil_prod", "mean"),
                              gas_bcfd=("gas_marketed_prod", "mean"), est=("data_status", lambda s: (s == "estimate").any()))
    g = g[g["months"] == 12]
    g["days"] = [366 if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 365 for y in g.index]
    return g


def build_flaring(us: pd.DataFrame, boundary: dict, permian_df: pd.DataFrame, cfg: dict) -> tuple[dict, pd.DataFrame, list]:
    checks: list = []
    deg = cfg["area"]["grid_deg"]
    us = us.copy()
    for c in ("lat", "lon", "year", "volume_mcm"):
        us[c] = pd.to_numeric(us[c], errors="coerce")
    bad = us[["lat", "lon", "year", "volume_mcm"]].isna().any(axis=1)
    _check(checks, "flaring_fields", bad.mean() < 0.01, f"{int(bad.sum())} U.S. rows without coordinates, year or volume (dropped)")
    us = us[~bad]
    _check(checks, "flaring_non_negative", bool((us["volume_mcm"] >= 0).all()), "flared volumes are zero or positive")
    us["year"] = us["year"].astype(int)
    inb, sub = assign_area(us["lon"], us["lat"], boundary)
    pm = us[inb].copy()
    pm["sub"] = sub[inb]
    sites = pm["site"].nunique()
    _check(checks, "flaring_sites", sites >= cfg["checks"]["min_flare_sites"], f"{sites:,} flare locations inside the EIA Permian outline")
    last = int(us["year"].max())
    exp = cfg["sources"]["ggfr"]["last_year_expected"]
    _check(checks, "flaring_latest_year", last >= exp, f"latest year in the file: {last} (expected at least {exp})", level="warn")

    prod = annual_production(permian_df)
    conv = cfg["conversion"]["cubic_feet_per_cubic_meter"]
    rows = []
    for y in sorted(us["year"].unique()):
        a, u = pm[pm["year"] == y], us[us["year"] == y]
        vol, usv = a["volume_mcm"].sum(), u["volume_mcm"].sum()
        r = {"year": int(y), "volume_mcm": vol, "active_sites": int((a["volume_mcm"] > 0).sum()),
             "oil_field_share_pct": a.loc[a["field_type"].astype(str).str.upper() == "OIL", "volume_mcm"].sum() / vol * 100 if vol else None,
             "us_volume_mcm": usv, "share_us_pct": vol / usv * 100 if usv else None,
             "oil_mbd": None, "gas_bcfd": None, "intensity_m3_per_bbl": None, "flared_pct_of_marketed_gas": None,
             "production_status": None}
        if y in prod.index:
            pr = prod.loc[y]
            r.update(oil_mbd=pr["oil_mbd"], gas_bcfd=pr["gas_bcfd"],
                     intensity_m3_per_bbl=vol * 1e6 / (pr["oil_mbd"] * 1e6 * pr["days"]),
                     flared_pct_of_marketed_gas=(vol * 1e6 * conv / 1e9 / pr["days"]) / pr["gas_bcfd"] * 100,
                     production_status="estimate" if pr["est"] else "actual")
        for k in SUBBASIN_KEYS.values():
            r[f"volume_mcm_{k}"] = a.loc[a["sub"] == k, "volume_mcm"].sum()
        r[f"volume_mcm_{OUTSIDE}"] = a.loc[a["sub"] == OUTSIDE, "volume_mcm"].sum()
        rows.append(r)
    t = pd.DataFrame(rows)
    dec = {"volume_mcm": 3, "oil_field_share_pct": 1, "us_volume_mcm": 3, "share_us_pct": 2, "oil_mbd": 4, "gas_bcfd": 3,
           "intensity_m3_per_bbl": 3, "flared_pct_of_marketed_gas": 2}
    dec.update({c: 3 for c in t.columns if c.startswith("volume_mcm_")})
    t = _round_table(t, dec)
    _check(checks, "flaring_share_range", bool(t["share_us_pct"].between(0, 100).all()), "Permian share of U.S. flaring between 0 and 100%")

    # Map: flared volume per 0.1° cell and year
    pm["cx"], pm["cy"] = grid_cell(pm["lon"], deg), grid_cell(pm["lat"], deg)
    g = pm.groupby(["cx", "cy", "year"])["volume_mcm"].sum().unstack("year").fillna(0)
    g = g[(g > 0).any(axis=1)].sort_index()
    yrs = [int(c) for c in g.columns]
    grid = {"deg": deg, "lon": [float(x) for x in g.index.get_level_values(0)], "lat": [float(x) for x in g.index.get_level_values(1)],
            "years": yrs, "volume_mcm": {str(y): [_f(v, 2) for v in g[y]] for y in yrs}}
    block = {"years": [int(t["year"].min()), last], "latest_year": last, "sites_total": int(sites), "grid": grid}
    return block, t, checks


# ───────────────────────────── methane ─────────────────────────────

def _w_code(label: str) -> str:
    m = re.search(r"\[(98\.236\([^)\]]*\)(?:\([^)\]]*\))?)", str(label))
    return m.group(1) if m else ""


def _w_label(code: str, raw: str) -> str:
    if code in W_SOURCES:
        return W_SOURCES[code]
    if code.startswith("98.236(aa)"):
        return "Facility overview records"
    return re.sub(r"\s*\[.*$", "", str(raw)).strip() or "Unlabelled"


def build_methane(em: pd.DataFrame, ov: pd.DataFrame, permian_df: pd.DataFrame, cfg: dict) -> tuple[dict, pd.DataFrame, pd.DataFrame, list]:
    s = cfg["sources"]["epa_w"]
    checks: list = []
    em = em.copy()
    em = em[em["industry_segment"].astype(str).str.contains(s["segment"], case=False, na=False)]
    for c in ("reporting_year", "total_reported_ch4_emissions", "total_reported_co2_emissions", "total_reported_n2o_emissions"):
        em[c] = pd.to_numeric(em[c], errors="coerce")
    em = em.rename(columns={"total_reported_ch4_emissions": "ch4_t", "total_reported_co2_emissions": "co2_t",
                            "total_reported_n2o_emissions": "n2o_t", "reporting_year": "year"})
    neg = (em[["ch4_t", "co2_t", "n2o_t"]] < 0).any(axis=1)
    _check(checks, "ghgrp_non_negative", not neg.any(), f"{int(neg.sum())} rows with negative emissions")
    em = em[em["year"].notna() & (em["year"] >= s["first_year_with_basin"])].copy()
    em["year"] = em["year"].astype(int)
    blank = em[["ch4_t", "co2_t", "n2o_t"]].isna().any(axis=1)
    # Informational: Subpart W rows often leave a gas blank, so this is stated, not raised as a warning.
    _check(checks, "ghgrp_blank_emissions", True,
           f"{int(blank.sum())} of {len(em)} rows leave at least one gas blank; totals add the reported values only")
    lab = em["basin_associated_with_facility"].fillna("").astype(str)
    em["basin_code"] = lab.str.split(" - ").str[0].str.strip().str.upper()
    em["basin_name"] = lab.str.split(" - ", n=1).str[1].fillna("").str.strip()
    nob = em["basin_code"] == ""
    _check(checks, "ghgrp_basin_assigned", nob.mean() < 0.01, f"{int(nob.sum())} rows from {s['first_year_with_basin']} on without a basin")
    us_tot = em.groupby("year")[["ch4_t", "co2_t", "n2o_t"]].sum(min_count=1)
    em = em[~nob]

    # One name per basin code: the most frequent spelling in the latest year it appears (ties: alphabetical)
    names = {}
    for code, g in em.groupby("basin_code"):
        g = g[g["year"] == g["year"].max()]
        vc = g["basin_name"].str.title().value_counts()
        names[code] = sorted(vc[vc == vc.max()].index)[0]
    b = em.groupby(["year", "basin_code"]).agg(facilities=("facility_id", "nunique"), ch4_t=("ch4_t", _known_sum),
                                               co2_t=("co2_t", _known_sum), n2o_t=("n2o_t", _known_sum)).reset_index()
    b.insert(2, "basin", b["basin_code"].map(names))
    b["ch4_share_us_pct"] = b["ch4_t"] / b["year"].map(us_tot["ch4_t"]) * 100
    b["ch4_rank"] = b.groupby("year")["ch4_t"].rank(ascending=False, method="min", na_option="bottom").astype(int)
    b = b.sort_values(["year", "ch4_rank", "basin_code"], kind="stable").reset_index(drop=True)
    b = _round_table(b, {"ch4_t": 1, "co2_t": 1, "n2o_t": 3, "ch4_share_us_pct": 2})

    code = s["basin_code"]
    p = em[em["basin_code"] == code].copy()
    latest = int(p["year"].max()) if len(p) else None
    by_year = p.groupby("year")["ch4_t"].count()
    _check(checks, "ghgrp_permian_ch4_reported", bool((by_year > 0).all()),
           "every year has reported Permian CH4" if (by_year > 0).all()
           else "no CH4 value in " + ", ".join(str(y) for y in by_year[by_year == 0].index))
    nfac = int(p.loc[p["year"] == latest, "facility_id"].nunique()) if latest else 0
    _check(checks, "ghgrp_permian_facilities", nfac >= cfg["checks"]["min_ghgrp_permian_facilities"],
           f"{nfac} Permian (basin {code}) facilities reporting in {latest}")
    p["cfr"] = p["reporting_category"].map(_w_code)
    p["source"] = [_w_label(c, r) for c, r in zip(p["cfr"], p["reporting_category"])]
    src = p.groupby(["year", "source", "cfr"]).agg(facilities=("facility_id", "nunique"), ch4_t=("ch4_t", _known_sum),
                                                   co2_t=("co2_t", _known_sum), n2o_t=("n2o_t", _known_sum)).reset_index()
    src = src[(src[["ch4_t", "co2_t", "n2o_t"]].fillna(0) != 0).any(axis=1)]
    src = src.rename(columns={"cfr": "cfr_paragraph"}).sort_values(["year", "ch4_t", "source"], ascending=[True, False, True],
                                                                    kind="stable").reset_index(drop=True)
    src = _round_table(src, {"ch4_t": 1, "co2_t": 1, "n2o_t": 3})
    tot = b[b["basin_code"] == code].set_index("year")
    diff = (src.groupby("year")["ch4_t"].sum() - tot["ch4_t"]).abs().max()
    _check(checks, "ghgrp_sources_add_up", bool(diff < 1), f"emission sources add up to the basin total (largest gap {diff:.1f} t CH4)")

    # Reported oil (facility overview, production segment) vs EIA STEO Permian oil: reporting coverage
    ov = ov[ov["industry_segment"].astype(str).str.contains(s["segment"], case=False, na=False)].copy()
    ov["year"] = pd.to_numeric(ov["reporting_year"], errors="coerce")
    ov["oil_bbl"] = pd.to_numeric(ov["oil_prod_cal_year_for_sales"], errors="coerce")
    oil = ov.groupby("year")["oil_bbl"].sum(min_count=1)
    prod = annual_production(permian_df)
    annual = []
    for y in sorted(tot.index):
        r = tot.loc[y]
        prv = tot.loc[y - 1] if (y - 1) in tot.index else None
        days = 366 if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 365
        rep = oil.get(y)
        rep_mbd = rep / days / 1e6 if rep is not None and not pd.isna(rep) and rep > 0 else None
        eia = prod.loc[y, "oil_mbd"] if y in prod.index else None
        annual.append({"year": int(y), "facilities": int(r["facilities"]), "ch4_t": _f(r["ch4_t"], 0), "co2_t": _f(r["co2_t"], 0),
                       "n2o_t": _f(r["n2o_t"], 1), "ch4_change_pct": _f(_pct(r["ch4_t"], prv["ch4_t"]) if prv is not None else None, 1),
                       "us_ch4_t": _f(us_tot.loc[y, "ch4_t"], 0), "ch4_share_us_pct": _f(r["ch4_share_us_pct"], 1),
                       "ch4_rank": int(r["ch4_rank"]), "basins_reporting": int((b["year"] == y).sum()),
                       "reported_oil_mbd": _f(rep_mbd, 3), "eia_oil_mbd": _f(eia, 3),
                       "oil_coverage_pct": _f(rep_mbd / eia * 100 if rep_mbd and eia else None, 1)})
    top_basins = (b[b["year"] == latest].nsmallest(8, "ch4_rank")[["basin_code", "basin"]].values.tolist()) if latest else []
    block = {"latest_year": latest, "first_year": s["first_year_with_basin"], "basin_code": code, "annual": annual,
             "units": {"ch4_t": "metric tons of CH4", "co2_t": "metric tons of CO2", "n2o_t": "metric tons of N2O"},
             "top_basins": [{"code": c, "name": n} for c, n in top_basins]}
    return block, b, src, checks


# ───────────────────────────── injection (context) ─────────────────────────────

def build_injection(wells: pd.DataFrame, boundary: dict, cfg: dict) -> tuple[dict, pd.DataFrame, list]:
    checks: list = []
    deg = cfg["area"]["grid_deg"]
    nogeo = wells["lon"].isna() | wells["lat"].isna()
    _check(checks, "rrc_wells", len(wells) >= cfg["checks"]["min_rrc_wells"],
           f"{len(wells):,} injection/disposal records in the basin's bounding box")
    _check(checks, "rrc_geometry", nogeo.mean() < 0.02, f"{int(nogeo.sum())} records without a location (left out)", level="warn")
    wells = wells[~nogeo]
    inb, sub = assign_area(wells["lon"], wells["lat"], boundary)
    w = wells[inb].copy()
    w["sub"] = sub[inb]
    w["cx"], w["cy"] = grid_cell(w["lon"], deg), grid_cell(w["lat"], deg)
    g = w.groupby(["cx", "cy"]).size().sort_index()
    by_sub = {s["key"]: int((w["sub"] == s["key"]).sum()) for s in boundary["subbasins"]}
    by_sub[OUTSIDE] = int((w["sub"] == OUTSIDE).sum())
    block = {"wells_in_basin": int(len(w)), "by_sub": by_sub,
             "grid": {"deg": deg, "lon": [float(x) for x in g.index.get_level_values(0)],
                      "lat": [float(x) for x in g.index.get_level_values(1)], "wells": [int(v) for v in g.values]}}
    table = pd.DataFrame([{"sub": k, "wells": v} for k, v in by_sub.items()])
    return block, table, checks


def context_table(boundary: dict, seis: Optional[dict], inj: Optional[dict]) -> list[dict]:
    """Side by side, per sub-basin: area, injection/disposal locations (Texas), earthquakes. No ratios between them."""
    rows = []
    for s in boundary["subbasins"] + [{"key": OUTSIDE, "name": "Rest of the Permian outline", "area_km2": None}]:
        k = s["key"]
        area = s["area_km2"] if k != OUTSIDE else round(boundary["extent"]["area_km2"] - sum(x["area_km2"] for x in boundary["subbasins"]), 1)
        r = {"key": k, "name": s["name"], "area_km2": area,
             "injection_wells": (inj or {}).get("by_sub", {}).get(k),
             "ml2_last12": ((seis or {}).get("window") or {}).get("by_sub_ml2", {}).get(k),
             "ml3_last12": ((seis or {}).get("window") or {}).get("by_sub_ml3", {}).get(k),
             "ml2_since_start": sum(a["by_sub"].get(k, 0) for a in (seis or {}).get("annual", [])) if seis else None}
        r["ml2_last12_per_1000km2"] = _f(r["ml2_last12"] / area * 1000, 2) if r["ml2_last12"] is not None and area else None
        rows.append(r)
    return rows


# ───────────────────────────── alerts ─────────────────────────────

def _alert(aid, domain, level, title, rule, evidence, period, source, caution) -> dict:
    return {"id": aid, "domain": domain, "level": level, "title": title, "rule": rule, "evidence": evidence,
            "period": period, "source": source, "caution": caution}


SEIS_CAUTION = ("A change in counts describes where and when earthquakes were recorded. It does not identify a cause, "
                "and no earthquake is attributed to a particular well, operator or activity.")


def alerts_seismicity(b: dict, cfg: dict) -> list[dict]:
    a, out = cfg["alerts"], []
    w = b["window"]
    per = f"{w['last'][0]} to {w['last'][1]} vs {w['previous'][0]} to {w['previous'][1]}" if w.get("previous") else f"{w['last'][0]} to {w['last'][1]}"
    for c, m in zip(("ml2", "ml3"), b["magnitude_classes"][:2]):
        ch, last, prev = w.get("change_pct_" + c), w["last_" + c], w.get("previous_" + c)
        if ch is None or prev is None or max(last, prev) < a["seismic_min_events_for_change"]:
            lvl = "info"
            ev = f"{last} events with ML ≥ {m:.1f} in the last {w['months']} complete months" + (f" ({prev} in the previous {w['months']})" if prev is not None else "") + "; too few events to compare."
        else:
            lvl = "alert" if ch >= a["seismic_12m_change_alert_pct"] else ("watch" if ch >= a["seismic_12m_change_watch_pct"] else "ok")
            ev = f"{last} events with ML ≥ {m:.1f} in the last {w['months']} complete months vs {prev} in the previous {w['months']} ({ch:+.1f}%)."
        out.append(_alert(f"seis_12m_{c}", "seismicity", lvl, f"Earthquakes ML ≥ {m:.1f}, last {w['months']} months",
                          f"watch if the count rises ≥ {a['seismic_12m_change_watch_pct']}%, alert if ≥ {a['seismic_12m_change_alert_pct']}% "
                          f"(compared only when either period has ≥ {a['seismic_min_events_for_change']} events)", ev, per, "TexNet", SEIS_CAUTION))
    large = b["recent"]["large"]
    big = a["seismic_large_magnitude"]
    names = {v: k for k, v in SUBBASIN_KEYS.items()} | {OUTSIDE: "Permian outline, outside the sub-basins"}
    ev = ("; ".join(f"ML {e['ml']:.1f} on {e['date']} ({names.get(e['sub'], e['sub'])})" for e in large) + ".") if large else f"No earthquake with ML ≥ {big:.1f}."
    out.append(_alert("seis_large", "seismicity", "alert" if large else "ok", f"Earthquakes ML ≥ {big:.1f}, last {b['recent']['days']} days",
                      f"alert when the catalog has an event with ML ≥ {big:.1f} in the {b['recent']['days']} days to {b['as_of']}",
                      ev, f"to {b['as_of']}", "TexNet", SEIS_CAUTION))
    out.append(_alert("seis_review", "seismicity", "info", "Recent events still under review",
                      "share of ML ≥ 2.0 events in the last 90 days whose TexNet evaluation status is not 'final'",
                      f"{b['recent']['unreviewed_pct_ml2']:.1f}% of {b['recent']['events_ml2']} events not yet final; locations and magnitudes can change.",
                      f"to {b['as_of']}", "TexNet", "Automatic and preliminary solutions are revised by TexNet analysts."))
    return out


def alerts_flaring(b: dict, t: pd.DataFrame, cfg: dict) -> list[dict]:
    a, out = cfg["alerts"], []
    t = t.set_index("year")
    y = b["latest_year"]
    if y - 1 in t.index:
        ch = _pct(t.at[y, "volume_mcm"], t.at[y - 1, "volume_mcm"])
        lvl = "watch" if ch is not None and ch >= a["flaring_change_watch_pct"] else "ok"
        out.append(_alert("flare_yoy", "flaring", lvl, "Flared gas, year on year",
                          f"watch if the estimated volume rises ≥ {a['flaring_change_watch_pct']}% from the previous year",
                          f"{t.at[y, 'volume_mcm']:,.0f} million m³ in {y} vs {t.at[y - 1, 'volume_mcm']:,.0f} in {y - 1} ({ch:+.1f}%).",
                          str(y), "World Bank GFMR (VIIRS)", "Satellite estimates; annual totals can be revised when the source updates its method."))
    it = t["intensity_m3_per_bbl"].dropna()
    if len(it) >= 6:
        ly = int(it.index[-1])
        med = float(it.iloc[-6:-1].median())
        out.append(_alert("flare_intensity", "flaring", "watch" if it.iloc[-1] > med else "ok", "Flaring intensity",
                          "watch if flared gas per barrel of oil is above the median of the previous five years",
                          f"{it.iloc[-1]:.2f} m³ per barrel in {ly} vs a five-year median of {med:.2f}.", str(ly),
                          "World Bank GFMR (VIIRS) and EIA STEO",
                          "Indicative ratio: the flare outline (EIA geological basin) and the production region (EIA STEO counties) differ."))
    return out


def alerts_methane(b: dict, cfg: dict, today: date) -> list[dict]:
    a, out = cfg["alerts"], []
    last = b["annual"][-1]
    if last["ch4_change_pct"] is not None:
        lvl = "watch" if last["ch4_change_pct"] >= a["methane_change_watch_pct"] else "ok"
        out.append(_alert("ch4_yoy", "methane", lvl, "Reported methane, year on year",
                          f"watch if reported CH4 rises ≥ {a['methane_change_watch_pct']}% from the previous year",
                          f"{last['ch4_t']:,} t CH4 in {last['year']} ({last['ch4_change_pct']:+.1f}%), {last['facilities']} facilities.",
                          str(last["year"]), "EPA GHGRP Subpart W",
                          "Reported emissions are mostly calculated with emission factors and engineering equations; changes can reflect methods and reporting, not only emissions."))
    lag = today.year - b["latest_year"]
    out.append(_alert("ch4_vintage", "methane", "watch" if lag >= a["data_lag_years_watch"] + 1 else "info", "Age of the methane data",
                      "information: EPA publishes each reporting year in the autumn of the following year",
                      f"Latest reporting year available: {b['latest_year']} ({lag} years before {today.year}).", str(b["latest_year"]),
                      "EPA GHGRP Subpart W", "Recent years are not covered until the EPA publishes them."))
    return out


# ───────────────────────────── page summary ─────────────────────────────

SUMMARY_RE = re.compile(r"(<!--ENV_SUMMARY-->).*?(<!--/ENV_SUMMARY-->)", re.S)


def summary_html(payload: dict) -> str:
    parts = []
    s = payload.get("seismicity")
    if s:
        w = s["window"]
        parts.append(f"TexNet recorded {w['last_ml2']:,} earthquakes of local magnitude 2.0 or more and {w['last_ml3']:,} of 3.0 or more "
                     f"inside the EIA Permian Basin outline from {w['last'][0]} to {w['last'][1]}")
    f = payload.get("flaring")
    if f and f.get("annual"):
        r = f["annual"][-1]
        parts.append(f"satellite-estimated flared gas was {r['volume_mcm']:,.0f} million cubic metres in {r['year']}"
                     + (f" ({r['share_us_pct']:.0f}% of the U.S. total)" if r.get("share_us_pct") is not None else ""))
    m = payload.get("methane")
    if m and m.get("annual"):
        r = m["annual"][-1]
        parts.append(f"onshore production facilities reported {r['ch4_t']:,} metric tons of methane to the EPA for {r['year']}")
    txt = ("; ".join(parts) + ".") if parts else "No environmental data available."
    return ('<noscript><p class="noscript-summary">' + html.escape(txt[0].upper() + txt[1:])
            + " The interactive charts and maps need JavaScript. The data are on the "
            '<a href="open-data.html#permian-seismicity-monthly">Open data</a> page (CSV and JSON).</p></noscript>')


def _write_summary(payload: dict) -> None:
    if not PAGE.exists():
        return
    txt = PAGE.read_text(encoding="utf-8")
    new, n = SUMMARY_RE.subn(lambda m: m.group(1) + summary_html(payload) + m.group(2), txt)
    if n == 0:
        log.warning("%s has no ENV_SUMMARY markers; summary not written", PAGE)
    elif new != txt:
        _atomic_write(PAGE, new)


def _log_run(entry: dict) -> None:
    lines = OUT_LOG.read_text(encoding="utf-8").splitlines() if OUT_LOG.exists() else []
    lines.append(json.dumps(entry, ensure_ascii=False))
    _atomic_write(OUT_LOG, "\n".join(lines[-LOG_KEEP:]) + "\n")


def _write_js(payload: dict) -> None:
    _atomic_write(OUT_JS, "window.PERMIAN_ENV = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n")


def _records(df: pd.DataFrame) -> list[dict]:
    return [{k: (None if (isinstance(v, float) and not np.isfinite(v)) else (v.item() if hasattr(v, "item") else v))
             for k, v in r.items()} for r in df.to_dict(orient="records")]


def sources_payload(cfg: dict) -> list[dict]:
    keys = ["texnet", "ggfr", "epa_w", "rrc", "eia_boundary", "eia_steo"]
    return [{"id": k, **{f: cfg["sources"][k].get(f) for f in ("name", "short", "url", "license", "license_url", "license_note",
                                                                 "terms", "citation", "attribution", "not_used", "uic_note")}}
            for k in keys]


LIMITATIONS = [
    "Area: the EIA Permian Basin outline (geological, 2017). It is not the same as the EIA STEO 'Permian region' (a list of counties) used for production elsewhere in this site.",
    "Seismicity: TexNet locates earthquakes mainly in Texas. Events in the New Mexico part of the basin are included only where TexNet locates them; the catalog is not complete there.",
    "Seismicity: the network grew from 2017, so the smallest magnitudes detected (completeness) improved over time. Recent events can still be automatic or preliminary solutions.",
    "Injection: the Texas Railroad Commission layer gives locations of injection and disposal wells, without volumes, pressures, depths or dates, and mixes disposal with enhanced-recovery injection. New Mexico wells are not included. Monthly injection volumes are not yet integrated.",
    "Flaring: annual satellite estimates (VIIRS) by flare location; small or intermittent flares can be missed, and a location can group several flares. No monthly data are used because the monthly product now requires a licence.",
    "Methane: GHGRP covers facilities above 25,000 t CO2e per year and only the onshore production segment carries a basin. Gathering and boosting, processing and transmission are not included. Values are calculated by operators with EPA methods (mostly emission factors), not measured by this project.",
    "Methane: the EPA publishes each year with a lag of about ten months; the latest year shown can be two or more years old.",
]


# ───────────────────────────── run ─────────────────────────────

def _component(name: str, prev: Optional[dict], fn, started: str) -> tuple[Optional[dict], Optional[list], str, Optional[str], list]:
    """Runs one component. Returns (block, tables, outcome, reason, checks); on failure, the previous block."""
    checks: list = []
    try:
        block, tables, checks = fn()
        failed = [c["check"] for c in checks if c["status"] == "fail"]
        if not failed and block:
            return block, tables, "published", None, checks
        reason = "input failed checks: " + ", ".join(failed) if failed else "no data"
    except (SourceError, InputError) as e:
        reason = str(e)
    except Exception as e:  # noqa: BLE001 — one broken source must not stop the other components
        log.exception("component %s failed", name)
        reason = f"{type(e).__name__}: {e}"
    old = (prev or {}).get(name)
    if old:
        old = {**old, "kept_previous": {"at": started, "reason": reason}}
        return old, None, "kept_previous", reason, checks
    return None, None, "failed", reason, checks


def run(cfg: Optional[dict] = None, today: Optional[date] = None) -> dict:
    cfg = cfg or load_config()
    today = today or datetime.now(timezone.utc).date()
    started = _now()
    prev = _read_json(OUT_JSON)
    record = {"stage": "environment", "started_at": started, "outcome": None, "components": {}}
    try:
        boundary = load_boundary(cfg)
        permian_df = pd.read_csv(PERMIAN_CSV)
    except (InputError, OSError) as e:
        record.update(outcome="kept_previous" if prev else "failed", reason=str(e), finished_at=_now())
        _log_run(record)
        log.warning("Environmental module not updated: %s", e)
        return record

    def seis():
        b, t, c = build_seismicity(fetch_texnet(cfg, today), boundary, cfg, today)
        if b:
            b["monthly"] = {c: [None if pd.isna(v) else (v.item() if hasattr(v, "item") else v) for v in t[c]] for c in t.columns}
            b["alerts"] = alerts_seismicity(b, cfg)
        return b, {OUT_SEIS: t}, c

    def flare():
        b, t, c = build_flaring(fetch_ggfr(cfg), boundary, permian_df, cfg)
        b["annual"] = _records(t)
        b["alerts"] = alerts_flaring(b, t, cfg)
        return b, {OUT_FLARE: t}, c

    def meth():
        em, ov = fetch_epa(cfg)
        b, bt, st, c = build_methane(em, ov, permian_df, cfg)
        ly = b["latest_year"]
        b["sources_latest"] = _records(st[st["year"] == ly][["source", "cfr_paragraph", "facilities", "ch4_t", "co2_t", "n2o_t"]])
        top = list(st[st["year"] == ly].nlargest(6, "ch4_t")["source"])
        b["sources_series"] = {"years": sorted(int(y) for y in st["year"].unique()), "top": top,
                               "ch4_t": {s: [_f(st[(st["year"] == y) & (st["source"] == s)]["ch4_t"].sum(min_count=1), 0) for y in sorted(st["year"].unique())] for s in top},
                               "other_ch4_t": [_f(st[(st["year"] == y) & (~st["source"].isin(top))]["ch4_t"].sum(min_count=1), 0) for y in sorted(st["year"].unique())]}
        codes = [x["code"] for x in b["top_basins"]]
        b["basins_series"] = {"years": sorted(int(y) for y in bt["year"].unique()),
                              "basins": [{"code": cd, "name": next(x["name"] for x in b["top_basins"] if x["code"] == cd),
                                          "ch4_t": [_f(bt[(bt["year"] == y) & (bt["basin_code"] == cd)]["ch4_t"].sum(min_count=1), 0)
                                                    for y in sorted(bt["year"].unique())]} for cd in codes]}
        b["basins_latest"] = _records(bt[bt["year"] == ly][["basin_code", "basin", "facilities", "ch4_t", "co2_t", "n2o_t", "ch4_share_us_pct", "ch4_rank"]])
        b["alerts"] = alerts_methane(b, cfg, today)
        return b, {OUT_CH4: bt, OUT_CH4_SRC: st}, c

    def inj():
        b, t, c = build_injection(fetch_rrc(cfg, boundary), boundary, cfg)
        return b, {}, c

    blocks, tables, checks, fps = {}, {}, {}, {}
    for name, fn in zip(COMPONENTS, (seis, flare, meth, inj)):
        b, tb, outcome, reason, ch = _component(name, prev, fn, started)
        record["components"][name] = {"outcome": outcome, "reason": reason}
        checks[name] = ch if outcome == "published" else ((prev or {}).get("checks", {}).get(name) or ch)
        if b:
            blocks[name] = b
        if tb:
            tables.update(tb)
            fps[name] = hashlib.sha256("".join(fingerprint(t) for t in tb.values()).encode()).hexdigest()[:16] if tb else None
        if name == "injection" and outcome == "published":
            fps[name] = hashlib.sha256(json.dumps(b["grid"], sort_keys=True).encode()).hexdigest()[:16]
        if outcome != "published" and prev and (prev.get("fingerprints") or {}).get(name):
            fps[name] = prev["fingerprints"][name]
        log.info("component %s: %s%s", name, outcome, f" ({reason})" if reason else "")

    if not blocks:
        record.update(outcome="failed", reason="no component could be built", finished_at=_now())
        _log_run(record)
        return record

    published = [n for n, c in record["components"].items() if c["outcome"] == "published"]
    unchanged = bool(prev) and prev.get("fingerprints") == fps and all(not blocks[n].get("kept_previous") for n in blocks)
    alerts = [a for n in COMPONENTS for a in (blocks.get(n) or {}).get("alerts", [])]
    status = "fail" if any(c["status"] == "fail" for cs in checks.values() for c in cs) else \
             ("warn" if any(c["status"] == "warn" for cs in checks.values() for c in cs) else "pass")
    payload = {
        "module": "environment",
        "version": 1,
        "generated_at": prev["generated_at"] if unchanged else _now(),
        "fingerprints": fps,
        "components": record["components"],
        "area": {"name": boundary["name"], "source": boundary["source"], "extent_area_km2": boundary["extent"]["area_km2"],
                 "extent": boundary["extent"]["rings"],
                 "subbasins": [{k: s[k] for k in ("key", "name", "area_km2", "rings")} for s in boundary["subbasins"]],
                 "map_lon": cfg["area"]["map_lon"], "map_lat": cfg["area"]["map_lat"]},
        **blocks,
        "context": context_table(boundary, blocks.get("seismicity"), blocks.get("injection")),
        "alerts": alerts,
        "checks": checks,
        "checks_status": status,
        "sources": sources_payload(cfg),
        "limitations": LIMITATIONS,
        "guardrails": GUARDRAILS,
        "last_attempt": {"at": prev["last_attempt"]["at"] if unchanged and prev.get("last_attempt") else started,
                         "outcome": "published" if published else "kept_previous",
                         "reason": ", ".join(f"{n} {c['outcome']}" for n, c in record["components"].items())},
    }
    for path, t in tables.items():
        _atomic_write(path, t.to_csv(index=False, na_rep=""))
    _atomic_write(OUT_JSON, json.dumps(payload, ensure_ascii=False, indent=1))
    _write_js(payload)
    _write_summary(payload)
    record.update(outcome="unchanged" if unchanged else ("published" if published else "kept_previous"),
                  fingerprints=fps, finished_at=_now())
    _log_run(record)
    log.info("Environmental module %s (%s)", record["outcome"], payload["last_attempt"]["reason"])
    return record


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if len(argv) == 2 and argv[0] == "--boundary":
        cfg = load_config()
        b = boundary_from_zip(Path(argv[1]), {k: cfg["sources"]["eia_boundary"][k] for k in ("name", "url", "download", "license")})
        _atomic_write(Path(cfg["area"]["boundary_file"]), json.dumps(b, ensure_ascii=False, separators=(",", ":")) + "\n")
        log.info("boundary written to %s", cfg["area"]["boundary_file"])
        return 0
    rec = run()
    # 0 = published, unchanged or previous output kept; 1 = nothing could be built at all.
    return 0 if rec["outcome"] in ("published", "unchanged", "kept_previous") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
