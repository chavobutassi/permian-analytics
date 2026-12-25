"""Citation and archiving metadata: CITATION.cff, .zenodo.json, VERSION, CHANGELOG, release.py."""
import datetime as dt
import json
import re
import shutil
from pathlib import Path

import jsonschema
import pytest
import yaml

import release

ROOT = Path(__file__).resolve().parents[1]
ZENODO_DOI = re.compile(r"10\.5281/zenodo\.\d+")
ORCID = re.compile(r"^(https://orcid\.org/)?\d{4}-\d{4}-\d{4}-\d{3}[\dX]$")


def _cff():
    return yaml.safe_load((ROOT / "CITATION.cff").read_text(encoding="utf-8"))


def _stringify(o):
    if isinstance(o, dict):
        return {k: _stringify(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_stringify(v) for v in o]
    if isinstance(o, (dt.date, dt.datetime)):
        return o.isoformat()
    return o


def test_cff_matches_official_schema():
    schema = json.loads((ROOT / "tests" / "fixtures" / "cff-schema-1.2.0.json").read_text())
    jsonschema.validate(_stringify(_cff()), schema)


def test_metadata_consistent():
    assert release.check() == []


def test_zenodo_json():
    z = json.loads((ROOT / ".zenodo.json").read_text(encoding="utf-8"))
    c = _cff()
    assert z["upload_type"] == "software" and z["access_right"] == "open"
    assert " ".join(z["title"].split()) == " ".join(c["title"].split())
    assert [x["name"] for x in z["creators"]] == [f"{a['family-names']}, {a['given-names']}" for a in c["authors"]]
    assert z["keywords"] == c["keywords"]
    assert len(z["description"]) > 200
    for r in z["related_identifiers"]:
        assert r["relation"] in {"isDocumentedBy", "isSupplementedBy", "isDerivedFrom", "references", "isSupplementTo"}
        assert r["identifier"].startswith("http")
    for person in z["creators"]:
        if "orcid" in person:
            assert ORCID.match(person["orcid"])
    for a in c["authors"]:
        if "orcid" in a:
            assert ORCID.match(a["orcid"])


def test_license_declared_together():
    """A license, once chosen, must be in LICENSE, CITATION.cff and .zenodo.json at the same time."""
    z = json.loads((ROOT / ".zenodo.json").read_text(encoding="utf-8"))
    states = {bool(release.license_file()), "license" in _cff(), "license" in z}
    assert len(states) == 1


def test_no_invented_doi():
    """Every Zenodo DOI written anywhere must be the one recorded in CITATION.cff (minted by Zenodo)."""
    c = _cff()
    known = set()
    if c.get("doi"):
        known.add(c["doi"])
    for i in c.get("identifiers", []):
        known.add(i["value"])
    for f in ["README.md", "CITING.md", "CHANGELOG.md", "METHODOLOGY.md", ".zenodo.json", "docs/open-data.html",
              "docs/data/catalog.json"]:
        p = ROOT / f
        if p.exists():
            for doi in ZENODO_DOI.findall(p.read_text(encoding="utf-8")):
                assert doi in known, f"{f} cites {doi}, which is not recorded in CITATION.cff"


def test_docs_present_and_linked():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for f in ["CITATION.cff", "CITING.md", "METHODOLOGY.md", "VERSIONING.md", "CHANGELOG.md", "PUBLISHING.md"]:
        assert (ROOT / f).exists(), f
        assert f in readme, f"README does not link {f}"
    # the markers export_web.py rewrites every week must survive
    assert "<!--SHARE_PCT-->" in readme and "<!--CRUDE-->" in readme


def test_open_data_shows_current_version():
    """catalog.json and the Open data page carry the version and DOI of VERSION / CITATION.cff."""
    cat = json.loads((ROOT / "docs" / "data" / "catalog.json").read_text(encoding="utf-8"))
    assert cat["software_version"] == release.read_version(), "run python open_data.py"
    assert cat["doi"] == _cff().get("doi")


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    for f in ["VERSION", "CITATION.cff", ".zenodo.json", "CHANGELOG.md"]:
        shutil.copy(ROOT / f, tmp_path / f)
    # start every run from the state before a first release, whatever the repository holds today
    (tmp_path / "VERSION").write_text("1.0.0-dev\n", encoding="utf-8")
    cff = (tmp_path / "CITATION.cff").read_text(encoding="utf-8")
    cff = re.sub(r"^license:.*\n(?:[ \t]+- .*\n)*", "", cff, flags=re.M)
    cff = re.sub(r"^date-released:.*\n", "", cff, flags=re.M)
    cff = re.sub(r"^version:.*$", "version: 1.0.0-dev", cff, count=1, flags=re.M)
    (tmp_path / "CITATION.cff").write_text(cff, encoding="utf-8")
    z = json.loads((tmp_path / ".zenodo.json").read_text(encoding="utf-8"))
    z.pop("license", None)
    (tmp_path / ".zenodo.json").write_text(json.dumps(z), encoding="utf-8")
    log = (tmp_path / "CHANGELOG.md").read_text(encoding="utf-8")
    log = re.sub(r"^## \[\d+\.\d+\.\d+\] - .*\n", "", log, flags=re.M)
    (tmp_path / "CHANGELOG.md").write_text(log, encoding="utf-8")
    for name, f in [("VERSION_F", "VERSION"), ("CFF", "CITATION.cff"), ("ZENODO", ".zenodo.json"),
                    ("CHANGELOG", "CHANGELOG.md")]:
        monkeypatch.setattr(release, name, tmp_path / f)
    monkeypatch.setattr(release, "ROOT", tmp_path)
    return tmp_path


def test_release_flow(sandbox):
    errs = release.check(release=True, tag="v1.0.0")
    assert any("pre-release" in e for e in errs) and any("LICENSE" in e for e in errs)

    release.prepare("1.0.0", "2027-01-15")
    assert (sandbox / "VERSION").read_text().strip() == "1.0.0"
    cff = yaml.safe_load((sandbox / "CITATION.cff").read_text())
    assert cff["version"] == "1.0.0" and str(cff["date-released"]) == "2027-01-15"
    secs = release.changelog_sections()
    assert secs[0]["version"] == "Unreleased" and secs[1]["version"] == "1.0.0" and secs[1]["date"] == "2027-01-15"
    assert "Open data" in secs[1]["body"]

    # still blocked by the missing license, and only by that
    errs = release.check(release=True, tag="v1.0.0")
    assert errs and all("license" in e.lower() for e in errs)
    (sandbox / "LICENSE").write_text("test")
    txt = (sandbox / "CITATION.cff").read_text().replace('url: "https', 'license: MIT\nurl: "https', 1)
    (sandbox / "CITATION.cff").write_text(txt)
    z = json.loads((sandbox / ".zenodo.json").read_text()); z["license"] = "mit"
    (sandbox / ".zenodo.json").write_text(json.dumps(z))
    assert release.check(release=True, tag="v1.0.0") == []
    assert release.check(release=True, tag="v1.0.1")  # wrong tag

    with pytest.raises(SystemExit):
        release.prepare("1.0.0", "2027-02-01")  # not above the last release
    with pytest.raises(SystemExit):
        release.set_doi("10.1234/not-zenodo", None, None)

    release.set_doi("10.5281/zenodo.111", None, None)
    release.set_doi(None, "1.0.0", "10.5281/zenodo.112")
    cff = yaml.safe_load((sandbox / "CITATION.cff").read_text())
    assert cff["doi"] == "10.5281/zenodo.111"
    assert cff["identifiers"][0]["value"] == "10.5281/zenodo.112"
    schema = json.loads((ROOT / "tests" / "fixtures" / "cff-schema-1.2.0.json").read_text())
    jsonschema.validate(_stringify(cff), schema)
    assert "https://doi.org/10.5281/zenodo.112" in (sandbox / "CHANGELOG.md").read_text()
    assert release.check(release=True, tag="v1.0.0") == []
