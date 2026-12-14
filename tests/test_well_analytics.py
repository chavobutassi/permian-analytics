"""Tests of well_analytics.py: parsing, normalisation, completeness, performance indicators and Arps fits.

Small hand-written fixtures exercise the code paths; they are test inputs only and are never published."""
import json

import numpy as np
import pandas as pd
import pytest

import well_analytics as W

CFG = W.load_config()


def _page(api="3001500001"):
    def rows(vals):
        names = list(W.MONTHS)
        return "".join(f"<tr><td align=left>{names[i]}</td>" + "".join(f"<td align=center>{v}</td>" for v in r) + "<tr>"
                       for i, r in enumerate(vals))
    y1 = [(0, 0, 0, 0, 0, 0)] * 10 + [(3000, 6000, 9000, 20, 3000, 6000), (2500, 5000, 7000, 30, 5500, 11000)]
    y2 = [(2000, 4500, 6000, 31, 0, 0)] * 6 + [(0, 0, 0, 0, 0, 0)] * 6
    return ("<html><b>Year:  2024</b></td></tr><tr><td><b>Pool Name:  PURPLE SAGE; WOLFCAMP (GAS)   </b></td></tr>" + rows(y1)
            + "<b>Year:  2025</b></td></tr><tr><td><b>Pool Name:  PURPLE SAGE; WOLFCAMP (GAS)   </b></td></tr>" + rows(y2) + "</html>")


def test_parse_gotech_well_reads_every_month():
    d = W.parse_gotech_well(_page(), "3001500001")
    assert len(d) == 24
    assert d["pool"].iloc[0] == "PURPLE SAGE; WOLFCAMP (GAS)"
    nov = d[d["month"] == "2024-11"].iloc[0]
    assert (nov["oil_bbl"], nov["gas_mcf"], nov["water_bbl"], nov["days"]) == (3000, 6000, 9000, 20)


def test_monthly_drops_unreported_months_and_sums_pools():
    m = W.parse_gotech_well(_page(), "3001500001")
    m2 = m.assign(pool="OTHER POOL", oil_bbl=m["oil_bbl"] // 2, gas_mcf=0, water_bbl=0, days=0)
    h = pd.DataFrame({"api": ["3001500001"], "last_reported": ["2025-06"]})
    out = W.nm_monthly_wells(pd.concat([m, m2]), h, cutoff="2025-12")
    assert out["month"].min() == "2024-11"          # leading zeros are not production
    assert out["month"].max() == "2025-06"          # after the last report: not reported, not zero
    assert out.loc[out["month"] == "2024-11", "oil_bbl"].item() == 4500
    out2 = W.nm_monthly_wells(m, h, cutoff="2025-03")
    assert out2["month"].max() == "2025-03"         # completeness cut-off wins when earlier


def test_completeness_cutoff_skips_partially_reported_months():
    last = pd.Series(["2026-09"] * 90 + ["2026-10"] * 40 + ["2026-08"] * 5)
    assert W.completeness_cutoff(last, 3, 0.9) == "2026-09"
    assert W.completeness_cutoff(pd.Series(["2026-10"] * 100), 3, 0.9) == "2026-10"


def test_formation_rules():
    r = CFG["formations"]
    assert W.formation_of("MAROON CLIFFS; BONE SPRING", r) == "Bone Spring"
    assert W.formation_of("PURPLE SAGE;WOLFCAMP (GAS)", r) == "Wolfcamp"
    assert W.formation_of("SPRABERRY (TREND AREA)", r) == "Spraberry"
    assert W.formation_of("WOLFBONE", r) == "Wolfbone"
    assert W.formation_of("SOMETHING", r) == "Other"
    assert W.formation_of("  ", r) == "Not reported"


def test_month_helpers():
    assert W._ym_add("2025-11", 3) == "2026-02"
    assert W._ym_add("2025-01", -1) == "2024-12"
    assert W._ym_diff("2026-02", "2025-11") == 3
    assert W._days_in("2024-02") == 29


@pytest.mark.parametrize("b", [0.0, 0.5, 1.0, 1.4])
def test_arps_fit_recovers_parameters(b):
    t = np.arange(36.0)
    q = W.arps_rate(t, 900.0, 0.15, b)
    model = {0.0: "exponential", 1.0: "harmonic"}.get(b, "hyperbolic")
    p = W.fit_arps(t, q, model)
    assert p["qi"] == pytest.approx(900, rel=0.02)
    assert p["di"] == pytest.approx(0.15, rel=0.06)
    assert p["b"] == pytest.approx(b, abs=0.03)
    assert p["r2_log"] > 0.999


def test_fit_is_deterministic():
    t = np.arange(30.0)
    q = W.arps_rate(t, 500, 0.1, 0.8) * (1 + 0.05 * np.sin(t))
    assert W.fit_arps(t, q, "hyperbolic") == W.fit_arps(t, q, "hyperbolic")


def _well(n=40, b=0.9, start="2022-01"):
    months = [W._ym_add(start, k) for k in range(n)]
    rate = np.r_[200.0, 600.0, W.arps_rate(np.arange(n - 2), 800, 0.12, b)]
    days = np.array([W._days_in(m) for m in months])
    return pd.DataFrame({"well_id": "NM-1", "month": months, "oil_bbl": np.round(rate * days), "gas_mcf": np.round(rate * days * 3),
                         "water_bbl": np.round(rate * days * 2), "days": days})


def test_decline_well_peak_window_holdout_and_projection():
    w = _well()
    w.loc[20, "oil_bbl"] = 0                          # a shut-in month is left out of the fit
    d = W.decline_well(w, CFG)
    assert d["fit_start"] == "2022-03" and d["peak_k"] == 2
    assert d["points"] == 37
    assert d["train_end"] == W._ym_add(d["fit_end"], -CFG["dca"]["holdout_months"])
    assert abs(d["holdout"]["hyperbolic"]["error_pct"]) < 2
    p = W.projection(d, "hyperbolic", CFG)
    assert len(p["proj"]) == CFG["dca"]["forecast_months"] and p["proj_months"][0] == W._ym_add(d["fit_end"], 1)
    assert p["proj"][0] < p["fit"][-1]


def test_decline_well_needs_enough_history():
    assert W.decline_well(_well(n=15), CFG) is None


def test_well_metrics_leave_short_histories_empty():
    m = W.well_metrics(_well(n=10), CFG)
    assert m["cum6_oil_bbl"] is not None and m["cum12_oil_bbl"] is None and m["cum24_oil_bbl"] is None
    assert m["ip_oil_bpd"] == pytest.approx(800, rel=0.01)
    assert m["water_cut_last12_pct"] == pytest.approx(200 / 3, rel=0.01)
    assert m["gor_last12_scf_bbl"] == pytest.approx(3000, rel=0.01)


def test_tx_keeps_only_single_well_oil_leases():
    wc = pd.DataFrame({"OIL_GAS_CODE": ["O", "O", "O", "G"], "DISTRICT_NO": "10", "LEASE_NO": ["1", "2", "2", "3"],
                       "WELL_NO": ["1H", "1", "2", "1"], "API_COUNTY_CODE": ["329", "329", "329", "329"],
                       "API_UNIQUE_NO": ["40001", "40002", "40003", "40004"], "COUNTY_NAME": "MIDLAND", "DISTRICT_NAME": "08"})
    lc = pd.DataFrame({"OIL_GAS_CODE": ["O", "O", "O", "G"], "DISTRICT_NO": "10", "LEASE_NO": ["1", "1", "2", "3"],
                       "CYCLE_YEAR": "2025", "CYCLE_YEAR_MONTH": ["202501", "202502", "202501", "202501"], "OPERATOR_NO": "9",
                       "FIELD_NO": "1", "LEASE_OIL_PROD_VOL": [100.0, 90.0, 50.0, 0.0], "LEASE_CSGD_PROD_VOL": [300.0, 280.0, 10.0, 0.0],
                       "LEASE_COND_PROD_VOL": 0.0, "LEASE_GAS_PROD_VOL": [0.0, 0.0, 0.0, 900.0], "DISTRICT_NAME": "08",
                       "LEASE_NAME": ["A 1H", "A 1H", "B", "C"], "OPERATOR_NAME": "OP", "FIELD_NAME": "SPRABERRY (TREND AREA)"})
    h, mo, st = W.tx_tables({"completions": wc, "leases": lc}, CFG)
    assert h["well_id"].tolist() == ["TX-08-1"] and h["api"].item() == "4232940001"
    assert h["formation"].item() == "Spraberry" and h["record_type"].item() == "single-well lease"
    assert mo["oil_bbl"].tolist() == [100.0, 90.0] and mo["water_bbl"].isna().all()
    assert st["single_well_leases"] == 1


def test_compare_set_spreads_over_the_ranking():
    hd = pd.DataFrame({"well_id": [f"W{i:02d}" for i in range(30)], "cum12_oil_bbl": np.arange(30) * 1000.0, "dca_model": "hyperbolic"})
    ids = W.compare_set(hd, 5)
    assert ids[0] == "W29" and ids[-1] == "W00" and len(ids) == 5


def test_run_does_nothing_when_sources_are_unchanged(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data/reference").mkdir(parents=True)
    import shutil
    from pathlib import Path
    root = Path(W.__file__).parent
    shutil.copy(root / CFG["area"]["boundary_file"], tmp_path / CFG["area"]["boundary_file"])
    cfg = json.loads(json.dumps(CFG))
    cfg_hash = W._sha(json.dumps(cfg, sort_keys=True) + str(W.METHOD_VERSION))[:16]
    prev = {"config_hash": cfg_hash, "new_mexico": {"version": "12/12/2026"}, "texas": {"version": "PDQ_DSV.zip 11/27/26 3.48 GB"}}
    W.OUT_JSON.parent.mkdir(parents=True)
    W.OUT_JSON.write_text(json.dumps(prev))
    monkeypatch.setattr(W, "gotech_status", lambda c: "12/12/2026")
    monkeypatch.setattr(W, "rrc_listing", lambda c, s: ({"file": "PDQ_DSV.zip", "date": "11/27/26", "size": "3.48 GB"}, ""))
    called = []
    monkeypatch.setattr(W, "build_new_mexico", lambda *a: called.append("nm"))
    monkeypatch.setattr(W, "build_texas", lambda *a: called.append("tx"))
    rec = W.run(cfg)
    assert rec["outcome"] == "unchanged" and not called
    assert json.loads(W.OUT_LOG.read_text().splitlines()[-1])["outcome"] == "unchanged"
