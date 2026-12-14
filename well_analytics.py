"""
Well-level production analytics — monthly production of individual Permian wells,
well performance indicators and Arps decline curves, for New Mexico and Texas.

Sources (public; terms in well_analytics_config.json and METHODOLOGY.md §6d)
  New Mexico  GO-TECH (Petroleum Recovery Research Center, NM Tech), built from the NM Oil
              Conservation Division C-115 monthly reports, which are filed per well completion
              with oil, gas AND water volumes and days produced.
                - PermianBasin.zip: every well of the four Permian counties (Eddy, Lea, Chaves,
                  Roosevelt) with operator, pool, location and annual volumes of the last
                  three years (Microsoft Access file, read with mdbtools' mdb-export).
                - single_1.aspx: the full monthly history of one well (HTML table).
              The OCD's own bulk files sit on an anonymous FTP server that could not be reached
              where this module was built; they are documented and not used.
  Texas       Railroad Commission of Texas, Production Data Query dump (PDQ_DSV.zip, ~3.7 GB,
              monthly). Texas reports production BY LEASE, not by well (gas leases hold one
              well; oil leases one or more). Only oil leases with exactly one well completion
              are analysed as wells ("single-well leases"); PDQ has no water volumes.
              Well locations: RRC public GIS layer "Well Locations" (by API number).

Normalised structure (data/processed/wells_header.csv + wells_monthly.csv)
  well_id, state, record_type (well | single-well lease), api, name, operator, formation
  (grouped from the pool or field name), pool_field, county, lat, lon, first_month, ...
  and per month: oil_bbl, gas_mcf, water_bbl (NM only), days (NM only).

Selection
  A deterministic, documented sample per state (cohort of oil wells that began producing
  in a fixed window, ordered by SHA-256 of the identifier, first N): no well is chosen by
  its result. Rankings and the map use every record of the last complete year.

Rules
  * No filling: a month that was not reported is absent, never estimated. Months after
    the last complete reporting month (see completeness) are left out.
  * Decline curves are fitted on real monthly data, validated on held-out months, and every
    projection beyond the data is labelled with its assumptions and horizon.
  * A source that fails or fails a blocking check keeps the previous output of its state.
  * The run does nothing when neither source changed since the last build (no repeated ETL).

    python well_analytics.py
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
import shutil
import subprocess
import sys
import time
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
import requests

from environment import (UA, InputError, SourceError, _atomic_write, _check, _f, _read_json, assign_area,
                         fingerprint, grid_cell, load_boundary)

log = logging.getLogger("well_analytics")

CONFIG = Path("well_analytics_config.json")
PERMIAN_CSV = Path("data/processed/permian.csv")
RAW = Path("data/raw/wells")
OUT_HEADER = Path("data/processed/wells_header.csv")
OUT_MONTHLY = Path("data/processed/wells_monthly.csv")
OUT_DCA = Path("data/processed/wells_dca.csv")
OUT_JSON = Path("data/processed/well_analytics.json")
OUT_LOG = Path("data/processed/well_analytics_log.jsonl")
OUT_JS = Path("docs/well_production.js")
PAGE = Path("docs/well-production.html")
LOG_KEEP = 300
STATES = ["new_mexico", "texas"]
STATE_NAME = {"new_mexico": "New Mexico", "texas": "Texas"}
MODELS = ["exponential", "hyperbolic", "harmonic"]
DAYS_PER_MONTH = 30.4375  # average calendar days, used only to turn projected rates into volumes

GUARDRAILS = [
    "No filling: a month that was not reported is absent and is never estimated; wells without enough history get no value.",
    "Texas data are leases. Only oil leases with exactly one well completion are treated as wells; multi-well leases are left out of well-level results.",
    "Decline curves describe the observed months. Projections are limited to 12 months, use the fitted model unchanged, and are labelled as projections.",
    "Samples are chosen by a hash of the identifier, never by results, so they are not a ranking of the best wells.",
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_config(path: Path = CONFIG) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _get(url: str, timeout: int = 120, tries: int = 4, data: Optional[dict] = None,
         session: Optional[requests.Session] = None) -> requests.Response:
    s = session or requests
    err = None
    for i in range(tries):
        try:
            r = (s.post(url, data=data, timeout=timeout, headers={"User-Agent": UA}) if data is not None
                 else s.get(url, timeout=timeout, headers={"User-Agent": UA}))
            if r.status_code == 200 and r.content:
                return r
            err = f"HTTP {r.status_code}"
            if r.status_code in (400, 401, 403, 404):
                break
        except requests.RequestException as e:
            err = type(e).__name__
            # The published reason stays short; the workflow log keeps the cause.
            log.warning("Attempt %d of %d failed for %s: %r", i + 1, tries, url.split("?")[0], e)
        time.sleep(min(2 ** i * 2, 20))
    raise SourceError(f"{url.split('?')[0]}: {err}")


def _fresh(p: Path, days: float) -> bool:
    return p.exists() and time.time() - p.stat().st_mtime < days * 86400


def _write_bytes(p: Path, data: bytes) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, p)


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _ym(y, m) -> str:
    return f"{int(y):04d}-{int(m):02d}"


def _ym_add(ym: str, k: int) -> str:
    y, m = int(ym[:4]), int(ym[5:7]) - 1 + k
    return _ym(y + m // 12, m % 12 + 1)


def _ym_diff(a: str, b: str) -> int:
    """Months from b to a."""
    return (int(a[:4]) - int(b[:4])) * 12 + int(a[5:7]) - int(b[5:7])


def _days_in(ym: str) -> int:
    y, m = int(ym[:4]), int(ym[5:7])
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    return (nxt - date(y, m, 1)).days


def formation_of(name: str, rules: list) -> str:
    """Formation group from a NM pool or a Texas field name (keyword rules, first match wins)."""
    u = (name or "").strip().upper()
    if not u:
        return "Not reported"
    for key, group in rules:
        if key in u:
            return group
    return "Other"


def completeness_cutoff(last_months: pd.Series, lookback: int, min_ratio: float) -> Optional[str]:
    """Latest month M where the records still reporting in M are at least min_ratio of those reporting
    `lookback` months earlier. last_months holds each record's last reported month (YYYY-MM)."""
    s = last_months.dropna().astype(str)
    if s.empty:
        return None
    m = s.max()
    for _ in range(36):
        ref = (s >= _ym_add(m, -lookback)).sum()
        if ref and (s >= m).sum() / ref >= min_ratio:
            return m
        m = _ym_add(m, -1)
    return None


# ───────────────────────────── New Mexico ─────────────────────────────

MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                      "September", "October", "November", "December"], 1)}
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S)


def parse_gotech_well(page: str, api: str) -> pd.DataFrame:
    """Monthly table of one well (one block per year and pool) → api, pool, month, oil, gas, water, days."""
    rows = []
    for blk in re.split(r"<b>Year:\s*", page)[1:]:
        y = re.match(r"(\d{4})", blk)
        if not y:
            continue
        pool = re.search(r"Pool Name:\s*(.*?)</b>", blk, re.S)
        pool = html.unescape(pool.group(1)).strip() if pool else ""
        for tr in blk.split("<tr>"):
            c = [re.sub(r"<[^>]+>|&nbsp;", "", x).strip() for x in _CELL.findall(tr)]
            if len(c) >= 5 and c[0] in MONTHS:
                vals = [int(float(v.replace(",", "") or 0)) for v in c[1:5]]
                rows.append((api, pool, _ym(y.group(1), MONTHS[c[0]]), *vals))
    return pd.DataFrame(rows, columns=["api", "pool", "month", "oil_bbl", "gas_mcf", "water_bbl", "days"])


def gotech_status(cfg: dict) -> str:
    """'Last updated on MM/DD/YYYY' of the GO-TECH production database (used as the NM source version)."""
    t = _get(cfg["sources"]["gotech"]["url"] + "Petroleum_Data/General.aspx", timeout=60).text
    m = re.search(r"Last updated on\s*([0-9/]+)", t)
    if not m:
        raise SourceError("GO-TECH: database status not found")
    return m.group(1)


def fetch_nm_wells(cfg: dict) -> pd.DataFrame:
    """Every well of the GO-TECH Permian file (Access database inside a zip)."""
    s = cfg["sources"]["gotech"]
    p = RAW / "PermianBasin.zip"
    if not _fresh(p, cfg["new_mexico"]["wells_cache_days"]):
        _write_bytes(p, _get(s["wells_zip"], timeout=600).content)
    if not shutil.which("mdb-export"):
        raise SourceError("mdb-export (mdbtools) is not installed; it is needed to read the GO-TECH Access file")
    with zipfile.ZipFile(p) as z:
        name = next((n for n in z.namelist() if n.lower().endswith(".mdb")), None)
        if not name:
            raise SourceError("GO-TECH: no .mdb file in PermianBasin.zip")
        mdb = RAW / "PermianBasin.mdb"
        _write_bytes(mdb, z.read(name))
    tables = subprocess.run(["mdb-tables", "-1", str(mdb)], capture_output=True, text=True, check=True).stdout.split()
    if not tables:
        raise SourceError("GO-TECH: the Access file holds no table")
    out = subprocess.run(["mdb-export", str(mdb), tables[0]], capture_output=True, text=True, check=True).stdout
    return pd.read_csv(io.StringIO(out), dtype={"API": str, "OGRID_CDE": str, "PRODUCING_POOLID": str}, low_memory=False)


def nm_header(raw: pd.DataFrame, cfg: dict, boundary: dict) -> pd.DataFrame:
    """Normalised header of every NM well (one row per API)."""
    d = raw.copy()
    spud = pd.to_datetime(d["SPUD_DATE"], format="%m/%d/%y %H:%M:%S", errors="coerce")
    spud = spud.where(spud.dt.year <= datetime.now(timezone.utc).year, spud - pd.DateOffset(years=100))  # two-digit years
    annual = sorted({int(m.group(1)) for c in d.columns if (m := re.match(r"oil_prod_(\d{4})$", c))})
    h = pd.DataFrame({
        "well_id": "NM-" + d["API"].str.strip(),
        "state": "NM",
        "record_type": "well",
        "api": d["API"].str.strip(),
        "name": d["WELL_NAME"].fillna("").str.strip(),
        "operator": d["OPERATOR"].fillna("").str.strip(),
        "operator_id": d["OGRID_CDE"].fillna("").str.strip(),
        "pool_field": d["ONE_PRODUCING_POOL_NAME"].fillna("").str.strip(),
        "county": d["COUNTY"].fillna("").str.strip(),
        "lat": pd.to_numeric(d["LATITUDE"], errors="coerce"),
        "lon": pd.to_numeric(d["LONGITUDE"], errors="coerce"),
        "well_type": d["WELL_TYPE"].fillna("").str.strip(),
        "status": d["COMPL_STATUS"].fillna("").str.strip(),
        "spud_date": spud.dt.strftime("%Y-%m-%d"),
        "last_reported": d["LAST_PROD_INJ"].fillna("").astype(str).str.strip().replace("", None),
        "completions": pd.to_numeric(d["NBR_COMPLS"], errors="coerce"),
    })
    h["formation"] = h["pool_field"].map(lambda x: formation_of(x, cfg["formations"]))
    for y in annual:
        for k, c in (("oil_bbl", "oil_prod"), ("gas_mcf", "gas_prod"), ("water_bbl", "water_prod")):
            h[f"{k}_{y}"] = pd.to_numeric(d[f"{c}_{y}"], errors="coerce")
    ok = h["lat"].notna() & h["lon"].notna()
    inb = np.zeros(len(h), bool)
    inb[ok.values] = assign_area(h.loc[ok, "lon"], h.loc[ok, "lat"], boundary)[0]
    h["in_basin"] = inb
    return h.drop_duplicates("well_id").reset_index(drop=True)


def nm_sample(h: pd.DataFrame, cfg: dict) -> list[str]:
    c = cfg["new_mexico"]
    m = (h["well_type"] == c["well_type"]) & h["in_basin"] & h["spud_date"].between(c["spud_from"], c["spud_to"])
    ids = h.loc[m, "api"].tolist()
    return sorted(ids, key=_sha)[: c["sample_size"]]


def fetch_nm_monthly(apis: list[str], cfg: dict, year: int, version: str) -> tuple[pd.DataFrame, dict]:
    """Monthly history of each sampled well. One request per well, cached per GO-TECH database version."""
    c, s = cfg["new_mexico"], cfg["sources"]["gotech"]
    cache = RAW / "nm_monthly"
    session = requests.Session()
    frames, failed, fetched = [], [], 0
    tag = re.sub(r"\W", "", version)
    for api in apis:
        p = cache / f"{api}_{tag}.csv"
        if p.exists():
            frames.append(pd.read_csv(p, dtype={"api": str}))
            continue
        try:
            page = _get(s["well_page"].format(api=api, year=year), timeout=90, tries=3, session=session).text
        except SourceError:
            failed.append(api)
            continue
        df = parse_gotech_well(page, api)
        p.parent.mkdir(parents=True, exist_ok=True)
        for old in cache.glob(f"{api}_*.csv"):
            old.unlink()
        _atomic_write(p, df.to_csv(index=False))
        frames.append(df)
        fetched += 1
        time.sleep(c["pause_s"])
    m = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["api", "pool", "month", "oil_bbl", "gas_mcf", "water_bbl", "days"])
    return m, {"requested": len(apis), "parsed": len(apis) - len(failed), "fetched": fetched, "failed": failed[:20]}


def nm_monthly_wells(m: pd.DataFrame, h: pd.DataFrame, cutoff: str) -> pd.DataFrame:
    """Sum the pools (completions) of each well and keep reported months only.

    GO-TECH prints 0 for every month of a year block, including months before the first
    report and after the last one. Months before the first non-zero volume and after the
    well's last reported month (or the completeness cutoff) are dropped; zeros in between
    are kept as reported zeros (shut-in or no production)."""
    if m.empty:
        return pd.DataFrame(columns=["well_id", "month", "oil_bbl", "gas_mcf", "water_bbl", "days"])
    g = m.groupby(["api", "month"], as_index=False)[["oil_bbl", "gas_mcf", "water_bbl", "days"]].sum()
    last = h.set_index("api")["last_reported"]
    out = []
    for api, w in g.groupby("api", sort=True):
        w = w.sort_values("month")
        prod = (w["oil_bbl"] + w["gas_mcf"] + w["water_bbl"]) > 0
        if not prod.any():
            continue
        first = w.loc[prod, "month"].iloc[0]
        lr = last.get(api)
        end = min(cutoff, lr) if isinstance(lr, str) and lr else cutoff
        w = w[(w["month"] >= first) & (w["month"] <= end)]
        out.append(w.assign(well_id="NM-" + api))
    r = pd.concat(out, ignore_index=True) if out else pd.DataFrame()
    return r[["well_id", "month", "oil_bbl", "gas_mcf", "water_bbl", "days"]]


# ───────────────────────────── Texas ─────────────────────────────

def rrc_listing(cfg: dict, session: requests.Session) -> tuple[dict, str]:
    """File name, size and date of the PDQ dump on the RRC GoDrive page (the Texas source version)."""
    r = _get(cfg["sources"]["rrc_pdq"]["download"], timeout=60, session=session)
    t = r.text
    name = re.search(r"(PDQ_DSV\.zip)", t)
    if not name:
        raise SourceError("RRC GoDrive: PDQ_DSV.zip not listed")
    cells = [html.unescape(re.sub(r"<[^>]+>", " ", x)).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", t, re.S)]
    cells = [re.sub(r"\s+", " ", x) for x in cells if x.strip()]
    size = next((x for x in cells if re.fullmatch(r"[\d.,]+ ?[KMG]B", x)), "")
    when = next((x for x in cells if re.search(r"\d{1,2}/\d{1,2}/\d{2,4}", x)), "")
    vs = re.search(r'name="javax.faces.ViewState"[^>]*value="([^"]*)"', t)
    aid = re.search(r"addSubmitParam\('fileList',\{'(fileTable:0:[^']+)'", t)
    if not (vs and aid):
        raise SourceError("RRC GoDrive: download control not found")
    return {"file": name.group(1), "size": size, "date": when, "_vs": html.unescape(vs.group(1)), "_aid": aid.group(1)}, r.url


def fetch_pdq(cfg: dict, listing: dict, session: requests.Session) -> Path:
    """Downloads PDQ_DSV.zip (~3.7 GB) through the GoDrive form, unless the cached copy is recent."""
    p = RAW / "PDQ_DSV.zip"
    if _fresh(p, cfg["texas"]["cache_days"]) and zipfile.is_zipfile(p):
        return p
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".zip.tmp")
    data = {"fileList_SUBMIT": "1", "javax.faces.ViewState": listing["_vs"], listing["_aid"]: listing["_aid"], "fileTable_selection": ""}
    url = "https://mft.rrc.texas.gov/webclient/godrive/PublicGoDrive.xhtml"
    try:
        with session.post(url, data=data, stream=True, timeout=300, headers={"User-Agent": UA}) as r:
            if r.status_code != 200 or "PDQ_DSV" not in r.headers.get("Content-Disposition", ""):
                raise SourceError(f"RRC PDQ download: HTTP {r.status_code}")
            size = int(r.headers.get("Content-Length") or 0)
            n = 0
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
                    n += len(chunk)
        if size and n != size:
            raise SourceError(f"RRC PDQ download incomplete ({n} of {size} bytes)")
    except requests.RequestException as e:
        raise SourceError(f"RRC PDQ download: {type(e).__name__}") from e
    if not zipfile.is_zipfile(tmp):
        raise SourceError("RRC PDQ download is not a zip file")
    os.replace(tmp, p)
    return p


def _dsv(z: zipfile.ZipFile, name: str, usecols: list, chunks: bool = False, **kw):
    f = z.open(name)
    return pd.read_csv(io.TextIOWrapper(f, encoding="latin-1", newline=""), sep="}", usecols=usecols, dtype=str,
                       quoting=csv.QUOTE_NONE, chunksize=2_000_000 if chunks else None, **kw)


def extract_pdq(zpath: Path, cfg: dict) -> dict:
    """Reads the parts of the PDQ dump this module needs.

    district codes   GP_DISTRICT maps the internal DISTRICT_NO (e.g. '09') to the district name ('7C').
    completions      OG_WELL_COMPLETION: wells (API) of each lease in the Permian districts.
    leases           OG_LEASE_CYCLE: monthly oil and casinghead gas of the oil leases in those
                     districts since texas.min_year, with operator and field names."""
    t = cfg["texas"]
    with zipfile.ZipFile(zpath) as z:
        names = {n.split("/")[-1].replace("_DATA_TABLE.dsv", ""): n for n in z.namelist()}
        for need in ("GP_DISTRICT", "GP_DATE_RANGE_CYCLE", "OG_WELL_COMPLETION", "OG_LEASE_CYCLE"):
            if need not in names:
                raise SourceError(f"RRC PDQ: table {need} not found in the dump")
        dist = _dsv(z, names["GP_DISTRICT"], ["DISTRICT_NO", "DISTRICT_NAME"])
        codes = set(dist.loc[dist["DISTRICT_NAME"].str.strip().isin(t["districts"]), "DISTRICT_NO"].str.strip())
        if len(codes) != len(t["districts"]):
            raise InputError(f"RRC PDQ: district names {t['districts']} not all found in GP_DISTRICT")
        rng = _dsv(z, names["GP_DATE_RANGE_CYCLE"], None).iloc[0].to_dict()
        wc = _dsv(z, names["OG_WELL_COMPLETION"], ["OIL_GAS_CODE", "DISTRICT_NO", "LEASE_NO", "WELL_NO", "API_COUNTY_CODE",
                                                    "API_UNIQUE_NO", "COUNTY_NAME", "DISTRICT_NAME"])
        wc = wc[wc["DISTRICT_NO"].str.strip().isin(codes)].copy()
        cols = ["OIL_GAS_CODE", "DISTRICT_NO", "LEASE_NO", "CYCLE_YEAR", "CYCLE_YEAR_MONTH", "OPERATOR_NO", "FIELD_NO",
                "LEASE_OIL_PROD_VOL", "LEASE_CSGD_PROD_VOL", "LEASE_COND_PROD_VOL", "LEASE_GAS_PROD_VOL",
                "DISTRICT_NAME", "LEASE_NAME", "OPERATOR_NAME", "FIELD_NAME"]
        # 13 GB uncompressed: filter on raw bytes first (district code is the 2nd field, year the 4th),
        # then parse only the kept lines.
        bcodes = {c.encode() for c in codes}
        miny = str(t["min_year"]).encode()
        keep, earlier = [], set()
        with z.open(names["OG_LEASE_CYCLE"]) as f:
            header = f.readline()
            oil_i = header.decode("latin-1").split("}").index("LEASE_OIL_PROD_VOL")
            for line in f:
                if line[2:4] in bcodes and line[1:2] == b"}" and line[4:5] == b"}":
                    parts = line.split(b"}", oil_i + 1)
                    if parts[3] >= miny:
                        keep.append(line)
                    elif parts[0] == b"O" and parts[oil_i].strip() not in (b"", b"0"):
                        earlier.add((parts[1].decode(), parts[2].decode().strip()))  # oil before min_year
        name_of = dict(zip(dist["DISTRICT_NO"].str.strip(), dist["DISTRICT_NAME"].str.strip()))
        earlier = {f"{name_of[c]}-{n}" for c, n in earlier}
        lc = pd.read_csv(io.BytesIO(header + b"".join(keep)), sep="}", usecols=cols, dtype=str, encoding="latin-1",
                         quoting=csv.QUOTE_NONE)
        del keep
    for c in ("LEASE_OIL_PROD_VOL", "LEASE_CSGD_PROD_VOL", "LEASE_COND_PROD_VOL", "LEASE_GAS_PROD_VOL"):
        lc[c] = pd.to_numeric(lc[c], errors="coerce")
    for d in (wc, lc):
        for c in d.columns:
            if pd.api.types.is_string_dtype(d[c]):
                d[c] = d[c].str.strip()
    return {"range": rng, "completions": wc, "leases": lc, "oil_before_min_year": earlier}


def tx_tables(pdq: dict, cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Lease header and monthly table for oil leases with exactly one well completion."""
    wc, lc = pdq["completions"], pdq["leases"]
    code = cfg["texas"]["oil_gas_code"]
    wc = wc[wc["OIL_GAS_CODE"] == code].copy()
    wc["lease_id"] = wc["DISTRICT_NAME"] + "-" + wc["LEASE_NO"]
    wc["api"] = "42" + wc["API_COUNTY_CODE"].str.zfill(3) + wc["API_UNIQUE_NO"].str.zfill(5)
    nwells = wc.groupby("lease_id")["api"].nunique()
    single = set(nwells[nwells == 1].index)
    lc = lc[lc["OIL_GAS_CODE"] == code].copy()
    lc["lease_id"] = lc["DISTRICT_NAME"] + "-" + lc["LEASE_NO"]
    lc["month"] = lc["CYCLE_YEAR_MONTH"].str[:4] + "-" + lc["CYCLE_YEAR_MONTH"].str[4:6]
    stats = {"oil_leases": int(lc["lease_id"].nunique()), "oil_leases_with_completions": int(len(nwells)),
             "single_well_leases": int(len(single))}
    s = lc[lc["lease_id"].isin(single)]
    s = s.sort_values(["lease_id", "month"])
    last = s.groupby("lease_id").tail(1).set_index("lease_id")
    w1 = wc[wc["lease_id"].isin(single)].drop_duplicates("lease_id").set_index("lease_id")
    h = pd.DataFrame({
        "well_id": "TX-" + last.index,
        "state": "TX",
        "record_type": "single-well lease",
        "api": w1.reindex(last.index)["api"].values,
        "name": last["LEASE_NAME"].values,
        "operator": last["OPERATOR_NAME"].values,
        "operator_id": last["OPERATOR_NO"].values,
        "pool_field": last["FIELD_NAME"].values,
        "county": w1.reindex(last.index)["COUNTY_NAME"].str.title().values,
        "district": last["DISTRICT_NAME"].values,
        "lease_no": last["LEASE_NO"].values,
    })
    h["formation"] = h["pool_field"].map(lambda x: formation_of(x, cfg["formations"]))
    mo = pd.DataFrame({"well_id": "TX-" + s["lease_id"], "month": s["month"],
                       "oil_bbl": s["LEASE_OIL_PROD_VOL"], "gas_mcf": s["LEASE_CSGD_PROD_VOL"],
                       "water_bbl": np.nan, "days": np.nan})
    return h.reset_index(drop=True), mo.reset_index(drop=True), stats


def fetch_tx_locations(apis: list[str], cfg: dict) -> pd.DataFrame:
    """NAD83 location of each well from the RRC GIS layer (8-digit API: county + unique number)."""
    s = cfg["sources"]["rrc_gis"]
    rows = []
    a8 = sorted({a[2:] for a in apis if isinstance(a, str) and len(a) == 10})
    for i in range(0, len(a8), s["batch"]):
        chunk = a8[i:i + s["batch"]]
        where = "API IN (" + ",".join(f"'{a}'" for a in chunk) + ")"
        r = _get(s["url"] + "/query", timeout=120,
                 data={"where": where, "outFields": "API,GIS_LAT83,GIS_LONG83", "returnGeometry": "false", "f": "json"})
        js = r.json()
        if "error" in js:
            raise SourceError(f"RRC GIS: {js['error'].get('message')}")
        rows += [f["attributes"] for f in js.get("features", [])]
    d = pd.DataFrame(rows, columns=["API", "GIS_LAT83", "GIS_LONG83"])
    d = d.dropna().drop_duplicates("API")
    return pd.DataFrame({"api": "42" + d["API"].astype(str), "lat": d["GIS_LAT83"].astype(float), "lon": d["GIS_LONG83"].astype(float)})


# ───────────────────────────── decline curves ─────────────────────────────

def arps_rate(t, qi: float, di: float, b: float) -> np.ndarray:
    """Arps rate at t months after the start of the fit; di is the nominal decline per month."""
    t = np.asarray(t, float)
    if b == 0:
        return qi * np.exp(-di * t)
    return qi / np.power(1.0 + b * di * t, 1.0 / b)


def _grid(t: np.ndarray, y: np.ndarray, bg: np.ndarray, dg: np.ndarray) -> tuple[float, float, float, float]:
    """Least squares on log rate. For each (b, Di) the best log qi has a closed form (the mean residual)."""
    B, D, T = bg[:, None, None], dg[None, :, None], t[None, None, :]
    L = np.log1p(B * D * T) / B
    lq = (y[None, None, :] + L).mean(axis=2)
    sse = ((y[None, None, :] - lq[..., None] + L) ** 2).sum(axis=2)
    i, j = np.unravel_index(np.argmin(sse), sse.shape)
    return float(np.exp(lq[i, j])), float(dg[j]), float(bg[i]), float(sse[i, j])


def fit_arps(t, q, model: str, b_max: float = 2.0) -> dict:
    """Fits one Arps model to positive rates q at times t (months). Deterministic (grid + closed form)."""
    t, y = np.asarray(t, float), np.log(np.asarray(q, float))
    n = len(t)
    if model == "exponential":
        A = np.vstack([np.ones_like(t), -t]).T
        (lq, di), *_ = np.linalg.lstsq(A, y, rcond=None)
        di = max(float(di), 0.0)
        lq = float((y + di * t).mean())
        qi, b, sse, k = float(np.exp(lq)), 0.0, float(((y - lq + di * t) ** 2).sum()), 2
    else:
        bg = np.array([1.0]) if model == "harmonic" else np.linspace(0.01, b_max, 200)
        qi, di, b, sse = _grid(t, y, bg, np.geomspace(1e-4, 3.0, 220))
        bg2 = bg if model == "harmonic" else np.unique(np.clip(np.linspace(b - 0.012, b + 0.012, 25), 0.01, b_max))
        qi, di, b, sse = _grid(t, y, bg2, np.geomspace(di / 1.06, di * 1.06, 41))
        k = 2 if model == "harmonic" else 3
    sst = float(((y - y.mean()) ** 2).sum())
    return {"qi": qi, "di": di, "b": b, "sse": sse, "r2_log": (1 - sse / sst) if sst > 0 else None,
            "aic": n * np.log(max(sse, 1e-12) / n) + 2 * k, "n": n}


def fit_window(mo: pd.DataFrame, cfg: dict) -> Optional[dict]:
    """Fit window of one well: from the peak calendar-day oil rate within the first months to the
    last month, using months with oil > 0 (reported zeros are shut-ins, left out of the fit)."""
    d = cfg["dca"]
    w = mo[mo["oil_bbl"].notna()].sort_values("month")
    if w.empty:
        return None
    first = w["month"].iloc[0]
    w = w.assign(k=[_ym_diff(m, first) for m in w["month"]],
                 rate=w["oil_bbl"].values / np.array([_days_in(m) for m in w["month"]], float))
    early = w[(w["k"] < d["peak_window_months"]) & (w["rate"] > 0)]
    if early.empty:
        return None
    pk = early.loc[early["rate"].idxmax(), "k"]
    f = w[(w["k"] >= pk) & (w["rate"] > 0)]
    return {"first": first, "peak_k": int(pk), "t": (f["k"] - pk).to_numpy(float), "q": f["rate"].to_numpy(float),
            "months": f["month"].tolist(), "last": w["month"].iloc[-1]}


def decline_well(mo: pd.DataFrame, cfg: dict) -> Optional[dict]:
    """Holdout validation and final fit of the three Arps models for one well."""
    d = cfg["dca"]
    win = fit_window(mo, cfg)
    h = d["holdout_months"]
    if not win or len(win["t"]) < d["min_fit_points"] + h:
        return None
    t, q = win["t"], win["q"]
    tr, te = slice(0, len(t) - h), slice(len(t) - h, None)
    res = {"fit_start": win["months"][0], "fit_end": win["months"][-1], "points": int(len(t)), "peak_k": win["peak_k"],
           "train_end": win["months"][len(t) - h - 1], "holdout": {}, "final": {}}
    days = np.array([_days_in(m) for m in win["months"]], float)
    for m in MODELS:
        p = fit_arps(t[tr], q[tr], m, d["b_max"])
        pred = arps_rate(t[te], p["qi"], p["di"], p["b"]) * days[te]
        act = q[te] * days[te]
        res["holdout"][m] = {"error_pct": float((pred.sum() / act.sum() - 1) * 100), "r2_log_train": p["r2_log"],
                             "b": p["b"], "aic": p["aic"]}
        res["final"][m] = fit_arps(t, q, m, d["b_max"])
    res["selected"] = min(MODELS, key=lambda m: res["holdout"][m]["aic"])  # chosen on the training fit only
    return res


def projection(dec: dict, model: str, cfg: dict) -> dict:
    """Rates of the final fit over the observed window and for forecast_months after the last month."""
    p = dec["final"][model]
    t_obs = np.arange(0, _ym_diff(dec["fit_end"], dec["fit_start"]) + 1)
    t_fut = np.arange(t_obs[-1] + 1, t_obs[-1] + 1 + cfg["dca"]["forecast_months"])
    fut = arps_rate(t_fut, p["qi"], p["di"], p["b"])
    return {"fit": [round(float(x), 2) for x in arps_rate(t_obs, p["qi"], p["di"], p["b"])],
            "proj": [round(float(x), 2) for x in fut],
            "proj_months": [_ym_add(dec["fit_start"], int(k)) for k in t_fut],
            "proj_volume_bbl": int(round(float((fut * DAYS_PER_MONTH).sum())))}


# ───────────────────────────── performance ─────────────────────────────

def well_metrics(mo: pd.DataFrame, cfg: dict) -> dict:
    """Indicators of one well from its reported months (no value when the history is too short)."""
    pf = cfg["performance"]
    w = mo.sort_values("month")
    first = w["month"].iloc[0]
    k = np.array([_ym_diff(m, first) for m in w["month"]])
    oil, gas, wat = w["oil_bbl"].to_numpy(float), w["gas_mcf"].to_numpy(float), w["water_bbl"].to_numpy(float)
    rate = oil / np.array([_days_in(m) for m in w["month"]], float)
    span = int(k[-1]) + 1
    out = {"first_month": first, "last_month": w["month"].iloc[-1], "months_reported": int(len(w)), "months_span": span,
           "cum_oil_bbl": float(np.nansum(oil)), "cum_gas_mcf": float(np.nansum(gas)),
           "cum_water_bbl": float(np.nansum(wat)) if np.isfinite(wat).any() else None,
           "ip_oil_bpd": float(rate[k < pf["ip_months"]].max()) if (k < pf["ip_months"]).any() else None}
    for c in pf["cum_months"]:
        out[f"cum{c}_oil_bbl"] = float(np.nansum(oil[k < c])) if span >= c else None
    last = k > k[-1] - pf["ratio_months"]
    o12, g12, w12 = np.nansum(oil[last]), np.nansum(gas[last]), (np.nansum(wat[last]) if np.isfinite(wat[last]).any() else None)
    out["oil_last12_bbl"] = float(o12)
    out["gor_last12_scf_bbl"] = float(g12 * 1000 / o12) if o12 > 0 else None
    out["water_cut_last12_pct"] = float(w12 / (o12 + w12) * 100) if w12 is not None and (o12 + w12) > 0 else None
    return out


def type_curves(mo: pd.DataFrame, header: pd.DataFrame, cfg: dict) -> list[dict]:
    """P10/P50/P90 of calendar-day oil rate by month on production (month 1 = first reported month)."""
    pf = cfg["performance"]
    m = mo.merge(header[["well_id", "state", "formation", "first_month"]], on="well_id")
    m["k"] = [_ym_diff(a, b) + 1 for a, b in zip(m["month"], m["first_month"])]
    m = m[(m["k"] <= pf["type_curve_months"]) & m["oil_bbl"].notna()]
    m["rate"] = m["oil_bbl"] / [_days_in(x) for x in m["month"]]
    out = []
    for st, sg in m.groupby("state"):
        for name, g in [("All", sg)] + list(sg.groupby("formation")):
            q = g.groupby("k")["rate"]
            n = q.size()
            ok = n[n >= pf["type_curve_min_wells"]].index
            if len(ok) < 12:
                continue
            out.append({"state": st, "formation": name, "wells": int(g["well_id"].nunique()), "month": [int(x) for x in ok],
                        "n": [int(n[x]) for x in ok],
                        "p10": [_f(q.quantile(0.9)[x], 1) for x in ok],  # P10 = high case (exceeded by 10%)
                        "p50": [_f(q.quantile(0.5)[x], 1) for x in ok],
                        "p90": [_f(q.quantile(0.1)[x], 1) for x in ok]})
    return out


# ───────────────────────────── build ─────────────────────────────

METHOD_VERSION = 2  # bump when the method changes, so an unchanged source still triggers a rebuild


def _active_last(h: pd.DataFrame, ref: str, months: int = 24) -> pd.Series:
    s = h["last_reported"].dropna().astype(str)
    return s[s >= _ym_add(ref, -months)]


def _complete_year(cutoff: str) -> int:
    return int(cutoff[:4]) if cutoff[5:7] == "12" else int(cutoff[:4]) - 1


def _hash_sample(ids: list[str], n: int) -> list[str]:
    return sorted(ids, key=_sha)[:n]


def build_new_mexico(cfg: dict, boundary: dict) -> dict:
    checks: list = []
    version = gotech_status(cfg)
    h = nm_header(fetch_nm_wells(cfg), cfg, boundary)
    _check(checks, "nm_wells", len(h) >= cfg["checks"]["min_nm_wells"], f"{len(h):,} wells in the GO-TECH Permian file")
    latest = h["last_reported"].dropna().astype(str).max()
    cutoff = completeness_cutoff(_active_last(h, latest), cfg["completeness"]["lookback_months"], cfg["completeness"]["min_ratio"])
    if not cutoff:
        raise InputError("New Mexico: no complete reporting month found")
    sample = nm_sample(h, cfg)
    c = cfg["new_mexico"]
    cohort = int(((h["well_type"] == c["well_type"]) & h["in_basin"] & h["spud_date"].between(c["spud_from"], c["spud_to"])).sum())
    raw, st = fetch_nm_monthly(sample, cfg, int(latest[:4]), version)
    st["cohort"] = cohort
    ratio = st["parsed"] / max(st["requested"], 1)
    _check(checks, "nm_sample_parsed", ratio >= cfg["checks"]["min_nm_sample_parsed"],
           f"{st['parsed']} of {st['requested']} sampled wells read ({st['fetched']} downloaded in this run)")
    mo = nm_monthly_wells(raw, h, cutoff)
    year = _complete_year(cutoff)
    # ingestion check: monthly sums of each sampled well against the annual volume of the wells file
    if f"oil_bbl_{year}" in h.columns and not mo.empty:
        ann = mo[mo["month"].str[:4] == str(year)].groupby("well_id")["oil_bbl"].sum()
        ref = h.set_index("well_id")[f"oil_bbl_{year}"].reindex(ann.index).fillna(0)
        both = (ann > 0) | (ref > 0)
        agree = ((ann - ref).abs() <= np.maximum(1, 0.01 * ref.abs()))[both]
        _check(checks, "nm_monthly_vs_annual", agree.mean() >= 0.95 if len(agree) else False,
               f"{int(agree.sum())} of {len(agree)} sampled wells: {year} monthly oil sums within 1% of the annual file", level="warn")
    return {"version": version, "header": h, "sample": ["NM-" + a for a in sample], "monthly": mo, "cutoff": cutoff,
            "latest": latest, "year": year, "stats": st, "checks": checks}


def build_texas(cfg: dict, boundary: dict, session: Optional[requests.Session] = None) -> dict:
    checks: list = []
    session = session or requests.Session()
    listing, _ = rrc_listing(cfg, session)
    version = f"{listing['file']} {listing['date']} {listing['size']}".strip()
    pdq = extract_pdq(fetch_pdq(cfg, listing, session), cfg)
    h, mo, stats = tx_tables(pdq, cfg)
    _check(checks, "tx_oil_leases", stats["oil_leases"] >= cfg["checks"]["min_tx_leases"],
           f"{stats['oil_leases']:,} oil leases in districts {', '.join(cfg['texas']['districts'])} since {cfg['texas']['min_year']}")
    last = mo[mo["oil_bbl"].fillna(0) + mo["gas_mcf"].fillna(0) > 0].groupby("well_id")["month"].max()
    newest = str(pdq["range"].get("NEWEST_PROD_CYCLE_YEAR_MONTH", ""))
    newest = f"{newest[:4]}-{newest[4:6]}" if len(newest) >= 6 else last.max()
    cutoff = completeness_cutoff(last[last >= _ym_add(newest, -24)], cfg["completeness"]["lookback_months"], cfg["completeness"]["min_ratio"])
    if not cutoff:
        raise InputError("Texas: no complete reporting month found")
    mo = mo[mo["month"] <= cutoff]
    pos = mo[mo["oil_bbl"].fillna(0) > 0]
    first = pos.groupby("well_id")["month"].min()
    mo = mo.merge(first.rename("first"), left_on="well_id", right_index=True)
    mo = mo[mo["month"] >= mo["first"]].drop(columns="first")
    h = h[h["well_id"].isin(first.index)].copy()
    h["first_month"] = h["well_id"].map(first)
    h["last_reported"] = h["well_id"].map(last)
    year = _complete_year(cutoff)
    ann = mo[mo["month"].str[:4] == str(year)].groupby("well_id")[["oil_bbl", "gas_mcf"]].sum()
    h[f"oil_bbl_{year}"] = h["well_id"].map(ann["oil_bbl"])
    h[f"gas_mcf_{year}"] = h["well_id"].map(ann["gas_mcf"])
    t = cfg["texas"]
    eligible = h["first_month"].between(t["first_from"], t["first_to"]) | (h[f"oil_bbl_{year}"].fillna(0) > 0)
    loc = fetch_tx_locations(h.loc[eligible, "api"].dropna().tolist(), cfg)
    h = h.merge(loc, on="api", how="left")
    ok = h["lat"].notna() & h["lon"].notna()
    inb = np.zeros(len(h), bool)
    if ok.any():
        inb[ok.values] = assign_area(h.loc[ok, "lon"], h.loc[ok, "lat"], boundary)[0]
    h["in_basin"] = inb
    located = ok[eligible.values].mean() if eligible.any() else 0
    _check(checks, "tx_locations", located >= 0.9, f"{located * 100:.1f}% of the leases used have a well location in the RRC GIS layer", level="warn")
    # a lease with oil before texas.min_year started earlier than its first month in the extract: not a new well
    h["oil_before_extract"] = h["well_id"].str[3:].isin(pdq.get("oil_before_min_year", set()))
    cohort = h[h["first_month"].between(t["first_from"], t["first_to"]) & h["in_basin"] & ~h["oil_before_extract"]]["well_id"].tolist()
    stats["reactivated_excluded"] = int((h["first_month"].between(t["first_from"], t["first_to"]) & h["in_basin"] & h["oil_before_extract"]).sum())
    sample = _hash_sample(cohort, cfg["new_mexico"]["sample_size"])
    _check(checks, "tx_cohort", len(cohort) >= cfg["checks"]["min_tx_cohort"],
           f"{len(cohort):,} single-well oil leases in the basin with first oil from {t['first_from']} to {t['first_to']} "
           f"({stats['reactivated_excluded']:,} leases with oil before {t['min_year']} left out); {len(sample)} sampled")
    district = pdq["leases"]
    dy = district[district["CYCLE_YEAR"] == str(year)]
    stats.update(cohort=len(cohort), districts_oil_bbl=float(dy["LEASE_OIL_PROD_VOL"].sum()),
                 districts_cond_bbl=float(dy["LEASE_COND_PROD_VOL"].sum()),
                 districts_months=int(dy["CYCLE_YEAR_MONTH"].nunique()))
    return {"version": version, "header": h, "sample": sample, "monthly": mo, "cutoff": cutoff, "latest": newest,
            "year": year, "stats": stats, "checks": checks, "range": pdq["range"]}


# ───────────────────────────── assemble ─────────────────────────────

HEADER_COLS = ["well_id", "state", "record_type", "api", "name", "operator", "operator_id", "formation", "pool_field",
               "county", "lat", "lon", "in_basin", "first_month", "last_month", "months_reported", "months_span",
               "ip_oil_bpd", "cum6_oil_bbl", "cum12_oil_bbl", "cum24_oil_bbl", "cum_oil_bbl", "cum_gas_mcf", "cum_water_bbl",
               "oil_last12_bbl", "gor_last12_scf_bbl", "water_cut_last12_pct", "dca_model", "dca_qi_bpd", "dca_di_month",
               "dca_b", "dca_r2_log", "dca_holdout_error_pct", "dca_fit_start", "dca_fit_end", "proj12_oil_bbl"]


def analyse(state: str, b: dict, cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Metrics and decline curves of the sampled wells of one state."""
    h = b["header"].set_index("well_id")
    mo = b["monthly"][b["monthly"]["well_id"].isin(b["sample"])]
    rows, dca_rows = [], []
    for wid, w in mo.groupby("well_id", sort=True):
        if w["oil_bbl"].fillna(0).sum() <= 0:
            continue
        r = {"well_id": wid, **{c: h.at[wid, c] for c in h.columns if c in HEADER_COLS}, **well_metrics(w, cfg)}
        dec = decline_well(w, cfg)
        if dec:
            m = dec["selected"]
            p = dec["final"][m]
            pr = projection(dec, m, cfg)
            r.update(dca_model=m, dca_qi_bpd=p["qi"], dca_di_month=p["di"], dca_b=p["b"], dca_r2_log=p["r2_log"],
                     dca_holdout_error_pct=dec["holdout"][m]["error_pct"], dca_fit_start=dec["fit_start"],
                     dca_fit_end=dec["fit_end"], proj12_oil_bbl=pr["proj_volume_bbl"])
            for mm in MODELS:
                f, ho = dec["final"][mm], dec["holdout"][mm]
                dca_rows.append({"well_id": wid, "state": STATE_NAME[state], "model": mm, "selected": mm == m,
                                 "fit_start": dec["fit_start"], "fit_end": dec["fit_end"], "train_end": dec["train_end"],
                                 "points": dec["points"], "qi_bpd": f["qi"], "di_month": f["di"], "b": f["b"],
                                 "r2_log": f["r2_log"], "aic": f["aic"], "holdout_months": cfg["dca"]["holdout_months"],
                                 "holdout_b": ho["b"], "holdout_r2_log_train": ho["r2_log_train"],
                                 "holdout_error_pct": ho["error_pct"]})
        rows.append(r)
    hd = pd.DataFrame(rows).reindex(columns=HEADER_COLS)
    return hd, mo.copy(), pd.DataFrame(dca_rows)


def validation(dca: pd.DataFrame, cfg: dict) -> list[dict]:
    """How well each model predicted the held-out months, by state (real data, no simulation)."""
    out = []
    lim = cfg["dca"]["within_pct"]
    for (st, m), g in dca.groupby(["state", "model"]):
        e = g["holdout_error_pct"]
        out.append({"state": st, "model": m, "wells": int(len(g)), "median_error_pct": _f(e.median(), 1),
                    "median_abs_error_pct": _f(e.abs().median(), 1), "within_pct": lim,
                    "share_within_pct": _f((e.abs() <= lim).mean() * 100, 1),
                    "selected_wells": int(g["selected"].sum()),
                    "median_b": _f(g["holdout_b"].median(), 2) if m == "hyperbolic" else None,
                    "share_b_at_limit_pct": _f((g["holdout_b"] >= cfg["dca"]["b_max"] - 0.02).mean() * 100, 1) if m == "hyperbolic" else None})
    return out


def ranking(h: pd.DataFrame, year: int, n: int) -> list[dict]:
    col = f"oil_bbl_{year}"
    if col not in h.columns:
        return []
    t = h[h["in_basin"] & (h[col].fillna(0) > 0)].nlargest(n, col)
    return [{"well_id": r.well_id, "name": r.name, "operator": r.operator, "formation": r.formation, "county": r.county,
             "oil_bbl": _f(getattr(r, col), 0), "gas_mcf": _f(getattr(r, f"gas_mcf_{year}", None), 0),
             "water_bbl": _f(getattr(r, f"water_bbl_{year}", None), 0)} for r in t.itertuples()]


def map_grid(h: pd.DataFrame, year: int, deg: float) -> dict:
    col = f"oil_bbl_{year}"
    t = h[h["in_basin"] & (h.get(col, pd.Series(dtype=float)).fillna(0) > 0)].copy() if col in h.columns else h.iloc[0:0]
    t["cx"], t["cy"] = grid_cell(t["lon"], deg), grid_cell(t["lat"], deg)
    g = t.groupby(["cx", "cy"]).agg(wells=("well_id", "size"), oil=(col, "sum")).sort_index()
    return {"deg": deg, "year": year, "lon": [float(x) for x in g.index.get_level_values(0)],
            "lat": [float(x) for x in g.index.get_level_values(1)], "wells": [int(x) for x in g["wells"]],
            "oil_bbl": [int(round(x)) for x in g["oil"]], "records": int(len(t)), "oil_total_bbl": _f(t[col].sum(), 0)}


def compare_set(hd: pd.DataFrame, n: int) -> list[str]:
    """Wells spread evenly over the ranking of 12-month cumulative oil (not the best ones only)."""
    r = hd[hd["cum12_oil_bbl"].notna() & hd["dca_model"].notna()].sort_values(["cum12_oil_bbl", "well_id"], ascending=[False, True])
    if r.empty:
        return []
    idx = sorted({int(round(x)) for x in np.linspace(0, len(r) - 1, min(n, len(r)))})
    return r.iloc[idx]["well_id"].tolist()


def well_series(wid: str, mo: pd.DataFrame, dca: pd.DataFrame, cfg: dict) -> dict:
    w = mo[mo["well_id"] == wid].sort_values("month")
    first = w["month"].iloc[0]
    k = [_ym_diff(m, first) for m in w["month"]]
    days = [_days_in(m) for m in w["month"]]
    d = dca[dca["well_id"] == wid]
    out = {"months": w["month"].tolist(), "k": k,
           "oil_bpd": [_f(o / dd, 1) for o, dd in zip(w["oil_bbl"], days)],
           "gas_mcfd": [_f(g / dd, 1) for g, dd in zip(w["gas_mcf"], days)],
           "water_bpd": [_f(x / dd, 1) if pd.notna(x) else None for x, dd in zip(w["water_bbl"], days)],
           "models": {}}
    if len(d):
        dec = {"fit_start": d["fit_start"].iloc[0], "fit_end": d["fit_end"].iloc[0],
               "final": {r.model: {"qi": r.qi_bpd, "di": r.di_month, "b": r.b} for r in d.itertuples()}}
        for r in d.itertuples():
            pr = projection(dec, r.model, cfg)
            out["models"][r.model] = {"qi": _f(r.qi_bpd, 1), "di": _f(r.di_month, 4), "b": _f(r.b, 2), "r2_log": _f(r.r2_log, 3),
                                      "holdout_error_pct": _f(r.holdout_error_pct, 1), "selected": bool(r.selected),
                                      "fit": pr["fit"], "proj": pr["proj"], "proj_volume_bbl": pr["proj_volume_bbl"]}
        out["fit_start"], out["fit_end"], out["train_end"] = dec["fit_start"], dec["fit_end"], d["train_end"].iloc[0]
        out["proj_months"] = projection(dec, d["model"].iloc[0], cfg)["proj_months"]
    return out


def eia_reconciliation(nm: Optional[dict], tx: Optional[dict]) -> Optional[dict]:
    """Order-of-magnitude check of the two state sources against the EIA STEO Permian region (crude oil incl. lease condensate)."""
    if not (nm and tx) or nm["year"] != tx["year"] or not PERMIAN_CSV.exists():
        return None
    y = nm["year"]
    e = pd.read_csv(PERMIAN_CSV)
    e = e[e["period"].str[:4] == str(y)]
    if len(e) != 12 or tx["stats"].get("districts_months") != 12:
        return None
    eia = float((e["crude_oil_prod"] * [_days_in(p[:7]) for p in e["period"]]).sum() * 1e6)
    h = nm["header"]
    nm_oil = float(h[f"oil_bbl_{y}"].sum()) if f"oil_bbl_{y}" in h.columns else None
    tx_oil = tx["stats"]["districts_oil_bbl"] + tx["stats"]["districts_cond_bbl"]
    if nm_oil is None:
        return None
    return {"year": y, "nm_counties_oil_bbl": _f(nm_oil, 0), "tx_districts_oil_cond_bbl": _f(tx_oil, 0),
            "sum_bbl": _f(nm_oil + tx_oil, 0), "eia_permian_bbl": _f(eia, 0), "ratio_pct": _f((nm_oil + tx_oil) / eia * 100, 1),
            "note": ("New Mexico: every well in the GO-TECH Permian file (Eddy, Lea, Chaves, Roosevelt counties). Texas: oil and "
                     "condensate of every lease in RRC districts " + ", ".join(tx.get("districts", [])) + ". The EIA Permian region is "
                     "a different list of counties and its latest months are estimates, so the two totals are not expected to match exactly.")}


SUMMARY_RE = re.compile(r"(<!--WELLS_SUMMARY-->).*?(<!--/WELLS_SUMMARY-->)", re.S)

LIMITATIONS = [
    "Texas reports oil production by lease, not by well. Only oil leases with exactly one well completion are analysed; their volumes are the well's volumes, but multi-well leases (most older vertical wells) are not covered. The PDQ data have no water volumes, so Texas water cut is not available.",
    "New Mexico volumes are filed per well completion on form C-115 and summed per well here (several pools of one well are added). A zero month between reported months is a reported zero; it cannot be told apart from a late or missing report.",
    "Well-level results come from deterministic samples: oil wells spudded in the configured window (New Mexico) and single-well oil leases whose first oil fell in the configured window (Texas), inside the EIA Permian outline, ordered by a SHA-256 hash of the identifier. They describe that cohort, not every well.",
    "The two samples are selected differently (spud date in New Mexico, first oil month in Texas) and Texas leases can include later recompletions of the same well; state results are shown side by side, not pooled.",
    "Rates are calendar-day averages (monthly volume divided by days in the month); days produced exist only for New Mexico and are not used to adjust rates.",
    "The latest months filed are incomplete in both states. Months after the last complete reporting month (fewer than 90% of recently active records reported) are left out.",
    "Locations: New Mexico coordinates come from GO-TECH (NAD27, estimated from the land grid); Texas coordinates are the RRC GIS surface location (NAD83). Horizontal laterals are not drawn. The datum difference (tens of metres) is not corrected.",
    "Formations are grouped from the pool (NM) or field (TX) name with keyword rules; names without a known formation are 'Other', empty names 'Not reported'. A pool or field name is a regulatory unit, not a geological interpretation.",
]

DCA_ASSUMPTIONS = [
    "Fit window: from the highest calendar-day oil rate within the first 6 months to the last complete month; months with no oil (shut-ins) are left out of the fit.",
    "Models fitted by least squares on the logarithm of the rate: exponential (b = 0), harmonic (b = 1) and hyperbolic (0 < b ≤ 2). Di is the nominal decline per month at the start of the fit.",
    "Validation: each model is fitted again without the last 6 months, and its predicted volume for those months is compared with the reported volume.",
    "Selected model per well: lowest Akaike information criterion on the training months (hyperbolic pays for its extra parameter). The holdout result is not used to choose, so it remains a fair test.",
    "Projection: 12 months after the last complete month with the selected model unchanged. It assumes the same operating conditions (no refracs, workovers, new offset wells, curtailments or shut-ins) and no switch to a terminal decline; b > 1 is not physical for boundary-dominated flow and overstates late-life rates. No EUR or reserves are estimated.",
]


def summary_html(p: dict) -> str:
    parts = []
    for st in STATES:
        b = p.get(st)
        if not b:
            continue
        v = next((x for x in p.get("validation", []) if x["state"] == STATE_NAME[st] and x["model"] == "hyperbolic"), None)
        parts.append(f"{STATE_NAME[st]}: {b['analysed']} {'wells' if st == 'new_mexico' else 'single-well leases'} analysed "
                     f"(data to {b['cutoff']}); median 12-month cumulative oil {b['median_cum12_oil_bbl']:,} barrels"
                     + (f"; hyperbolic decline curves predicted the last {p['dca']['holdout_months']} months within "
                        f"±{v['within_pct']}% for {v['share_within_pct']}% of wells" if v and v.get("share_within_pct") is not None else ""))
    txt = ". ".join(parts) + "." if parts else "No well-level data available."
    return ('<noscript><p class="noscript-summary">' + html.escape(txt)
            + " The interactive charts and maps need JavaScript. The data are on the "
            '<a href="open-data.html#permian-well-production-monthly">Open data</a> page (CSV and JSON).</p></noscript>')


def _write_summary(payload: dict) -> None:
    if not PAGE.exists():
        return
    txt = PAGE.read_text(encoding="utf-8")
    new, n = SUMMARY_RE.subn(lambda m: m.group(1) + summary_html(payload) + m.group(2), txt)
    if n == 0:
        log.warning("%s has no WELLS_SUMMARY markers; summary not written", PAGE)
    elif new != txt:
        _atomic_write(PAGE, new)


def _log_run(entry: dict) -> None:
    lines = OUT_LOG.read_text(encoding="utf-8").splitlines() if OUT_LOG.exists() else []
    lines.append(json.dumps(entry, ensure_ascii=False))
    _atomic_write(OUT_LOG, "\n".join(lines[-LOG_KEEP:]) + "\n")


def sources_payload(cfg: dict) -> list[dict]:
    return [{"id": k, **{f: v.get(f) for f in ("name", "short", "url", "license", "terms", "citation", "not_used", "manual")}}
            for k, v in cfg["sources"].items()]


def _round_df(df: pd.DataFrame, dec: dict) -> pd.DataFrame:
    df = df.copy()
    for c, d in dec.items():
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce").astype(float).round(9).round(d)
    return df


def state_block(st: str, b: dict, hd: pd.DataFrame, cfg: dict) -> dict:
    h = b["header"]
    pf = cfg["performance"]
    tb = hd.sort_values(["cum12_oil_bbl", "well_id"], ascending=[False, True])
    cols = ["well_id", "name", "operator", "formation", "county", "first_month", "ip_oil_bpd", "cum12_oil_bbl", "cum_oil_bbl",
            "gor_last12_scf_bbl", "water_cut_last12_pct", "dca_model", "dca_b", "dca_holdout_error_pct"]
    rnd = {"ip_oil_bpd": 0, "cum12_oil_bbl": 0, "cum_oil_bbl": 0, "gor_last12_scf_bbl": 0, "water_cut_last12_pct": 1,
           "dca_b": 2, "dca_holdout_error_pct": 1}
    table = [{k: (_f(r[k], rnd[k]) if k in rnd else (None if pd.isna(r[k]) else r[k])) for k in cols} for _, r in tb.iterrows()]
    by_f = hd.groupby("formation").agg(wells=("well_id", "size"), ip=("ip_oil_bpd", "median"), cum12=("cum12_oil_bbl", "median"),
                                       gor=("gor_last12_scf_bbl", "median"), wc=("water_cut_last12_pct", "median")).sort_values("wells", ascending=False)
    c, t = cfg["new_mexico"], cfg["texas"]
    rule = (f"oil wells spudded {c['spud_from'][:7]} to {c['spud_to'][:7]}" if st == "new_mexico"
            else f"single-well oil leases with first oil {t['first_from']} to {t['first_to']} and no oil before {t['min_year']}")
    return {"name": STATE_NAME[st], "record_type": "well" if st == "new_mexico" else "single-well lease", "cohort_rule": rule,
            "version": b["version"], "cutoff": b["cutoff"], "latest_reported": b["latest"], "year": b["year"],
            "records": int(len(h)), "records_in_basin": int(h["in_basin"].sum()), "sample": len(b["sample"]),
            "analysed": int(len(hd)), "fitted": int(hd["dca_model"].notna().sum()),
            "median_ip_oil_bpd": _f(hd["ip_oil_bpd"].median(), 0), "median_cum12_oil_bbl": _f(hd["cum12_oil_bbl"].median(), 0),
            "median_gor_scf_bbl": _f(hd["gor_last12_scf_bbl"].median(), 0),
            "median_water_cut_pct": _f(hd["water_cut_last12_pct"].median(), 1),
            "first_month_range": [hd["first_month"].min(), hd["first_month"].max()],
            "by_formation": [{"formation": f, "wells": int(r.wells), "median_ip_oil_bpd": _f(r.ip, 0), "median_cum12_oil_bbl": _f(r.cum12, 0),
                              "median_gor_scf_bbl": _f(r.gor, 0), "median_water_cut_pct": _f(r.wc, 1)} for f, r in by_f.iterrows()],
            "ranking_year": ranking(h, b["year"], pf["ranking_size"]),
            "wells": table, "stats": {k: v for k, v in b["stats"].items() if not isinstance(v, list)}}


def run(cfg: Optional[dict] = None, force: bool = False) -> dict:
    cfg = cfg or load_config()
    started = _now()
    prev = _read_json(OUT_JSON)
    record = {"stage": "well_analytics", "started_at": started, "outcome": None, "components": {}}
    try:
        boundary = load_boundary(cfg)
    except InputError as e:
        record.update(outcome="kept_previous" if prev else "failed", reason=str(e), finished_at=_now())
        _log_run(record)
        return record
    cfg_hash = _sha(json.dumps(cfg, sort_keys=True) + str(METHOD_VERSION))[:16]

    # Source versions first (two small requests): when neither source nor method changed, nothing is rebuilt.
    session = requests.Session()
    versions = {}
    for st, fn in (("new_mexico", lambda: gotech_status(cfg)),
                   ("texas", lambda: (lambda l: f"{l['file']} {l['date']} {l['size']}".strip())(rrc_listing(cfg, session)[0]))):
        try:
            versions[st] = fn()
        except SourceError as e:
            versions[st] = None
            record["components"][st] = {"outcome": "failed", "reason": str(e)}
    if (not force and prev and prev.get("config_hash") == cfg_hash
            and all(versions[s] and (prev.get(s) or {}).get("version") == versions[s] for s in STATES)):
        record.update(outcome="unchanged", reason="source versions unchanged: " + "; ".join(f"{s} {versions[s]}" for s in STATES),
                      finished_at=_now())
        _log_run(record)
        log.info("Well analytics unchanged (%s)", record["reason"])
        return record

    built, checks = {}, {}
    for st, fn in (("new_mexico", lambda: build_new_mexico(cfg, boundary)), ("texas", lambda: build_texas(cfg, boundary, session))):
        if versions.get(st) is None:
            continue
        if (not force and prev and prev.get("config_hash") == cfg_hash and (prev.get(st) or {}).get("version") == versions[st]
                and OUT_HEADER.exists()):
            record["components"][st] = {"outcome": "unchanged", "reason": f"source version unchanged ({versions[st]})"}
            continue
        try:
            b = fn()
            failed = [c["check"] for c in b["checks"] if c["status"] == "fail"]
            checks[st] = b["checks"]
            if failed:
                record["components"][st] = {"outcome": "failed", "reason": "input failed checks: " + ", ".join(failed)}
            else:
                built[st] = b
                record["components"][st] = {"outcome": "published", "reason": None}
        except (SourceError, InputError) as e:
            record["components"][st] = {"outcome": "failed", "reason": str(e)}
        except Exception as e:  # noqa: BLE001 — one broken source must not stop the other state
            log.exception("well analytics %s failed", st)
            record["components"][st] = {"outcome": "failed", "reason": f"{type(e).__name__}: {e}"}

    old_h = pd.read_csv(OUT_HEADER, dtype=str) if OUT_HEADER.exists() else None
    old_m = pd.read_csv(OUT_MONTHLY, dtype={"well_id": str, "month": str}) if OUT_MONTHLY.exists() else None
    old_d = pd.read_csv(OUT_DCA, dtype={"well_id": str}) if OUT_DCA.exists() else None
    if old_d is not None:
        old_d["selected"] = old_d["selected"].astype(str) == "True"
    heads, months, dcas, blocks, series = [], [], [], {}, {}
    for st in STATES:
        code = "NM" if st == "new_mexico" else "TX"
        if st in built:
            hd, mo, dca = analyse(st, built[st], cfg)
            heads.append(hd)
            months.append(mo)
            dcas.append(dca)
            blocks[st] = state_block(st, built[st], hd, cfg)
            blocks[st]["map"] = map_grid(built[st]["header"], built[st]["year"], cfg["area"]["grid_deg"])
            blocks[st]["checks"] = checks[st]
            for wid in compare_set(hd, cfg["performance"]["compare_wells"]):
                series[wid] = well_series(wid, mo, dca, cfg)
        elif prev and prev.get(st) and old_h is not None:
            comp = record["components"].setdefault(st, {"outcome": "kept_previous", "reason": "not rebuilt"})
            if comp["outcome"] == "unchanged":
                blocks[st] = {k: v for k, v in prev[st].items() if k != "kept_previous"} if not prev[st].get("kept_previous") else prev[st]
            else:
                comp["outcome"] = "kept_previous"
                blocks[st] = {**prev[st], "kept_previous": {"at": started, "reason": comp["reason"]}}
            heads.append(old_h[old_h["state"] == code])
            months.append(old_m[old_m["well_id"].str.startswith(code + "-")])
            dcas.append(old_d[old_d["well_id"].str.startswith(code + "-")])
            series.update({k: v for k, v in (prev.get("series") or {}).items() if k.startswith(code + "-")})
    if not blocks:
        record.update(outcome="failed", reason="no state could be built", finished_at=_now())
        _log_run(record)
        return record

    header = _round_df(pd.concat(heads, ignore_index=True), {
        "lat": 5, "lon": 5, "ip_oil_bpd": 1, "cum6_oil_bbl": 0, "cum12_oil_bbl": 0, "cum24_oil_bbl": 0, "cum_oil_bbl": 0,
        "cum_gas_mcf": 0, "cum_water_bbl": 0, "oil_last12_bbl": 0, "gor_last12_scf_bbl": 0, "water_cut_last12_pct": 2,
        "dca_qi_bpd": 2, "dca_di_month": 5, "dca_b": 3, "dca_r2_log": 4, "dca_holdout_error_pct": 2, "proj12_oil_bbl": 0})
    monthly = pd.concat(months, ignore_index=True).sort_values(["well_id", "month"]).reset_index(drop=True)
    monthly = _round_df(monthly, {"oil_bbl": 0, "gas_mcf": 0, "water_bbl": 0, "days": 0})
    dca = _round_df(pd.concat(dcas, ignore_index=True), {"qi_bpd": 2, "di_month": 5, "b": 3, "r2_log": 4, "aic": 3, "holdout_b": 3,
                                                          "holdout_r2_log_train": 4, "holdout_error_pct": 2})
    dca = dca.sort_values(["well_id", "model"]).reset_index(drop=True)
    header = header.sort_values("well_id").reset_index(drop=True)
    fps = {"header": fingerprint(header), "monthly": fingerprint(monthly), "dca": fingerprint(dca)}
    unchanged = bool(prev) and prev.get("fingerprints") == fps and not any(b.get("kept_previous") for b in blocks.values())
    if not built and not unchanged:
        # nothing new could be built: keep every file as it is (the previous output stays published)
        record.update(outcome="kept_previous", reason="; ".join(f"{k} {c['outcome']}: {c['reason']}" for k, c in record["components"].items()),
                      finished_at=_now())
        _log_run(record)
        log.warning("Well analytics not rebuilt: %s", record["reason"])
        return record
    tc = type_curves(monthly.assign(oil_bbl=pd.to_numeric(monthly["oil_bbl"])),
                     header.assign(state=header["state"].map({"NM": "New Mexico", "TX": "Texas"})), cfg)
    payload = {
        "module": "well_analytics", "version": 1,
        "generated_at": prev["generated_at"] if unchanged else _now(),
        "config_hash": cfg_hash, "fingerprints": fps, "components": record["components"],
        "area": {"map_lon": cfg["area"]["map_lon"], "map_lat": cfg["area"]["map_lat"], "name": boundary["name"],
                 "source": boundary["source"].get("name"), "extent": boundary["extent"]["rings"]},
        **blocks,
        "validation": validation(dca, cfg) if len(dca) else (prev or {}).get("validation", []),
        "type_curves": tc,
        "series": series,
        "reconciliation": eia_reconciliation(built.get("new_mexico"), {**built["texas"], "districts": cfg["texas"]["districts"]}
                                             if "texas" in built else None) or (prev or {}).get("reconciliation"),
        "dca": {**{k: cfg["dca"][k] for k in ("holdout_months", "forecast_months", "b_max", "within_pct", "peak_window_months", "min_fit_points")},
                "assumptions": DCA_ASSUMPTIONS},
        "sources": sources_payload(cfg), "limitations": LIMITATIONS, "guardrails": GUARDRAILS,
        "last_attempt": {"at": prev["last_attempt"]["at"] if unchanged and prev.get("last_attempt") else started,
                         "reason": ", ".join(f"{n} {c['outcome']}" for n, c in record["components"].items())},
    }
    _atomic_write(OUT_HEADER, header.to_csv(index=False, na_rep=""))
    _atomic_write(OUT_MONTHLY, monthly.to_csv(index=False, na_rep=""))
    _atomic_write(OUT_DCA, dca.to_csv(index=False, na_rep=""))
    _atomic_write(OUT_JSON, json.dumps(payload, ensure_ascii=False, indent=1))
    _atomic_write(OUT_JS, "window.PERMIAN_WELLS = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n")
    _write_summary(payload)
    record.update(outcome="unchanged" if unchanged else ("published" if built else "kept_previous"), fingerprints=fps, finished_at=_now())
    _log_run(record)
    log.info("Well analytics %s (%s)", record["outcome"], payload["last_attempt"]["reason"])
    return record


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    rec = run(force="--force" in argv)
    # 0 = published, unchanged or previous output kept; 1 = nothing could be built at all.
    return 0 if rec["outcome"] in ("published", "unchanged", "kept_previous") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
