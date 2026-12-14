"""Tests for the data health report (python -m pytest tests/)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import health as H  # noqa: E402


def run(at, **components):
    return {"finished_at": at, "outcome": "published",
            "components": {k: {"outcome": v, "reason": None if v == "published" else "SSLError"}
                           for k, v in components.items()}}


def test_published_run_can_hide_a_stale_source():
    log = [run("d1", texas="published"), run("d2", texas="kept_previous"), run("d3", texas="kept_previous")]
    s = H.source_status(log, "texas")
    assert (s["state"], s["failed_runs"], s["last_ok"], s["reason"]) == ("stale", 2, "d1", "SSLError")


def test_recovery_resets_the_count():
    s = H.source_status([run("d1", texas="kept_previous"), run("d2", texas="unchanged")], "texas")
    assert (s["state"], s["failed_runs"], s["last_ok"], s["reason"]) == ("ok", 0, "d2", None)


def test_run_that_failed_before_its_components_counts():
    log = [run("d1", texas="published"), {"finished_at": "d2", "outcome": "failed", "reason": "boom"}]
    s = H.source_status(log, "texas")
    assert (s["state"], s["failed_runs"], s["reason"]) == ("failed", 1, "boom")


def test_build_warns_and_never_fails(tmp_path, monkeypatch, capsys):
    (tmp_path / "well_analytics_log.jsonl").write_text(
        json.dumps(run("d1", texas="kept_previous", new_mexico="unchanged")) + "\nnot json\n", encoding="utf-8")
    monkeypatch.setattr(H, "LOG_DIR", tmp_path)
    monkeypatch.setattr(H, "OUT_JSON", tmp_path / "health.json")
    monkeypatch.setattr(H.build, "__defaults__", (tmp_path,))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert H.main() == 0
    out = capsys.readouterr().out
    assert "::warning::Well production / texas: stale" in out and "new_mexico: " not in out
    states = {r["source"]: r["state"] for r in json.loads((tmp_path / "health.json").read_text())["sources"]}
    assert states["texas"] == "stale" and states["new_mexico"] == "ok" and states["EIA ETL"] == "unknown"


def test_download_errors_log_the_cause_and_keep_a_short_reason(monkeypatch, caplog):
    import pytest
    import requests

    import environment as E
    import well_analytics as W

    def boom(*a, **k):
        raise requests.exceptions.SSLError("certificate detail")

    for module, error in ((E, E.SourceError), (W, W.SourceError)):
        monkeypatch.setattr(module.requests, "get", boom)
        monkeypatch.setattr(module.time, "sleep", lambda s: None)
        caplog.clear()
        with pytest.raises(error) as info:
            module._get("https://example.test/data?x=1")
        assert str(info.value) == "https://example.test/data: SSLError"
        assert "certificate detail" in caplog.text


def test_unchanged_run_without_components_confirms_every_source():
    log = [run("d1", texas="kept_previous"), {"finished_at": "d2", "outcome": "unchanged", "components": {}}]
    s = H.source_status(log, "texas")
    assert (s["state"], s["failed_runs"], s["last_ok"], s["reason"]) == ("ok", 0, "d2", None)
