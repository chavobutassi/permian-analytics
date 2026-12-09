"""Tests for the Permian vs Vaca Muerta comparison (python -m pytest tests/)."""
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
import international as X  # noqa: E402
import intelligence  # noqa: E402

CFG = json.loads((ROOT / "international_config.json").read_text(encoding="utf-8"))
TODAY = pd.Timestamp("2026-12-09")


def permian(n_actual=150, n_fc=12):
    idx = pd.date_range("2014-01-01", periods=n_actual + n_fc, freq="MS")
    t = np.arange(len(idx), dtype=float)
    df = pd.DataFrame({"period": idx, "crude_oil_prod": 1.5 + 0.035 * t, "gas_marketed_prod": 8 + 0.15 * t,
                       "new_wells_completed": 450 + 0 * t, "active_rigs": 300 + 0 * t})
    df["data_status"] = "actual"
    df.loc[n_actual - 3:n_actual - 1, "data_status"] = "estimate"
    df.loc[n_actual:, "data_status"] = "forecast"
    df.loc[n_actual:, ["new_wells_completed", "active_rigs"]] = np.nan
    return df


def vm_raw(months=None, end="2026-10", companies=("YPF", "Vista Energy"), mutate=None):
    months = months or list(pd.period_range("2010-01", end, freq="M").astype(str))
    rows, wells = [], []
    for i, m in enumerate(months):
        for j, c in enumerate(companies):
            rows.append({"anio_mes": m, "anio": int(m[:4]), "mes": int(m[5:]), "empresa_grupo": c,
                         "petroleo_m3": 10000.0 * (1 + i) * (j + 1), "gas_mm3": 20000.0 * (1 + i),
                         "agua_m3": 1.0, "boe": 1.0, "pozos_activos": 10 + i})
            wells.append({"anio_mes_inicio": m, "empresa_grupo": c, "pozos_nuevos": 3 + j})
    prod, nw = pd.DataFrame(rows), pd.DataFrame(wells)
    if mutate:
        prod, nw = mutate(prod, nw)
    return {"production": ("﻿" + prod.to_csv(index=False)).encode("utf-8"),
            "new_wells": nw.to_csv(index=False).encode("utf-8"),
            "metadata": json.dumps({"ejecutado_utc": "2026-12-03T00:00:00+00:00", "pozos": 3740}).encode()}


def status(checks, name):
    return next(c["status"] for c in checks if c["check"] == name)


# ── normalization ──

def test_units_conversion():
    m, checks, _ = X.normalize_vm(vm_raw(), CFG, TODAY)
    assert status(checks, "schema") == "pass"
    p = pd.Period("2026-10", "M")
    oil_m3 = m.loc[p, "oil_kbd"] * 31 * 1000 / 6.2898
    i = len(pd.period_range("2010-01", "2026-10", freq="M")) - 1
    assert oil_m3 == pytest.approx(10000.0 * (1 + i) * 3)        # two companies: ×1 and ×2
    gas_km3 = m.loc[p, "gas_bcfd"] * 31 * 1e9 / 35.3147 / 1000
    assert gas_km3 == pytest.approx(20000.0 * (1 + i) * 2)
    assert m.loc[p, "producing_wells"] == 2 * (10 + i)


def test_provisional_and_censored_new_wells():
    m, _, _ = X.normalize_vm(vm_raw(), CFG, TODAY)
    assert list(m["status"].iloc[-3:]) == ["provisional"] * 3
    assert (m["status"].iloc[:-3] == "reported").all()
    assert m.loc[pd.Period("2011-12", "M"), "new_wells"] != m.loc[pd.Period("2011-12", "M"), "new_wells"]  # NaN
    assert m.loc[pd.Period("2012-01", "M"), "new_wells"] == 7


def test_permian_excludes_forecast():
    p = X.normalize_permian(permian())
    assert "forecast" not in set(p["status"])
    assert str(p.index.max()) == str(pd.Period("2014-01", "M") + 149)
    assert p["oil_kbd"].iloc[0] == pytest.approx(1500)


# ── checks ──

def test_duplicates_fail():
    def dup(prod, nw):
        return pd.concat([prod, prod.tail(1)]), nw
    m, checks, _ = X.normalize_vm(vm_raw(mutate=dup), CFG, TODAY)
    assert m.empty and status(checks, "duplicates") == "fail"


def test_missing_column_fails():
    def drop(prod, nw):
        return prod.drop(columns=["gas_mm3"]), nw
    m, checks, _ = X.normalize_vm(vm_raw(mutate=drop), CFG, TODAY)
    assert m.empty and status(checks, "schema") == "fail"


def test_negative_fails():
    def neg(prod, nw):
        prod.loc[5, "petroleo_m3"] = -1
        return prod, nw
    _, checks, _ = X.normalize_vm(vm_raw(mutate=neg), CFG, TODAY)
    assert status(checks, "negatives") == "fail"


def test_recent_gap_fails_and_stale_warns():
    months = [m for m in pd.period_range("2010-01", "2026-03", freq="M").astype(str) if m != "2025-06"]
    _, checks, _ = X.normalize_vm(vm_raw(months=months), CFG, TODAY)
    assert status(checks, "continuity") == "fail"
    assert status(checks, "freshness") == "warn"


def test_unit_change_fails():
    def huge(prod, nw):
        prod["petroleo_m3"] *= 1e4
        return prod, nw
    _, checks, _ = X.normalize_vm(vm_raw(mutate=huge), CFG, TODAY)
    assert status(checks, "units") == "fail"


# ── comparison ──

def test_build_findings_have_evidence_and_no_causal_words():
    vm, _, _ = X.normalize_vm(vm_raw(), CFG, TODAY)
    out = X.build(permian(), vm, CFG)
    assert out["findings"]
    for f in out["findings"]:
        assert f["evidence"], f["text"]
        for e in f["evidence"]:
            assert re.fullmatch(r"\d{4}-\d{2}", e["period"])
        assert not re.search(r"\b(because|due to|driven by|will|forecast to)\b", f["text"], re.I), f["text"]
    assert out["common_latest"] == min(out["basins"]["permian"]["latest"], out["basins"]["vaca_muerta"]["latest"]) == "2026-06"
    assert out["basins"]["permian"]["flagged"][1] == out["basins"]["permian"]["latest"]
    assert out["basins"]["vaca_muerta"]["snapshot"]["rigs"] is None


def test_ratios_arithmetic():
    vm, _, _ = X.normalize_vm(vm_raw(), CFG, TODAY)
    d = X.derive(vm, 2019)
    p = pd.Period("2026-10", "M")
    assert d.at[p, "new_wells_12m"] == 12 * 7
    assert d.at[p, "oil_per_new_well_12m"] == pytest.approx(d.at[p, "oil_12m"] * 1000 / 84)
    assert d.at[p, "net_add_per_new_well_12m"] == pytest.approx((d.at[p, "oil_12m"] - d.at[p - 12, "oil_12m"]) * 1000 / 84)
    base = d.loc[[q for q in d.index if q.year == 2019], "oil_kbd"].mean()
    assert d.at[p, "oil_index"] == pytest.approx(d.at[p, "oil_kbd"] / base * 100)


# ── run: publish, keep previous ──

@pytest.fixture
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data/processed").mkdir(parents=True)
    (tmp_path / "docs").mkdir()
    permian().to_csv(tmp_path / "data/processed/permian.csv", index=False)
    return tmp_path


def _serve(monkeypatch, raw):
    monkeypatch.setattr(X, "fetch_vm", lambda cfg: {"raw": raw, "origin": "download", "location": "test", "fetched_at": "t"})


def test_run_publishes_and_is_stable(workdir, monkeypatch):
    _serve(monkeypatch, vm_raw())
    rec = X.run(CFG, TODAY)
    assert rec["outcome"] == "published"
    out = json.loads((workdir / "data/processed/international.json").read_text())
    js = (workdir / "docs/international.js").read_text()
    assert js.startswith("window.PERMIAN_INTL = ")
    assert out["fingerprints"]["permian"] == intelligence.fingerprint(pd.read_csv(workdir / "data/processed/permian.csv"))
    first = out["generated_at"]
    X.run(CFG, TODAY)
    again = json.loads((workdir / "data/processed/international.json").read_text())
    assert again["generated_at"] == first          # same inputs → same build time
    assert len((workdir / "data/processed/international_log.jsonl").read_text().splitlines()) == 2


def test_run_keeps_previous_on_bad_input(workdir, monkeypatch):
    _serve(monkeypatch, vm_raw())
    X.run(CFG, TODAY)
    good = json.loads((workdir / "data/processed/international.json").read_text())

    def dup(prod, nw):
        return pd.concat([prod, prod.tail(1)]), nw
    _serve(monkeypatch, vm_raw(mutate=dup))
    rec = X.run(CFG, TODAY)
    assert rec["outcome"] == "kept_previous"
    kept = json.loads((workdir / "data/processed/international.json").read_text())
    assert kept["findings"] == good["findings"]
    assert kept["last_attempt"]["outcome"] == "kept_previous"
    assert "duplicates" in kept["last_attempt"]["reason"]


def test_run_source_down_without_previous_fails(workdir, monkeypatch):
    def down(cfg):
        raise X.SourceError("HTTP 503")
    monkeypatch.setattr(X, "fetch_vm", down)
    rec = X.run(CFG, TODAY)
    assert rec["outcome"] == "failed"
    assert not (workdir / "data/processed/international.json").exists()


def test_get_retries_transient_then_fails_fast(monkeypatch):
    calls = []

    class R:
        def __init__(self, code):
            self.status_code, self.content = code, b"ok"

    seq = [R(503), R(200)]
    monkeypatch.setattr(X.requests, "get", lambda *a, **k: calls.append(1) or seq.pop(0))
    monkeypatch.setattr(X.time, "sleep", lambda s: None)
    assert X._get("u") == b"ok" and len(calls) == 2
    monkeypatch.setattr(X.requests, "get", lambda *a, **k: R(404))
    with pytest.raises(X.SourceError):
        X._get("u")


def test_fetch_falls_back_to_cache(tmp_path, monkeypatch):
    monkeypatch.delenv("VM_DATA_DIR", raising=False)
    monkeypatch.setattr(X, "VM_CACHE", tmp_path)
    raw = vm_raw()
    for k, name in CFG["vaca_muerta"]["files"].items():
        (tmp_path / name).write_bytes(raw[k])

    def down(url):
        raise X.SourceError("HTTP 503")
    monkeypatch.setattr(X, "_get", down)
    src = X.fetch_vm(CFG)
    assert src["origin"] == "cache" and "503" in src["download_error"]


def test_fingerprint_ignores_one_ulp():
    df = permian()
    a = intelligence.fingerprint(df)
    d2 = df.copy()
    d2["crude_oil_prod"] = np.nextafter(d2["crude_oil_prod"].to_numpy(), np.inf)
    assert intelligence.fingerprint(d2) == a
