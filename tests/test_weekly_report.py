"""Weekly Energy Report: publishing rules, evidence, gaps, feed, images, logging."""
import datetime as dt
import email.utils
import hashlib
import io
import json
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd
import pytest
from PIL import Image

import weekly_report as wr

ROOT = Path(__file__).resolve().parents[1]
MON = dt.date(2026, 12, 14)  # a Monday: ISO week 2026-W51
NOW = dt.datetime(2026, 12, 14, 21, 0, tzinfo=dt.timezone.utc)


@pytest.fixture
def site(tmp_path, monkeypatch):
    proc = tmp_path / "data" / "processed"
    proc.mkdir(parents=True)
    for f in ["permian.csv", "_metadata.json", "intelligence.json", "international.json", "last_update.json"]:
        shutil.copy(ROOT / "data" / "processed" / f, proc / f)
    shutil.copytree(ROOT / "docs", tmp_path / "docs", ignore=shutil.ignore_patterns("reports", "data", "report.html"))
    monkeypatch.setattr(wr, "PROC", proc)
    monkeypatch.setattr(wr, "DOCS", tmp_path / "docs")
    monkeypatch.setattr(wr, "REPORTS", tmp_path / "docs" / "reports")
    monkeypatch.setattr(wr, "DRAFTS", tmp_path / "reports")
    monkeypatch.setattr(wr, "LOG", proc / "report_log.jsonl")
    return tmp_path


def _hashes(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file() and "report_log" not in p.name}


def _log(site):
    return [json.loads(l) for l in (site / "data" / "processed" / "report_log.jsonl").read_text().splitlines()]


def test_first_run_publishes_everything(site):
    e = wr.run(MON, now=NOW)
    assert e["outcome"] == "published" and e["report"] == "2026-W51"
    d = site / "docs"
    for f in ["reports/2026-W51.html", "reports/2026-W51.json", "reports/2026-W51.png", "reports/index.html",
              "reports/feed.xml", "report.html", "og.png"]:
        assert (d / f).exists(), f
    for f in ["report.md", "linkedin_es.txt", "linkedin_en.txt", "REVIEW.md"]:
        assert (site / "reports" / "2026-W51" / f).stat().st_size > 0
    assert Image.open(d / "reports" / "2026-W51.png").size == (1200, 1200)
    assert Image.open(d / "og.png").size == (1200, 630)
    r = json.loads((d / "reports" / "2026-W51.json").read_text())
    assert r["published_at"] == NOW.isoformat() and r["changes"] == ["First report: there is no earlier report to compare with."]


def test_figures_match_pipeline_data(site):
    wr.run(MON, now=NOW)
    r = json.loads((site / "docs" / "reports" / "2026-W51.json").read_text())
    df = pd.read_csv(ROOT / "data" / "processed" / "permian.csv", dtype={"period": str}).set_index("period")
    intel = json.loads((ROOT / "data" / "processed" / "intelligence.json").read_text())
    p = intel["last_actual"]
    rows = {x["key"]: x for k in ("production", "activity") for x in r[k]}
    for col in ("crude_oil_prod", "active_rigs", "ducs", "new_wells_drilled"):
        assert rows[col]["period"] == p
        assert rows[col]["value"] == pytest.approx(df.at[f"{p}-01", col], abs=1e-6)
        prev = df.at[f"{wr.ym_shift(p, -1)}-01", col]
        assert rows[col]["mom_abs"] == pytest.approx(df.at[f"{p}-01", col] - prev, abs=1e-6)
    assert [a["id"] for a in r["alerts"] if a["status"] == "triggered"] == \
        [a["id"] for a in sorted(intel["alerts"], key=lambda a: wr.SEVERITY_ORDER[a["severity"]]) if a["status"] == "triggered"]
    en = (site / "reports" / "2026-W51" / "linkedin_en.txt").read_text()
    es = (site / "reports" / "2026-W51" / "linkedin_es.txt").read_text()
    crude = rows["crude_oil_prod"]["value"]
    assert f"{crude:.2f}" in en and f"{crude:.2f}".replace(".", ",") in es
    assert wr.month_en(p) in en and wr.month_es(p) in es


def test_no_causal_or_forecast_language(site):
    wr.run(MON, now=NOW)
    d = site / "reports" / "2026-W51"
    banned = re.compile(r"\b(because|due to|driven by|caused by|will (rise|fall|increase|decrease)|debido a|"
                        r"causad[oa]|impulsad[oa] por|aumentará|caerá)\b", re.I)
    for f in ["linkedin_es.txt", "linkedin_en.txt"]:
        assert not banned.search((d / f).read_text()), f
    for txt in [(d / "linkedin_en.txt").read_text(), (d / "linkedin_es.txt").read_text()]:
        assert "estima" in txt  # the estimate notice is always there (estimates / estimaciones)


def test_no_new_data_no_new_report(site):
    wr.run(MON, now=NOW)
    before = _hashes(site / "docs")
    e = wr.run(MON + dt.timedelta(days=7), now=NOW + dt.timedelta(days=7))
    assert e["outcome"] == "no_new_data"
    assert _hashes(site / "docs") == before
    assert not (site / "docs" / "reports" / "2026-W52.html").exists()
    assert [x["outcome"] for x in _log(site)] == ["published", "no_new_data"]


def test_force_rebuilds_same_week_keeping_publication_date(site):
    wr.run(MON, now=NOW)
    e = wr.run(MON + dt.timedelta(days=2), force=True, now=NOW + dt.timedelta(days=2))
    assert e["outcome"] == "updated"
    r = json.loads((site / "docs" / "reports" / "2026-W51.json").read_text())
    assert r["published_at"] == NOW.isoformat() and r["updated_at"]


def test_new_data_new_report_and_feed(site):
    wr.run(MON, now=NOW)
    p = site / "data" / "processed" / "intelligence.json"
    intel = json.loads(p.read_text())
    intel["data_fingerprint"] = "feedfacefeedface"
    a = next(a for a in intel["alerts"] if a["status"] == "triggered")
    a["status"] = "clear"
    p.write_text(json.dumps(intel))
    e = wr.run(MON + dt.timedelta(days=7), now=NOW + dt.timedelta(days=7))
    assert e["outcome"] == "published" and e["report"] == "2026-W52"
    r = json.loads((site / "docs" / "reports" / "2026-W52.json").read_text())
    assert any("data version changed" in c for c in r["changes"])
    assert any(a["name"] in c and "triggered → clear" in c for c in r["changes"])
    feed = ET.fromstring((site / "docs" / "reports" / "feed.xml").read_bytes())
    items = feed.findall("./channel/item")
    assert [i.find("guid").text.rsplit("/", 1)[1] for i in items] == ["2026-W52.html", "2026-W51.html"]
    for i in items:
        email.utils.parsedate_to_datetime(i.find("pubDate").text)
        assert i.find("enclosure").get("type") == "image/png"
    assert 'href="../reports/2026-W51.html"' in (site / "docs" / "reports" / "2026-W52.html").read_text()
    assert "2026-W52" in (site / "docs" / "report.html").read_text()
    for page in ["index.html", "compare.html"]:
        assert "og.png?v=feedfacefeedface" in (site / "docs" / page).read_text()


def test_gap_changes_listed(site):
    wr.run(MON, now=NOW)
    p = site / "data" / "processed" / "_metadata.json"
    meta = json.loads(p.read_text())
    meta["data_fingerprint"] = json.loads((site / "data" / "processed" / "intelligence.json").read_text())["data_fingerprint"]
    meta["controles"] = [c for c in meta.get("controles", []) if c.get("estado") == "pass"]
    p.write_text(json.dumps(meta))
    before = {g["id"] for g in json.loads((site / "docs" / "reports" / "2026-W51.json").read_text())["gaps"]}
    e = wr.run(MON + dt.timedelta(days=7), now=NOW + dt.timedelta(days=7))
    if "version:mismatch" not in before:
        pytest.skip("committed data have no version mismatch to resolve")
    assert e["outcome"] == "published"
    r = json.loads((site / "docs" / "reports" / "2026-W52.json").read_text())
    assert any(c.startswith("Resolved since the previous report: Data version differs") for c in r["changes"])


def test_missing_data_reported_not_filled(site):
    p = site / "data" / "processed" / "permian.csv"
    df = pd.read_csv(p, dtype={"period": str})
    last = json.loads((site / "data" / "processed" / "intelligence.json").read_text())["last_actual"]
    df.loc[df["period"] == f"{last}-01", "ducs"] = None
    df.to_csv(p, index=False)
    wr.run(MON, now=NOW)
    r = json.loads((site / "docs" / "reports" / "2026-W51.json").read_text())
    ducs = next(x for x in r["activity"] if x["key"] == "ducs")
    assert ducs["value"] is None and ducs["mom_pct"] is None
    ids = {g["id"] for g in r["gaps"]}
    assert "series:ducs" in ids and "value:ducs" in ids
    assert "n/a" in (site / "docs" / "reports" / "2026-W51.html").read_text()
    assert "DUC" in (site / "reports" / "2026-W51" / "REVIEW.md").read_text()


def test_failure_is_logged_and_publishes_nothing(site):
    (site / "data" / "processed" / "intelligence.json").unlink()
    before = _hashes(site / "docs")
    with pytest.raises(FileNotFoundError):
        wr.run(MON, now=NOW)
    assert _hashes(site / "docs") == before
    last = _log(site)[-1]
    assert last["outcome"] == "failed" and "intelligence.json" in last["reason"]
    assert wr.main(["--date", "2026-12-14"]) == 1


def test_images_deterministic(site):
    wr.run(MON, now=NOW)
    rep = wr.build(MON, wr.load_inputs(), None)
    import report_images
    assert report_images.weekly_card(rep) == report_images.weekly_card(rep)
    assert report_images.og_image(rep) == report_images.og_image(rep)


def test_never_posts_anywhere():
    """The pipeline prepares drafts only: no HTTP client, no social network API."""
    for f in ["weekly_report.py", "report_images.py"]:
        src = (ROOT / f).read_text()
        assert not re.search(r"^\s*(import|from)\s+(requests|urllib|http|httpx|aiohttp|socket)\b", src, re.M), f
        assert "api.linkedin.com" not in src


def test_committed_report_is_consistent():
    """The report in the repo was produced by the pipeline (not edited by hand)."""
    reps = sorted((ROOT / "docs" / "reports").glob("*-W*.json"))
    assert reps, "no report committed"
    r = json.loads(reps[-1].read_text())
    png = (ROOT / "docs" / "reports" / f"{r['id']}.png").read_bytes()
    assert Image.open(io.BytesIO(png)).size == (1200, 1200) and len(png) == r["png_bytes"]
    assert (ROOT / "reports" / r["id"] / "REVIEW.md").exists()
    assert r["id"] in (ROOT / "docs" / "report.html").read_text()
