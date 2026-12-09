"""Tests for the data-quality checks (quality.py)."""
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import quality as q  # noqa: E402

BOARD = pd.read_csv(ROOT / "data/processed/permian.csv", parse_dates=["period"])
_REAL = BOARD.loc[BOARD["active_rigs"].notna(), "period"].max()
HOY = (_REAL + pd.DateOffset(months=1, days=8)).to_pydatetime()   # a typical run date for this data


def by_id(df, **kw):
    return {c["id"]: c for c in q.controles(df, hoy=HOY, **kw)}


def test_current_board_passes():
    c = by_id(BOARD, previo=BOARD)
    assert q.resumen(list(c.values())) != "fail", [x for x in c.values() if x["estado"] == "fail"]
    assert c["revisiones"]["detalle"] == "no overlapping values changed"


def test_data_status_three_way_split():
    st = q.estado_datos(BOARD)
    real = BOARD.loc[BOARD["active_rigs"].notna(), "period"].max()
    assert (st[BOARD["period"] > real] == "forecast").all()
    assert st[BOARD["period"] <= real].value_counts()["estimate"] == q.MESES_ESTIMADOS
    assert st.iloc[0] == "actual"


def test_duplicates_and_gaps_fail():
    dup = pd.concat([BOARD, BOARD.iloc[[5]]])
    assert by_id(dup)["duplicados"]["estado"] == "fail"
    gap = BOARD.drop(index=10)
    assert by_id(gap)["fechas"]["estado"] == "fail"
    nul = BOARD.copy()
    nul.loc[20, "wti"] = None
    assert by_id(nul)["nulos"]["estado"] == "fail"


def test_schema_types():
    bad = BOARD.copy()
    bad["wti"] = bad["wti"].astype(str)
    assert by_id(bad)["esquema"]["estado"] == "fail"
    extra = BOARD.assign(mystery=1.0)
    assert by_id(extra)["esquema"]["estado"] == "warn"
    st = BOARD.assign(data_status="guess")
    assert by_id(st)["esquema"]["estado"] == "fail"


def test_temporal_consistency():
    fut = BOARD.copy()
    real = fut.loc[fut["active_rigs"].notna(), "period"].max()
    fut.loc[fut["period"] > real, "ducs"] = 900          # an "activity forecast"
    c = by_id(fut)["temporal"]
    assert c["estado"] == "fail" and "ducs" in c["detalle"]
    early = {c["id"]: c for c in q.controles(BOARD, hoy=(_REAL + pd.DateOffset(days=14)).to_pydatetime())}
    assert early["temporal"]["estado"] == "fail"           # latest month not complete yet


def test_anomaly_warns():
    a = BOARD.copy()
    real_i = a.index[a["active_rigs"].notna()].max()
    a.loc[real_i, "active_rigs"] = a.loc[real_i - 1, "active_rigs"] * 3
    c = by_id(a)["anomalias"]
    assert c["estado"] == "warn" and "active_rigs" in c["detalle"]


def test_units_against_reference():
    ref = {"COPRPM": "million barrels per day"}
    assert by_id(BOARD, unidades=ref, unidades_ref=ref)["unidades"]["estado"] == "pass"
    assert by_id(BOARD, unidades={"COPRPM": "thousand barrels per day"}, unidades_ref=ref)["unidades"]["estado"] == "fail"


def test_revisions():
    prev = BOARD.copy()
    prev.loc[100, "ducs"] *= 1.08
    assert by_id(BOARD, previo=prev)["revisiones"]["estado"] == "warn"
    prev.loc[100, "ducs"] *= 2
    assert by_id(BOARD, previo=prev)["revisiones"]["estado"] == "fail"
    shrunk = BOARD.iloc[12:]                                # history lost
    assert by_id(shrunk, previo=BOARD)["revisiones"]["estado"] == "fail"
