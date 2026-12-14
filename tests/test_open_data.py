"""Open data: files, dictionary, checksums, JSON-LD, sitemap and determinism."""
import hashlib
import json
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd
import pytest

import open_data

ROOT = Path(__file__).resolve().parents[1]
DATASETS = ["permian-monthly", "permian-alerts", "permian-vs-vaca-muerta-monthly", "us-shale-basins-monthly",
            "permian-seismicity-monthly", "permian-gas-flaring-annual", "ghgrp-methane-basins-annual", "permian-methane-sources-annual",
            "permian-well-production-monthly", "permian-well-performance", "permian-well-decline-curves"]


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    """Run open_data.build() on a copy of the real pipeline outputs, in a temp dir."""
    tmp = tmp_path_factory.mktemp("od")
    shutil.copytree(ROOT / "data" / "processed", tmp / "data" / "processed",
                    ignore=shutil.ignore_patterns("*.jsonl", "*.csv.gz"))
    shutil.copytree(ROOT / "docs", tmp / "docs", ignore=shutil.ignore_patterns("data"))
    old = {k: getattr(open_data, k) for k in ("PROC", "DOCS", "DATA_DIR", "PAGE")}
    open_data.PROC, open_data.DOCS = tmp / "data" / "processed", tmp / "docs"
    open_data.DATA_DIR, open_data.PAGE = tmp / "docs" / "data", tmp / "docs" / "open-data.html"
    try:
        catalog = open_data.build()
        first = {p.name: p.read_bytes() for p in (tmp / "docs" / "data").iterdir()}
        first["open-data.html"] = (tmp / "docs" / "open-data.html").read_bytes()
        first["index.html"] = (tmp / "docs" / "index.html").read_bytes()
        open_data.build()
        second = {p.name: p.read_bytes() for p in (tmp / "docs" / "data").iterdir()}
        second["open-data.html"] = (tmp / "docs" / "open-data.html").read_bytes()
        second["index.html"] = (tmp / "docs" / "index.html").read_bytes()
    finally:
        for k, v in old.items():
            setattr(open_data, k, v)
    return {"dir": tmp / "docs", "catalog": catalog, "first": first, "second": second}


def test_files_generated(site):
    d = site["dir"] / "data"
    for ds in DATASETS:
        assert (d / f"{ds}.csv").stat().st_size > 0
        assert (d / f"{ds}.json").stat().st_size > 0
    for f in ("catalog.json", "data-dictionary.csv", "data-dictionary.json"):
        assert (d / f).exists()
    for f in ("open-data.html", "sitemap.xml", "robots.txt"):
        assert (site["dir"] / f).exists()


def test_deterministic(site):
    """A second run with the same inputs writes identical bytes (no diff without new data)."""
    assert site["first"] == site["second"]


def test_every_column_documented(site):
    d = site["dir"] / "data"
    dic = json.loads((d / "data-dictionary.json").read_text())["variables"]
    for ds in DATASETS:
        cols = list(pd.read_csv(d / f"{ds}.csv", nrows=0).columns)
        documented = [v["variable"] for v in dic if v["dataset"] == ds]
        assert cols == documented, ds
    for v in dic:
        for k in ("description", "unit", "source", "frequency", "last_update"):
            assert v[k], (v["dataset"], v["variable"], k)
        assert "limitations" in v


def test_catalog_checksums_and_metadata(site):
    cat = site["catalog"]
    assert [x["id"] for x in cat["datasets"]] == DATASETS
    assert cat["license"] is None  # no license declared yet: never invent one
    for ds in cat["datasets"]:
        for k in ("version", "updated", "temporal", "methodology", "limitations", "sources", "frequency"):
            assert ds[k], (ds["id"], k)
        assert all(s["url"].startswith("http") for s in ds["sources"])
        for fmt in ("csv", "json"):
            f = ds["files"][fmt]
            data = (site["dir"] / f["path"]).read_bytes()
            assert hashlib.sha256(data).hexdigest() == f["sha256"]
            assert len(data) == f["bytes"]
            assert f["url"] == open_data.BASE_URL + f["path"]
        rows = len(pd.read_csv(site["dir"] / ds["files"]["csv"]["path"]))
        assert rows == ds["rows"]


def test_values_match_pipeline(site):
    """The published monthly file carries the pipeline values unchanged (only rounded)."""
    src = pd.read_csv(ROOT / "data" / "processed" / "permian.csv")
    out = pd.read_csv(site["dir"] / "data" / "permian-monthly.csv")
    assert len(src) == len(out)
    assert list(out["period"]) == [p[:7] for p in src["period"]]
    assert list(out["data_status"]) == list(src["data_status"])
    for c in ("crude_oil_prod", "active_rigs", "ducs", "wti"):
        pd.testing.assert_series_equal(out[c], src[c], check_exact=False, atol=1e-6, check_names=False)
    j = json.loads((site["dir"] / "data" / "permian-monthly.json").read_text())
    assert len(j["data"]) == len(out) and j["metadata"]["version"]


def test_alerts_match_intelligence(site):
    intel = json.loads((ROOT / "data" / "processed" / "intelligence.json").read_text())
    out = pd.read_csv(site["dir"] / "data" / "permian-alerts.csv")
    assert list(out["rule_id"]) == [a["id"] for a in intel["alerts"]]
    assert list(out["status"]) == [a["status"] for a in intel["alerts"]]


def test_jsonld(site):
    html = (site["dir"] / "open-data.html").read_text()
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    ld = json.loads(m.group(1))
    assert ld["@type"] == "DataCatalog" and len(ld["dataset"]) == len(DATASETS)
    for ds in ld["dataset"]:
        assert ds["@type"] == "Dataset"
        for k in ("name", "description", "url", "creator", "dateModified", "temporalCoverage",
                  "spatialCoverage", "variableMeasured", "distribution", "isBasedOn"):
            assert ds[k], k
        assert 50 <= len(ds["description"]) <= 5000  # Google Dataset Search bounds
        assert "license" not in ds
        assert {x["encodingFormat"] for x in ds["distribution"]} == {"text/csv", "application/json"}
        for x in ds["distribution"]:
            assert x["contentUrl"].startswith(open_data.BASE_URL + "data/")


def test_page_works_without_js(site):
    """Downloads, dictionary and sources are plain HTML: no script needed to read them."""
    html = (site["dir"] / "open-data.html").read_text()
    body = re.sub(r"<script.*?</script>", "", html, flags=re.S)
    for ds in DATASETS:
        assert f'href="data/{ds}.csv"' in body and f'href="data/{ds}.json"' in body
        assert f'id="dict-{ds}"' in body
    assert "eia.gov" in body and "Last update" in body and "Methodology" in body
    assert "<h1>Open Data</h1>" in body


def test_sitemap_and_robots(site):
    root = ET.fromstring((site["dir"] / "sitemap.xml").read_bytes())
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = [u.find("s:loc", ns).text for u in root.findall("s:url", ns)]
    assert open_data.BASE_URL + "open-data.html" in locs
    for u in root.findall("s:url", ns):
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", u.find("s:lastmod", ns).text)
    for loc in locs:
        page = loc.removeprefix(open_data.BASE_URL) or "index.html"
        assert (ROOT / "docs" / page).exists(), page
    assert f"Sitemap: {open_data.BASE_URL}sitemap.xml" in (site["dir"] / "robots.txt").read_text()


def test_noscript_summary(site):
    for p in open_data.SUMMARY_PAGES:
        html = (site["dir"] / p).read_text()
        m = re.search(r"<!--OPEN_DATA_SUMMARY-->(.*?)<!--/OPEN_DATA_SUMMARY-->", html, re.S)
        assert m and "<noscript>" in m.group(1) and 'href="open-data.html"' in m.group(1), p


def test_committed_outputs_current():
    """docs/data in the repo matches its catalog (files were not edited by hand)."""
    cat = json.loads((ROOT / "docs" / "data" / "catalog.json").read_text())
    for ds in cat["datasets"]:
        for f in ds["files"].values():
            data = (ROOT / "docs" / f["path"]).read_bytes()
            assert hashlib.sha256(data).hexdigest() == f["sha256"], f["path"]
