"""Tests for the multi-basin module (python -m pytest tests/)."""
import io
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import basins as B  # noqa: E402

CFG = json.loads((ROOT / "basins_config.json").read_text(encoding="utf-8"))
MONTHS = pd.period_range("2014-01", "2027-12", freq="M")
LAST_ACTUAL = pd.Period("2026-11", "M")
# Level per basin: (oil M b/d, gas Bcf/d, rigs)
LEVEL = {"permian": (6.0, 30.0, 300), "bakken": (1.2, 3.0, 40), "eagle_ford": (1.1, 8.0, 60),
         "haynesville": (0.03, 17.0, 55), "appalachia": (0.2, 36.0, 35)}


def _value(col, basin, i):
    oil, gas, rigs = LEVEL[basin]
    g = 1 + 0.002 * i
    return {"oil_mbd": oil * g, "gas_bcfd": gas * g, "rigs": rigs, "wells_drilled": rigs * 1.5, "wells_completed": rigs * 1.5,
            "ducs": rigs * 3, "newwell_oil_kbd": oil * 70, "newwell_oil_per_rig_kbd": oil * 70 / rigs,
            "existing_oil_change_kbd": -oil * 60, "newwell_gas_mmcfd": gas * 50, "newwell_gas_per_rig_mmcfd": gas * 50 / rigs,
            "existing_gas_change_mmcfd": -gas * 45, "tight_oil_mbd": oil * 0.9, "shale_gas_bcfd": gas * 0.8}[col]


def _months_for(col):
    return MONTHS if col in ("oil_mbd", "gas_bcfd") else MONTHS[MONTHS <= LAST_ACTUAL]


def permian_df():
    rows = []
    for i, p in enumerate(MONTHS):
        r = {"period": p.to_timestamp().strftime("%Y-%m-%d")}
        for col, ic in CFG["indicators"].items():
            r[ic["permian_col"]] = _value(col, "permian", i) if p in _months_for(col) else np.nan
        for col, fc in CFG["formation_indicators"].items():
            r[fc["permian_col"]] = _value(col, "permian", i) if p <= LAST_ACTUAL else np.nan
        r["us_crude_prod"] = 14.0
        r["data_status"] = "forecast" if p > LAST_ACTUAL else ("estimate" if p > LAST_ACTUAL - 3 else "actual")
        rows.append(r)
    return pd.DataFrame(rows)


def bulk_lines(mutate=None):
    """EIA bulk STEO JSON lines for every series the module reads (newest month first, as the EIA ships it)."""
    out = []
    for sid, (b, col) in B.series_map(CFG).items():
        if b == "_us":
            data = [[p.strftime("%Y%m"), 130.0] for p in MONTHS]
        elif b == "_release":
            data = [[p.strftime("%Y%m"), _value("oil_mbd", "permian", i)] for i, p in enumerate(MONTHS)]
        else:
            ms = _months_for(col) if col in CFG["indicators"] else MONTHS[MONTHS <= LAST_ACTUAL]
            data = [[p.strftime("%Y%m"), _value(col, b, list(MONTHS).index(p))] for p in ms]
        d = {"series_id": f"STEO.{sid}.M", "name": f"{sid} test series", "units": B.expected_unit(CFG, col),
             "f": "M", "last_updated": "2026-12-08T17:41:44-05:00", "data": data[::-1]}
        if mutate:
            d = mutate(d)
        if d is not None:
            out.append(json.dumps(d))
    out.append(json.dumps({"category_id": "1", "name": "not a series"}))
    out.append(json.dumps({"series_id": "STEO.COPRPM.Q", "units": "x", "data": [["2026Q1", 1]]}))
    return "\n".join(out) + "\n"


def zipped(text):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("STEO.txt", text)
    return buf.getvalue()


def bulk_src(mutate=None):
    res = B.parse_bulk(bulk_lines(mutate).encode(), sorted(B.series_map(CFG)), CFG["window"]["from"])
    res.update(origin="bulk", location="test", fetched_at="2026-12-13T00:00:00+00:00")
    return res


def status(checks, name):
    return next(c["status"] for c in checks if c["check"] == name)


# ── extraction ──

def test_parse_bulk_zip_and_text_agree():
    sids = sorted(B.series_map(CFG))
    a = B.parse_bulk(zipped(bulk_lines()), sids, "2014-01")
    b = B.parse_bulk(bulk_lines().encode(), sids, "2014-01")
    assert set(a["series"]) == set(sids)
    s = a["series"]["COPRBK"]["data"]
    assert list(s["period"][:2]) == ["2014-01", "2014-02"]  # sorted ascending, YYYY-MM
    assert s.equals(b["series"]["COPRBK"]["data"])
    assert a["release_updated"] == "2026-12-08T17:41:44-05:00"


def test_parse_bulk_rejects_non_monthly_periods():
    def bad(d):
        if d["series_id"] == "STEO.RIGSBK.M":
            d["data"][0][0] = "2026Q4"
        return d
    with pytest.raises(B.InputError):
        B.parse_bulk(bulk_lines(bad).encode(), sorted(B.series_map(CFG)), "2014-01")


def test_series_map_follows_eia_naming():
    m = B.series_map(CFG)
    assert m["COPRBK"] == ("bakken", "oil_mbd") and m["NGEOPAP"] == ("appalachia", "existing_gas_change_mmcfd")
    assert "TOPRHA" not in m and "SNGPRAP" not in m  # not published by the EIA
    assert m["NGMPPUS"] == ("_us", "us_gas_bcfd") and m["COPRPM"] == ("_release", "oil_mbd")
    assert not any(b == "permian" for b, _ in m.values())  # the reference basin is never downloaded again


def test_api_preferred_with_key_and_bulk_fallback(monkeypatch):
    calls = []
    monkeypatch.setenv("EIA_API_KEY", "dummy")
    monkeypatch.delenv("BASINS_SOURCE", raising=False)
    monkeypatch.setattr(B, "fetch_api", lambda sids: calls.append("api") or {"origin": "api"})
    monkeypatch.setattr(B, "fetch_bulk", lambda cfg, sids: calls.append("bulk") or {"origin": "bulk"})
    assert B.fetch(CFG, ["X"])["origin"] == "api"

    def boom(sids):
        raise B.SourceError("HTTP 503")
    monkeypatch.setattr(B, "fetch_api", boom)
    r = B.fetch(CFG, ["X"])
    assert r["origin"] == "bulk" and "503" in r["api_error"]
    monkeypatch.delenv("EIA_API_KEY")
    assert B.fetch(CFG, ["X"])["origin"] == "bulk"


# ── build ──

def test_common_structure_status_and_derived():
    payload, table, checks = B.build(permian_df(), bulk_src(), CFG)
    assert all(c["status"] == "pass" for c in checks), checks
    assert set(table["basin"]) == set(CFG["basins"])
    assert table.groupby("basin").size().nunique() == 1  # same months for every basin
    hay = table[table["basin"] == "haynesville"].set_index("period")
    assert hay.loc["2026-08", "status"] == "actual" and hay.loc["2026-09", "status"] == "estimate"
    assert hay.loc["2026-12", "status"] == "forecast" and pd.isna(hay.loc["2026-12", "rigs"])
    r = hay.loc["2026-11"]
    assert r["boe_kbd"] == pytest.approx(r["oil_mbd"] * 1000 + r["gas_bcfd"] * 1000 / 6, abs=0.1)
    assert pd.isna(r["tight_oil_mbd"])  # no EIA series: empty, never zero
    assert r["net_gas_change_mmcfd"] == pytest.approx(r["newwell_gas_mmcfd"] + r["existing_gas_change_mmcfd"], abs=0.2)
    shares = table[table["period"] == "2026-11"]["oil_share_group_pct"].sum()
    assert shares == pytest.approx(100, abs=0.05)
    assert payload["ranking_month"] == "2026-11" and payload["ranking_status"] == "estimate"
    # charts never receive forecast months
    assert "forecast" not in payload["basins"]["bakken"]["series"]["status"]


def test_rankings_apply_minimum_base_and_year_earlier():
    payload, _, _ = B.build(permian_df(), bulk_src(), CFG)
    rk = {r["id"]: r for r in payload["rankings"]}
    assert [e["basin"] for e in rk["oil"]["entries"]][0] == "permian"
    assert [e["basin"] for e in rk["gas"]["entries"]][0] == "appalachia"
    assert {x["basin"] for x in rk["oil_yoy"]["excluded"]} == {"haynesville"}
    assert "minimum base" in rk["oil_per_rig"]["excluded"][0]["reason"]
    assert all(e["rank_year_earlier"] for e in rk["boe"]["entries"])
    assert [e["rank"] for e in rk["boe"]["entries"]] == [1, 2, 3, 4, 5]


def test_availability_lists_missing_series_with_reason():
    payload, _, _ = B.build(permian_df(), bulk_src(), CFG)
    av = payload["availability"]
    assert av["appalachia"]["shale_gas_bcfd"]["available"] is False
    assert "Marcellus" in av["appalachia"]["shale_gas_bcfd"]["why_missing"]
    assert av["haynesville"]["shale_gas_bcfd"]["series"] == "SNGPRHA"
    assert av["bakken"]["oil_mbd"] == {"series": "COPRBK", "available": True, "first": "2014-01",
                                       "last_actual": "2026-11", "months": 155, "forecast_to": "2027-12"}


def test_unit_change_blocks():
    def unit(d):
        if d["series_id"] == "STEO.NGMPEF.M":
            d["units"] = "million cubic feet per day"
        return d
    with pytest.raises(B.InputError, match="units"):
        B.build(permian_df(), bulk_src(unit), CFG)


def test_missing_series_blocks():
    with pytest.raises(B.InputError, match="RIGSAP"):
        B.build(permian_df(), bulk_src(lambda d: None if d["series_id"] == "STEO.RIGSAP.M" else d), CFG)


def test_basins_above_us_total_fail():
    def small_us(d):
        if d["series_id"] == "STEO.NGMPPUS.M":
            d["data"] = [[p, 50.0] for p, _ in d["data"]]
        return d
    _, _, checks = B.build(permian_df(), bulk_src(small_us), CFG)
    assert status(checks, "below_us_total") == "fail"


def test_release_mismatch_and_jumps_warn():
    def other_release(d):
        if d["series_id"] == "STEO.COPRPM.M":
            d["data"] = [[p, v + 0.05] for p, v in d["data"]]
        if d["series_id"] == "STEO.COPREF.M":
            d["data"] = [[p, v * (1.6 if p == "202305" else 1)] for p, v in d["data"]]
        return d
    _, _, checks = B.build(permian_df(), bulk_src(other_release), CFG)
    assert status(checks, "same_steo_release") == "warn"
    assert status(checks, "plausible_monthly_changes") == "warn"
    assert not any(c["status"] == "fail" for c in checks)


def test_negative_production_fails():
    def neg(d):
        if d["series_id"] == "STEO.DUCSBK.M":
            d["data"][3][1] = -5
        return d
    _, _, checks = B.build(permian_df(), bulk_src(neg), CFG)
    assert status(checks, "non_negative") == "fail"


# ── run: all or nothing, deterministic ──

@pytest.fixture
def site(tmp_path, monkeypatch):
    (tmp_path / "data" / "processed").mkdir(parents=True)
    (tmp_path / "docs").mkdir()
    shutil.copy(ROOT / "basins_config.json", tmp_path)
    shutil.copy(ROOT / "docs" / "basins.html", tmp_path / "docs")
    permian_df().to_csv(tmp_path / "data" / "processed" / "permian.csv", index=False)
    (tmp_path / "STEO.zip").write_bytes(zipped(bulk_lines()))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BASINS_BULK_FILE", str(tmp_path / "STEO.zip"))
    monkeypatch.delenv("EIA_API_KEY", raising=False)
    monkeypatch.delenv("BASINS_SOURCE", raising=False)
    return tmp_path


def test_run_publishes_then_is_unchanged(site):
    assert B.run()["outcome"] == "published"
    outs = [site / "data/processed/basins_monthly.csv", site / "data/processed/basins.json", site / "docs/basins.js",
            site / "docs/basins.html"]
    first = [p.read_bytes() for p in outs]
    js = json.loads(re.sub(r"^window\.PERMIAN_BASINS = |;\n$", "", (site / "docs/basins.js").read_text()))
    assert js["source"]["origin"] == "bulk" and "local copy" in js["source"]["location"]
    assert re.search(r"Bakken \d\.\d\d million b/d", (site / "docs/basins.html").read_text())
    assert B.run()["outcome"] == "unchanged"
    assert [p.read_bytes() for p in outs] == first  # no new data, no diff
    log = [json.loads(x) for x in (site / "data/processed/basins_log.jsonl").read_text().splitlines()]
    assert [x["outcome"] for x in log] == ["published", "unchanged"]


def test_run_keeps_previous_on_failure(site):
    B.run()
    csv_before = (site / "data/processed/basins_monthly.csv").read_bytes()
    (site / "STEO.zip").write_bytes(zipped(bulk_lines(lambda d: None if d["series_id"] == "STEO.COPRHA.M" else d)))
    rec = B.run()
    assert rec["outcome"] == "kept_previous" and "COPRHA" in rec["reason"]
    assert (site / "data/processed/basins_monthly.csv").read_bytes() == csv_before
    j = json.loads((site / "data/processed/basins.json").read_text())
    assert j["last_attempt"]["outcome"] == "kept_previous"


def test_run_fails_without_any_output(site):
    (site / "STEO.zip").unlink()
    assert B.run()["outcome"] == "failed"
    assert not (site / "data/processed/basins.json").exists()


def test_permian_lineage_must_match(site):
    meta = {"linaje": [{"column": "crude_oil_prod", "eia_series": "COPRXX"}]}
    (site / "data/processed/_metadata.json").write_text(json.dumps(meta))
    rec = B.run()
    assert rec["outcome"] == "failed" and "crude_oil_prod=COPRXX" in rec["reason"]


# ── published files ──

def test_published_module_is_consistent():
    js = (ROOT / "docs" / "basins.js").read_text(encoding="utf-8")
    d = json.loads(re.sub(r"^window\.PERMIAN_BASINS = |;\n$", "", js))
    assert d["order"] == list(CFG["basins"]) and d["basins"]["permian"]["reference"]
    assert d == json.loads((ROOT / "data" / "processed" / "basins.json").read_text(encoding="utf-8"))
    t = pd.read_csv(ROOT / "data" / "processed" / "basins_monthly.csv")
    assert set(t["basin"]) == set(CFG["basins"])
    assert t.groupby("basin").size().nunique() == 1
    for b in d["order"]:
        assert d["basins"][b]["series"]["status"][-1] == "estimate"


def test_page_has_no_pie_charts_and_reads_module():
    html = (ROOT / "docs" / "basins.html").read_text(encoding="utf-8")
    assert "pie" not in re.sub(r"<!--.*?-->", "", html).lower().replace("pipeline", "")
    assert 'src="basins.js"' in html and "<!--BASINS_SUMMARY-->" in html


def test_summary_tolerates_blank_values():
    snap = {"oil_mbd": None, "gas_bcfd": 10.0, "rigs": None}
    html_ = B.summary_html({"order": ["a"], "basins": {"a": {"label": "A", "snapshot": snap}},
                            "ranking_month": "2026-11", "ranking_status": "actual"})
    assert "crude oil not reported, 10.0 Bcf/d of marketed gas, rigs not reported" in html_
