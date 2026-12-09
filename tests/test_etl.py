"""ETL tests against a simulated EIA API (no network, no real key)."""
import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import etl  # noqa: E402

KEY = "TESTKEY1234567890"
BOARD = pd.read_csv(ROOT / "data/processed/permian.csv")
LAST_ACTUAL = BOARD.loc[BOARD["active_rigs"].notna(), "period"].max()[:7]
FIRST_FC = BOARD.loc[BOARD["period"] > BOARD.loc[BOARD["active_rigs"].notna(), "period"].max(), "period"].min()[:7]


def payload_for(sid, board=BOARD, unit=None):
    col = etl.SERIES[sid]
    rows = [{"period": p[:7], "seriesId": sid, "seriesDescription": f"desc {sid}",
             "value": None if pd.isna(v) else str(v), "unit": unit or f"unit-{col}"}
            for p, v in zip(board["period"], board[col]) if not pd.isna(v)]
    return {"response": {"total": len(rows), "data": rows, "warnings": [],
                         "request": {"command": "/v2/steo/data/", "params": {"api_key": KEY}}},
            "request": {"params": {"api_key": KEY}}}


class Resp:
    def __init__(self, status=200, data=None, headers=None):
        self.status_code, self._data, self.headers = status, data, headers or {}

    def json(self):
        return self._data


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Isolated working dir with the current published files, a fake key and no sleeping."""
    (tmp_path / "data/processed").mkdir(parents=True)
    for f in ("permian.csv", "_metadata.json"):
        shutil.copy(ROOT / "data/processed" / f, tmp_path / "data/processed" / f)
    # metadata fresca: la publicación anterior fue hace 1 día
    md = json.loads((tmp_path / "data/processed/_metadata.json").read_text())
    md["generado_en"] = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    (tmp_path / "data/processed/_metadata.json").write_text(json.dumps(md))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EIA_API_KEY", KEY)
    monkeypatch.setenv("ETL_FORCE_REFRESH", "1")
    monkeypatch.setattr(etl.time, "sleep", lambda s: None)
    return tmp_path


def serve(monkeypatch, fn):
    calls = []

    def get(url, params=None, **kw):
        sid = params["facets[seriesId][]"]
        calls.append(sid)
        return fn(sid, len([c for c in calls if c == sid]))
    monkeypatch.setattr(etl.requests, "get", get)
    return calls


def run_main():
    with pytest.raises(SystemExit) as e:
        etl.main()
        raise SystemExit(0)
    return e.value.code


def last_run(env):
    return json.loads((env / "data/processed/run_log.jsonl").read_text().splitlines()[-1])


def no_key_anywhere(env):
    for p in env.rglob("*"):
        if p.is_file() and p.suffix in (".json", ".jsonl", ".log", ".csv"):
            assert KEY not in p.read_text(encoding="utf-8", errors="ignore"), p


def test_full_run_publishes_with_lineage_and_status(env, monkeypatch):
    serve(monkeypatch, lambda sid, n: Resp(200, payload_for(sid)))
    assert run_main() == 0
    out = pd.read_csv(env / "data/processed/permian.csv")
    assert set(out["data_status"]) == {"actual", "estimate", "forecast"}
    assert (out["data_status"] == "estimate").sum() == 3
    md = json.loads((env / "data/processed/_metadata.json").read_text())
    assert len([x for x in md["linaje"] if "eia_series" in x]) == len(etl.SERIES)
    assert all(x["source"] == "api" and x["payload_sha256"] for x in md["linaje"] if "eia_series" in x)
    assert [p["step"] for p in md["transformaciones"]][:2] == ["extract_merge", "normalize_period"]
    assert md["estado_datos"]["forecast"]["from"] == FIRST_FC
    import intelligence
    assert md["data_fingerprint"] == intelligence.fingerprint(out)    # same version export_web will see
    r = last_run(env)
    assert r["outcome"] == "published" and r["checks"]["status"] in ("pass", "warn")
    lu = json.loads((env / "data/processed/last_update.json").read_text())
    assert lu["last_success"] == lu["last_attempt"] and lu["last_actual_month"] == LAST_ACTUAL
    assert json.loads((env / "data/reference/eia_units.json").read_text())["units"]["COPRPM"] == "unit-crude_oil_prod"
    cache = json.loads((env / "data/raw/COPRPM.json").read_text())
    assert "request" not in cache["response"]
    pq = pytest.importorskip("pyarrow") and pd.read_parquet(env / "data/processed/permian.parquet")
    pd.testing.assert_frame_equal(pq, pd.read_csv(env / "data/processed/permian.csv", parse_dates=["period"]),
                                  check_dtype=False)
    no_key_anywhere(env)


def test_transient_errors_are_retried(env, monkeypatch):
    calls = serve(monkeypatch, lambda sid, n: Resp(503, headers={"Retry-After": "1"}) if (sid == "RIGSPM" and n < 3)
                  else Resp(200, payload_for(sid)))
    assert run_main() == 0
    assert calls.count("RIGSPM") == 3
    assert last_run(env)["series"]["RIGSPM"]["attempts"] == 3


def test_auth_error_is_not_retried_and_keeps_data(env, monkeypatch):
    before = (env / "data/processed/permian.csv").read_text()
    calls = serve(monkeypatch, lambda sid, n: Resp(403) if sid == "COPRPM" else Resp(200, payload_for(sid)))
    assert run_main() == 1                       # configuration problem: alert at once
    assert calls.count("COPRPM") == 1
    assert (env / "data/processed/permian.csv").read_text() == before
    r = last_run(env)
    assert r["outcome"] == "failed" and "403" in r["reason"]
    lu = json.loads((env / "data/processed/last_update.json").read_text())
    assert lu["last_attempt_outcome"] == "failed" and lu["last_success"] is None
    no_key_anywhere(env)


def test_outage_with_fresh_data_keeps_previous_quietly(env, monkeypatch):
    def down(sid, n):
        raise requests.ConnectionError(f"boom https://api.eia.gov/v2/steo/data/?api_key={KEY}&x=1")
    calls = serve(monkeypatch, down)
    assert run_main() == 0
    assert len(calls) == etl.INTENTOS
    assert last_run(env)["outcome"] == "kept_previous"
    no_key_anywhere(env)


def test_outage_with_stale_data_fails(env, monkeypatch):
    md = json.loads((env / "data/processed/_metadata.json").read_text())
    md["generado_en"] = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    (env / "data/processed/_metadata.json").write_text(json.dumps(md))
    serve(monkeypatch, lambda sid, n: Resp(504))
    assert run_main() == 1
    assert last_run(env)["outcome"] == "failed"


def test_unit_change_blocks_publication(env, monkeypatch):
    serve(monkeypatch, lambda sid, n: Resp(200, payload_for(sid)))
    assert run_main() == 0
    before = (env / "data/processed/permian.csv").read_text()
    serve(monkeypatch, lambda sid, n: Resp(200, payload_for(sid, unit="thousand barrels per day" if sid == "COPRPM" else None)))
    assert run_main() == 1
    assert (env / "data/processed/permian.csv").read_text() == before
    assert "unidades" in last_run(env)["checks"]["fail"]


def test_large_revision_blocks_publication(env, monkeypatch):
    b = BOARD.copy()
    b.loc[b.index[:60], "crude_oil_prod"] *= 1000          # crude history suddenly in k bbl/d
    serve(monkeypatch, lambda sid, n: Resp(200, payload_for(sid, board=b)))
    assert run_main() == 1
    fails = last_run(env)["checks"]["fail"]
    assert "revisiones" in fails


def test_schema_validation():
    ok = payload_for("COPRPM")
    df, info = etl.validar_payload(ok, "COPRPM", "crude_oil_prod")
    assert info["rows"] == len(df) and info["unit"] == "unit-crude_oil_prod"

    dup = payload_for("COPRPM")
    dup["response"]["data"].append(dict(dup["response"]["data"][0]))
    df, info = etl.validar_payload(dup, "COPRPM", "crude_oil_prod")
    assert info["duplicates_dropped"] == 1 and df["period"].is_unique

    clash = payload_for("COPRPM")
    clash["response"]["data"].append(dict(clash["response"]["data"][0], value="999"))
    with pytest.raises(etl.EsquemaError, match="valores distintos"):
        etl.validar_payload(clash, "COPRPM", "crude_oil_prod")

    bad = payload_for("COPRPM")
    bad["response"]["data"][0]["period"] = "2014-Q1"
    with pytest.raises(etl.EsquemaError, match="no mensuales"):
        etl.validar_payload(bad, "COPRPM", "crude_oil_prod")

    other = payload_for("COPRPM")
    other["response"]["data"][0]["seriesId"] = "RIGSPM"
    with pytest.raises(etl.EsquemaError, match="otras series"):
        etl.validar_payload(other, "COPRPM", "crude_oil_prod")

    paged = payload_for("COPRPM")
    paged["response"]["total"] = 99999
    with pytest.raises(etl.EsquemaError, match="paginada"):
        etl.validar_payload(paged, "COPRPM", "crude_oil_prod")

    with pytest.raises(etl.EsquemaError):
        etl.validar_payload({"error": "x"}, "COPRPM", "crude_oil_prod")


def test_redaction(monkeypatch):
    monkeypatch.setenv("EIA_API_KEY", KEY)
    t = etl._redactar(f"503 for url: https://api.eia.gov/v2/steo/data/?api_key={KEY}&frequency=monthly; key {KEY}")
    assert KEY not in t and "api_key=REDACTED" in t
    assert etl._sin_secretos({"a": {"api_key": KEY, "b": [{"API_KEY": 1, "c": 2}]}}) == {"a": {"b": [{"c": 2}]}}
