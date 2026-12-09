"""Tests for the Energy Intelligence module (python -m pytest tests/)."""
import copy
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import intelligence as I  # noqa: E402

CFG = json.loads((ROOT / "intelligence_config.json").read_text(encoding="utf-8"))


def synth(n_actual=72, n_fc=12, rigs=None, wti=None):
    """Synthetic board: n_actual actual months (rigs present) + n_fc forecast months."""
    idx = pd.date_range("2018-01-01", periods=n_actual + n_fc, freq="MS")
    t = np.arange(len(idx), dtype=float)
    crude = 3 + 0.03 * t
    newwell = 300 + 2 * t
    existing = -(280 + 1.8 * t)
    df = pd.DataFrame({
        "period": idx, "crude_oil_prod": crude, "us_crude_prod": crude * 2.1,
        "tight_oil_prod": crude * 0.9, "shale_gas_prod": 10 + 0.1 * t, "gas_marketed_prod": 14 + 0.1 * t,
        "active_rigs": rigs if rigs is not None else 300 + 5 * np.sin(t / 4),
        "new_wells_drilled": 400 + 3 * np.sin(t / 3), "new_wells_completed": 400 + 3 * np.cos(t / 3),
        "wells_drilled_per_rig": 1.3 + 0.002 * t, "ducs": 1000 - 2 * t,
        "newwell_oil_prod": newwell, "newwell_oil_per_rig": 1.0 + 0.003 * t,
        "existing_oil_change": existing, "net_oil_change": newwell + existing,
        "wti": wti if wti is not None else 70 + 5 * np.sin(t / 5),
        "completion_ratio": 1.0,
    })
    fc = df.index >= n_actual
    for col in ["active_rigs", "new_wells_drilled", "new_wells_completed", "wells_drilled_per_rig", "ducs",
                "newwell_oil_prod", "newwell_oil_per_rig", "existing_oil_change", "net_oil_change", "shale_gas_prod"]:
        df.loc[fc, col] = np.nan
    return df


@pytest.fixture
def cfg():
    c = copy.deepcopy(CFG)
    c["history"]["since"] = "2018-01"
    c["association"]["since"] = "2019-01"
    return c


def test_structure_and_evidence(cfg):
    out = I.build(synth(), cfg)
    assert out["last_actual"] == "2023-12"
    assert out["forecast_from"] == "2024-01"
    for block in ("shows", "means", "watch"):
        assert out[block], block
        for it in out[block]:
            assert it["text"] and it["topic"] in I.TOPICS
            assert it["evidence"], f"{block} item without evidence: {it['text']}"
            for e in it["evidence"]:
                assert e["series"] and e["period"], e
    json.dumps(out, allow_nan=False)        # strict JSON (no NaN)


def test_forecast_months_do_not_change_analysis(cfg):
    a = synth()
    b = a.copy()
    fc = b["active_rigs"].isna()
    b.loc[fc, ["crude_oil_prod", "wti", "us_crude_prod"]] *= 5      # wild EIA forecast
    oa, ob = I.build(a, cfg), I.build(b, cfg)
    for k in ("shows", "means", "alerts", "metrics", "associations"):
        assert oa[k] == ob[k], k
    assert oa["data_fingerprint"] != ob["data_fingerprint"]          # but the data version differs


def test_streak_and_extreme_helpers():
    s = pd.Series([1, 2, 3, 3, 2, 1, 0.5], index=pd.date_range("2020-01-01", periods=7, freq="MS"))
    assert list(I._streak(s)) == [0, 1, 2, 0, -1, -2, -3]
    ex = I.extreme_since(s)
    assert ex["kind"] == "low" and ex["record"]
    s2 = pd.Series([5, 1, 2, 4], index=pd.date_range("2020-01-01", periods=4, freq="MS"))
    ex2 = I.extreme_since(s2)
    assert ex2 == {"kind": "high", "record": False, "since": "2020-01", "months": 3, "history_from": "2020-01"}
    p = I._expanding_pctile(pd.Series([3.0, 1.0, 2.0]))
    assert list(p) == [100.0, 50.0, pytest.approx(200 / 3)]     # no look-ahead


def test_streak_alert_triggers_and_threshold_is_configurable(cfg):
    rigs = np.r_[np.full(66, 300.0), [299, 298, 297, 296, 295, 294], np.full(12, 300.0)]   # 6 declines in a row
    out = I.build(synth(rigs=rigs), cfg)
    a = {x["id"]: x for x in out["alerts"]}["rigs_decline_run"]
    assert a["status"] == "triggered" and a["value"] == 6
    assert a["history"]["current_run"] == 4                        # runs of 3,4,5,6
    for r in cfg["alerts"]:
        if r["id"] == "rigs_decline_run":
            r["value"] = 8
    a = {x["id"]: x for x in I.build(synth(rigs=rigs), cfg)["alerts"]}["rigs_decline_run"]
    assert a["status"] == "clear"
    for r in cfg["alerts"]:
        if r["id"] == "rigs_decline_run":
            r["value"] = 7
    a = {x["id"]: x for x in I.build(synth(rigs=rigs), cfg)["alerts"]}["rigs_decline_run"]
    assert a["status"] == "near"


def test_breakeven_from_config(cfg):
    cfg["breakeven"]["value"] = 200
    out = I.build(synth(), cfg)
    a = {x["id"]: x for x in out["alerts"]}["wti_below_breakeven"]
    assert a["status"] == "triggered"
    assert any(w.get("alert_id") == "wti_below_breakeven" for w in out["watch"])


def test_net_negative_and_arithmetic(cfg):
    df = synth()
    act = df["active_rigs"].notna()
    df.loc[act, "existing_oil_change"] = -(df.loc[act, "newwell_oil_prod"] + 15)
    df.loc[act, "net_oil_change"] = -15
    out = I.build(df, cfg)
    assert {x["id"]: x for x in out["alerts"]}["net_change_negative"]["status"] == "triggered"
    txt = " ".join(m["text"] for m in out["means"] if m["topic"] == "decline")
    assert "15 k bbl/d higher" in txt and "not a projection" in txt


def test_associations_are_labelled_not_causal(cfg):
    out = I.build(synth(), cfg)
    for m in out["means"]:
        low = m["text"].lower()
        assert "caused by" not in low and "because of" not in low
        if m["kind"] == "association":
            assert "association" in low and "r = " in m["text"]
            assert re.search(r"n = \d+", m["text"])


def test_unusual_move_flagged_without_cause(cfg):
    wti = np.r_[np.full(71, 70.0) + np.sin(np.arange(71)) * 0.5, [40.0], np.full(12, 60.0)]
    out = I.build(synth(wti=wti), cfg)
    al = {x["id"]: x for x in out["alerts"]}
    assert al["wti_mom_unusual"]["status"] == "triggered"
    assert al["wti_mom_swing"]["status"] == "triggered"
    assert any("no information on its cause" in m["text"] for m in out["means"])


def test_revisions_tracked_against_previous_data_version(cfg):
    a = synth()
    first = I.build(a, cfg)
    b = a.copy()
    b.loc[60, "ducs"] = b.loc[60, "ducs"] * 1.05               # EIA revises one month by 5%
    second = I.build(b, cfg, previous=first)
    items = second["revisions"]["items"]
    assert len(items) == 1 and items[0]["series"] == "ducs" and items[0]["period"] == "2023-01"
    assert any(w["kind"] == "revision" for w in second["watch"])
    # re-running on the same data keeps the same baseline (revisions are not lost)
    third = I.build(b, cfg, previous=second)
    assert third["revisions"]["items"] == items


def test_real_dataset_runs():
    src = ROOT / "data/processed/permian.csv"
    if not src.exists():
        pytest.skip("no processed data")
    out = I.build(pd.read_csv(src), CFG)
    assert out["shows"] and out["means"] and out["watch"] and len(out["alerts"]) == len(CFG["alerts"])
    assert all(a["status"] != "unavailable" for a in out["alerts"])
