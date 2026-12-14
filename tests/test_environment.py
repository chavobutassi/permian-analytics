"""Tests for the environmental module (python -m pytest tests/). No network: the fetchers are replaced."""
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import environment as E  # noqa: E402

CFG = json.loads((ROOT / "environment_config.json").read_text(encoding="utf-8"))
BOUNDARY = json.loads((ROOT / "data/reference/permian_boundary.json").read_text(encoding="utf-8"))
TODAY = date(2026, 12, 13)
# Points known to fall in each area (lon, lat)
MIDLAND, PECOS, ANDREWS_CBP, DALLAS = (-102.08, 32.0), (-103.5, 31.4), (-102.55, 32.32), (-96.8, 32.78)


# ── area ──

def test_boundary_reference_is_the_eia_outline():
    src = BOUNDARY["source"]
    assert src["download"].startswith("https://www.eia.gov/") and len(src["zip_sha256"]) == 64
    assert {s["key"] for s in BOUNDARY["subbasins"]} == set(E.SUBBASIN_KEYS.values())
    assert abs(BOUNDARY["extent"]["area_km2"] - 165329.8) < 1
    ring = BOUNDARY["extent"]["rings"][0]
    assert ring[0] == ring[-1] and len(ring) > 100


def test_points_are_assigned_to_basin_and_subbasin():
    lon, lat = zip(MIDLAND, PECOS, ANDREWS_CBP, DALLAS)
    inb, sub = E.assign_area(lon, lat, BOUNDARY)
    assert list(inb) == [True, True, True, False]
    assert list(sub) == ["midland", "delaware", "cbp", ""]


def test_grid_cell_centres():
    assert list(E.grid_cell(np.array([-102.04, -102.11]), 0.1)) == [-102.05, -102.15]


# ── synthetic inputs ──

def texnet_df(extra=()):
    rows = []
    for y in range(2017, 2027):
        for m in range(1, 13):
            if y == 2026 and m == 12:
                continue
            n = 10 if y < 2025 else 13  # more events in the last 12 months than before
            for i in range(n):
                rows.append({"event_id": f"tx{y}{m:02d}{i}", "review": "final", "date": f"{y}-{m:02d}-{i + 1:02d}", "time": "01:00:00",
                             "ml": 2.0 + (i % 4) * 0.5, "lat": PECOS[1], "lon": PECOS[0], "depth_km": 5.0, "event_type": "earthquake"})
    rows.append({"event_id": "far", "review": "final", "date": "2026-11-02", "time": "01:00:00", "ml": 3.5,
                 "lat": DALLAS[1], "lon": DALLAS[0], "depth_km": 5.0, "event_type": "earthquake"})
    rows.append({"event_id": "big", "review": "preliminary", "date": "2026-12-10", "time": "02:00:00", "ml": 4.4,
                 "lat": MIDLAND[1], "lon": MIDLAND[0], "depth_km": 3.0, "event_type": "earthquake"})
    rows += list(extra)
    df = pd.DataFrame(rows)
    df["file_year"] = df["date"].str[:4].astype(int)
    return df


def ggfr_df():
    rows = []
    for y in range(2012, 2026):
        rows.append({"site": "a", "lat": MIDLAND[1], "lon": MIDLAND[0], "country": "United States", "year": y, "field_type": "OIL", "volume_mcm": 100.0 + y - 2012})
        rows.append({"site": "b", "lat": PECOS[1], "lon": PECOS[0], "country": "United States", "year": y, "field_type": "GAS", "volume_mcm": 50.0})
        rows.append({"site": "c", "lat": DALLAS[1], "lon": DALLAS[0], "country": "United States", "year": y, "field_type": "OIL", "volume_mcm": 150.0})
        for k in range(600):  # enough locations to pass the site check, with no volume
            rows.append({"site": f"z{k}", "lat": 31.0 + k * 1e-4, "lon": -102.5, "country": "United States", "year": y, "field_type": "OIL", "volume_mcm": 0.0})
    return pd.DataFrame(rows)


def epa_dfs(ch4_2023=200.0):
    rows = []
    for y in range(2011, 2024):
        for f in range(25):
            basin = "430 - Permian Basin" if y >= 2015 else ""
            for cat, ch4 in (("Natural Gas Pneumatic Devices [98.236(b)]", 10.0), ("Combustion Equipment at Onshore Petroleum and Natural Gas Production Facilities [98.236(z)", 2.0)):
                v = ch4 * (ch4_2023 / 200.0 if y == 2023 else 1)
                rows.append({"basin_associated_with_facility": basin, "industry_segment": "Onshore petroleum and natural gas production [98.230(a)(2)]",
                             "facility_id": f"p{f}", "reporting_category": cat, "reporting_year": str(y),
                             "total_reported_ch4_emissions": str(v), "total_reported_co2_emissions": "100", "total_reported_n2o_emissions": "0.1"})
            rows.append({"basin_associated_with_facility": "220 - Gulf Coast Basin (LA, TX)" if y >= 2015 else "",
                         "industry_segment": "Onshore petroleum and natural gas production [98.230(a)(2)]", "facility_id": f"g{f}",
                         "reporting_category": "Equipment Leaks Surveys and Population Counts [98.236(q,r)]", "reporting_year": str(y),
                         "total_reported_ch4_emissions": "5", "total_reported_co2_emissions": "1", "total_reported_n2o_emissions": "0"})
    em = pd.DataFrame(rows)
    ov = pd.DataFrame([{"industry_segment": "Onshore petroleum and natural gas production [98.230(a)(2)]", "reporting_year": str(y),
                        "facility_id": "p0", "oil_prod_cal_year_for_sales": str(2.0e6 * 365)} for y in range(2015, 2024)])
    return em, ov


def rrc_df():
    return pd.DataFrame([{"objectid": i, "api": f"{i:08d}", "lon": PECOS[0] + (i % 50) * 0.01, "lat": PECOS[1] + (i // 50) * 0.01}
                         for i in range(6000)])


def permian_df():
    per = pd.period_range("2014-01", "2027-12", freq="M")
    st = ["actual" if p <= pd.Period("2026-08", "M") else ("estimate" if p <= pd.Period("2026-11", "M") else "forecast") for p in per]
    return pd.DataFrame({"period": [p.strftime("%Y-%m-01") for p in per], "crude_oil_prod": 4.0, "gas_marketed_prod": 20.0, "data_status": st})


# ── builders ──

def test_seismicity_counts_window_and_alerts():
    b, t, checks = E.build_seismicity(texnet_df(), BOUNDARY, CFG, TODAY)
    assert all(c["status"] == "pass" for c in checks), checks
    assert t["status"].iloc[-1] == "partial" and t["period"].iloc[-1] == "2026-12"
    nov = t.set_index("period").loc["2026-11"]
    assert nov["events_ml2"] == 13 and nov["ml2_delaware"] == 13  # the Dallas event is outside the outline
    assert nov["events_ml3"] == 6 and nov["events_ml4"] == 0
    w = b["window"]
    assert w["last"] == ["2025-12", "2026-11"] and w["last_ml2"] == 156 and w["previous_ml2"] == 10 * 1 + 13 * 11
    assert b["recent"]["large"][0]["sub"] == "midland" and b["recent"]["large"][0]["ml"] == 4.4
    al = {a["id"]: a for a in E.alerts_seismicity(b, CFG)}
    assert al["seis_large"]["level"] == "alert" and "Midland Basin" in al["seis_large"]["evidence"]
    assert al["seis_12m_ml2"]["level"] in ("ok", "watch", "alert")
    for a in al.values():
        assert a["caution"] and a["rule"]
    assert 4.4 in b["points"]["ml"] and len(b["points"]["ml"]) == sum(1 for v in b["points"]["ml"] if v >= 3.0)


def test_seismicity_text_never_attributes_cause():
    b, _, _ = E.build_seismicity(texnet_df(), BOUNDARY, CFG, TODAY)
    txt = json.dumps(E.alerts_seismicity(b, CFG)) + " ".join(E.GUARDRAILS)
    assert not re.search(r"caused by|due to injection|triggered by|because of", txt, re.I)
    assert "does not attribute" in txt or "not attributed" in txt


def test_flaring_sums_share_and_intensity():
    b, t, checks = E.build_flaring(ggfr_df(), BOUNDARY, permian_df(), CFG)
    assert all(c["status"] == "pass" for c in checks), checks
    r = t.set_index("year").loc[2020]
    assert r["volume_mcm"] == pytest.approx(158.0) and r["us_volume_mcm"] == pytest.approx(308.0)
    assert r["share_us_pct"] == pytest.approx(158 / 308 * 100, abs=0.01)
    assert r["volume_mcm_midland"] == pytest.approx(108.0) and r["volume_mcm_delaware"] == pytest.approx(50.0)
    assert r["intensity_m3_per_bbl"] == pytest.approx(158e6 / (4.0e6 * 366), abs=1e-3)
    assert r["flared_pct_of_marketed_gas"] == pytest.approx(158e6 * 35.3147 / 1e9 / 366 / 20 * 100, abs=0.01)
    assert pd.isna(t.set_index("year").loc[2013, "intensity_m3_per_bbl"])  # no production data before 2014: left empty
    assert r["active_sites"] == 2 and b["latest_year"] == 2025


def test_methane_basins_sources_and_units_apart():
    em, ov = epa_dfs()
    b, bt, st, checks = E.build_methane(em, ov, permian_df(), CFG)
    assert all(c["status"] == "pass" for c in checks), checks
    assert bt["year"].min() == 2015  # years without basin are left out
    p = bt[(bt["year"] == 2020) & (bt["basin_code"] == "430")].iloc[0]
    assert p["ch4_t"] == pytest.approx(300.0) and p["facilities"] == 25 and p["ch4_rank"] == 1
    assert p["ch4_share_us_pct"] == pytest.approx(300 / 425 * 100, abs=0.01)
    assert set(st["source"]) == {"Natural gas pneumatic devices", "Combustion equipment"}  # truncated label still mapped
    assert "co2e" not in " ".join(bt.columns).lower()
    a = {r["year"]: r for r in b["annual"]}
    assert a[2021]["oil_coverage_pct"] == pytest.approx(50.0, abs=0.1)  # 2 M b/d reported vs 4 M b/d EIA


def test_methane_alert_on_large_rise():
    em, ov = epa_dfs(ch4_2023=300.0)
    b, *_ = E.build_methane(em, ov, permian_df(), CFG)
    al = {a["id"]: a for a in E.alerts_methane(b, CFG, TODAY)}
    assert al["ch4_yoy"]["level"] == "watch" and "+50.0%" in al["ch4_yoy"]["evidence"]
    assert al["ch4_vintage"]["level"] == "watch"  # 2023 data in 2026


# ── run: components, determinism, fallback ──

@pytest.fixture
def site(tmp_path, monkeypatch):
    (tmp_path / "data" / "processed").mkdir(parents=True)
    (tmp_path / "data" / "reference").mkdir(parents=True)
    (tmp_path / "docs").mkdir()
    shutil.copy(ROOT / "environment_config.json", tmp_path)
    shutil.copy(ROOT / "data/reference/permian_boundary.json", tmp_path / "data/reference")
    shutil.copy(ROOT / "docs" / "environment.html", tmp_path / "docs")
    permian_df().to_csv(tmp_path / "data" / "processed" / "permian.csv", index=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(E, "fetch_texnet", lambda cfg, today: texnet_df())
    monkeypatch.setattr(E, "fetch_ggfr", lambda cfg: ggfr_df())
    monkeypatch.setattr(E, "fetch_epa", lambda cfg: epa_dfs())
    monkeypatch.setattr(E, "fetch_rrc", lambda cfg, b: rrc_df())
    return tmp_path


OUTS = ["data/processed/env_seismicity_monthly.csv", "data/processed/env_flaring_annual.csv", "data/processed/env_methane_basins.csv",
        "data/processed/env_methane_sources.csv", "data/processed/environment.json", "docs/environment.js", "docs/environment.html"]


def test_run_publishes_then_is_unchanged(site):
    rec = E.run(today=TODAY)
    assert rec["outcome"] == "published" and all(c["outcome"] == "published" for c in rec["components"].values())
    first = [(site / p).read_bytes() for p in OUTS]
    assert "<noscript>" in (site / "docs/environment.html").read_text()
    assert E.run(today=TODAY)["outcome"] == "unchanged"
    assert [(site / p).read_bytes() for p in OUTS] == first  # no new data, no diff


def test_failed_source_keeps_its_previous_version(site, monkeypatch):
    E.run(today=TODAY)
    before = (site / "data/processed/env_flaring_annual.csv").read_bytes()

    def boom(cfg):
        raise E.SourceError("World Bank file unavailable")
    monkeypatch.setattr(E, "fetch_ggfr", boom)
    rec = E.run(today=TODAY)
    assert rec["components"]["flaring"]["outcome"] == "kept_previous"
    assert rec["components"]["seismicity"]["outcome"] == "published"
    assert (site / "data/processed/env_flaring_annual.csv").read_bytes() == before
    env = json.loads((site / "data/processed/environment.json").read_text())
    assert env["flaring"]["kept_previous"]["reason"] == "World Bank file unavailable"
    log = [json.loads(x) for x in (site / "data/processed/environment_log.jsonl").read_text().splitlines()]
    assert log[-1]["components"]["flaring"]["reason"] == "World Bank file unavailable"


def test_blocking_check_keeps_previous(site, monkeypatch):
    E.run(today=TODAY)
    monkeypatch.setattr(E, "fetch_rrc", lambda cfg, b: rrc_df().head(10))  # far too few wells
    rec = E.run(today=TODAY)
    assert rec["components"]["injection"]["outcome"] == "kept_previous"
    assert "rrc_wells" in rec["components"]["injection"]["reason"]


def test_first_run_without_a_source_still_publishes_the_others(site, monkeypatch):
    def boom(cfg, b):
        raise E.SourceError("down")
    monkeypatch.setattr(E, "fetch_rrc", boom)
    rec = E.run(today=TODAY)
    assert rec["outcome"] == "published" and rec["components"]["injection"]["outcome"] == "failed"
    env = json.loads((site / "data/processed/environment.json").read_text())
    assert "injection" not in env and all(r["injection_wells"] is None for r in env["context"])


# ── page and committed outputs ──

def test_page_identity_and_guardrails():
    html = (ROOT / "docs" / "environment.html").read_text(encoding="utf-8")
    assert "<!--ENV_SUMMARY-->" in html and "<!--/ENV_SUMMARY-->" in html
    assert "Correlation is not causation" in html
    assert "type:'pie'" not in html and '"pie"' not in html
    assert 'href="site.css"' in html and "--pm:#f2a33a" in html


def test_committed_outputs_are_consistent():
    env = json.loads((ROOT / "data/processed/environment.json").read_text(encoding="utf-8"))
    js = (ROOT / "docs/environment.js").read_text(encoding="utf-8")
    assert js.startswith("window.PERMIAN_ENV = ")
    assert json.loads(js[len("window.PERMIAN_ENV = "):].rstrip().rstrip(";")) == env
    ids = {s["id"] for s in env["sources"]}
    assert ids == {"texnet", "ggfr", "epa_w", "rrc", "eia_boundary", "eia_steo"}
    ggfr = next(s for s in env["sources"] if s["id"] == "ggfr")
    assert ggfr["license"] == "CC BY 4.0" and "NOAA" in ggfr["attribution"]
    for comp in ("seismicity", "flaring", "methane"):
        assert env["components"][comp]["outcome"] in ("published", "kept_previous")
    # the TexNet event list is not redistributed as a dataset
    assert not list((ROOT / "docs/data").glob("*texnet*")) and not list((ROOT / "docs/data").glob("*events*"))


def test_methane_blank_values_stay_unknown_and_warn():
    em, ov = epa_dfs()
    em["total_reported_n2o_emissions"] = None
    b, bt, st, checks = E.build_methane(em, ov, permian_df(), CFG)
    assert bt["n2o_t"].isna().all() and st["n2o_t"].isna().all()
    note = {c["check"]: c for c in checks}["ghgrp_blank_emissions"]
    assert note["status"] == "pass" and "rows leave at least one gas blank" in note["detail"]


def test_methane_without_any_permian_ch4_fails_the_check():
    em, ov = epa_dfs()
    em["total_reported_ch4_emissions"] = None
    *_, checks = E.build_methane(em, ov, permian_df(), CFG)
    assert {c["check"]: c["status"] for c in checks}["ghgrp_permian_ch4_reported"] == "fail"


def test_methane_source_with_only_blank_values_is_left_out():
    em, ov = epa_dfs()
    cols = ["total_reported_ch4_emissions", "total_reported_co2_emissions", "total_reported_n2o_emissions"]
    _, _, before, _ = E.build_methane(em, ov, permian_df(), CFG)
    extra = em.iloc[[0]].copy()
    extra["reporting_category"] = "98.236(zz) Blank source"
    extra[cols] = None
    _, _, after, _ = E.build_methane(pd.concat([em, extra], ignore_index=True), ov, permian_df(), CFG)
    assert len(after) == len(before)
