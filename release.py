"""
Release and citation metadata tool (see VERSIONING.md and PUBLISHING.md).

    python release.py check                      consistency of VERSION, CITATION.cff, .zenodo.json, CHANGELOG.md
    python release.py check --release --tag vX.Y.Z
                                                 what a tag needs before it is published (run by release.yml)
    python release.py prepare X.Y.Z [--date YYYY-MM-DD]
                                                 sets the version and release date everywhere, closes the
                                                 CHANGELOG "Unreleased" section
    python release.py notes X.Y.Z                prints the CHANGELOG section of a version (release notes)
    python release.py set-doi --concept 10.5281/zenodo.N
                                                 records the concept DOI (all versions) once Zenodo has minted it
    python release.py set-doi --version X.Y.Z 10.5281/zenodo.M
                                                 records the DOI of one archived version

Text-based edits on purpose: the files keep their comments and layout. The tool never makes up a DOI;
it only writes one that is passed to it, and only in the Zenodo format.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION_F = ROOT / "VERSION"
CFF = ROOT / "CITATION.cff"
ZENODO = ROOT / ".zenodo.json"
CHANGELOG = ROOT / "CHANGELOG.md"
LICENSE_FILES = ("LICENSE", "LICENSE.md", "LICENSE.txt")

SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z.-]+))?$")
DOI = re.compile(r"^10\.5281/zenodo\.\d+$")
SECTION = re.compile(r"^## \[(?P<v>[^\]]+)\](?: - (?P<d>\d{4}-\d{2}-\d{2}))?", re.M)


def read_version() -> str:
    return VERSION_F.read_text(encoding="utf-8").strip()


def cff_field(name: str, text: str | None = None) -> str | None:
    text = CFF.read_text(encoding="utf-8") if text is None else text
    m = re.search(rf"^{re.escape(name)}:[ \t]*(.+?)[ \t]*$", text, re.M)
    return m.group(1).strip().strip('"').strip("'") if m else None


def _set_cff_field(text: str, name: str, value: str, after: str) -> str:
    line = f"{name}: {value}"
    if re.search(rf"^{re.escape(name)}:", text, re.M):
        return re.sub(rf"^{re.escape(name)}:.*$", line, text, count=1, flags=re.M)
    return re.sub(rf"^({re.escape(after)}:.*)$", rf"\1\n{line}", text, count=1, flags=re.M)


def changelog_sections() -> list[dict]:
    text = CHANGELOG.read_text(encoding="utf-8")
    out = []
    ms = list(SECTION.finditer(text))
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else len(text)
        body = text[m.end():end]
        body = re.split(r"^\[[^\]]+\]: ", body, maxsplit=1, flags=re.M)[0]  # drop link references
        out.append({"version": m.group("v"), "date": m.group("d"), "body": body.strip()})
    return out


def license_file() -> Path | None:
    return next((ROOT / f for f in LICENSE_FILES if (ROOT / f).exists()), None)


def check(release: bool = False, tag: str | None = None) -> list[str]:
    errors = []
    version = read_version()
    if not SEMVER.match(version):
        errors.append(f"VERSION '{version}' is not semantic (MAJOR.MINOR.PATCH)")
    cff_text = CFF.read_text(encoding="utf-8")
    if cff_field("version", cff_text) != version:
        errors.append(f"CITATION.cff version '{cff_field('version', cff_text)}' != VERSION '{version}'")
    doi = cff_field("doi", cff_text)
    if doi and not DOI.match(doi):
        errors.append(f"CITATION.cff doi '{doi}' is not a Zenodo DOI (10.5281/zenodo.N)")
    for m in re.finditer(r"^\s+value:\s*\"?([^\s\"]+)", cff_text, re.M):
        if not DOI.match(m.group(1)):
            errors.append(f"CITATION.cff identifier '{m.group(1)}' is not a Zenodo DOI")
    try:
        zen = json.loads(ZENODO.read_text(encoding="utf-8"))
    except ValueError as e:
        errors.append(f".zenodo.json is not valid JSON: {e}")
        zen = {}
    if "version" in zen:
        errors.append(".zenodo.json must not set version: Zenodo takes it from the release tag")
    title = re.sub(r"\s+", " ", re.search(r"^title: >-\n((?:  .+\n)+)", cff_text, re.M).group(1)).strip() \
        if re.search(r"^title: >-", cff_text, re.M) else cff_field("title", cff_text)
    if zen.get("title") != title:
        errors.append("title differs between CITATION.cff and .zenodo.json")
    sections = changelog_sections()
    if not sections:
        errors.append("CHANGELOG.md has no version sections")
    if release:
        if version.count("-"):
            errors.append(f"VERSION '{version}' is a pre-release: run `python release.py prepare X.Y.Z` first")
        if tag and tag != f"v{version}":
            errors.append(f"tag '{tag}' does not match VERSION (expected v{version})")
        sec = next((s for s in sections if s["version"] == version), None)
        if not sec or not sec["date"]:
            errors.append(f"CHANGELOG.md has no dated section for {version}")
        elif cff_field("date-released", cff_text) != sec["date"]:
            errors.append("CITATION.cff date-released differs from the CHANGELOG date")
        if not license_file():
            errors.append("no LICENSE file: choose a license before the first archived release (PUBLISHING.md, step 1)")
        if not re.search(r"^license:(?:[ \t]+\S|[ \t]*\n[ \t]+- )", cff_text, re.M):
            errors.append("CITATION.cff has no license")
        if not zen.get("license"):
            errors.append(".zenodo.json has no license")
    return errors


def prepare(new: str, date: str) -> None:
    if not SEMVER.match(new) or "-" in new:
        raise SystemExit(f"'{new}' is not a release version (MAJOR.MINOR.PATCH)")
    dt.date.fromisoformat(date)
    released = [s["version"] for s in changelog_sections() if s["date"]]
    key = lambda v: tuple(int(x) for x in v.split("-")[0].split("."))
    if released and key(new) <= max(key(v) for v in released):
        raise SystemExit(f"{new} is not above the last released version {max(released, key=key)}")
    text = CHANGELOG.read_text(encoding="utf-8")
    if "## [Unreleased]" not in text:
        raise SystemExit("CHANGELOG.md has no '## [Unreleased]' section to release")
    text = text.replace("## [Unreleased]", f"## [Unreleased]\n\n## [{new}] - {date}", 1)
    CHANGELOG.write_text(text, encoding="utf-8")
    VERSION_F.write_text(new + "\n", encoding="utf-8")
    cff = CFF.read_text(encoding="utf-8")
    cff = _set_cff_field(cff, "version", new, "keywords")
    cff = _set_cff_field(cff, "date-released", f"'{date}'", "version")
    CFF.write_text(cff, encoding="utf-8")


def set_doi(concept: str | None, version: str | None, doi: str | None) -> None:
    value = concept or doi
    if not value or not DOI.match(value):
        raise SystemExit("give a Zenodo DOI as minted by Zenodo, e.g. 10.5281/zenodo.1234567")
    cff = CFF.read_text(encoding="utf-8")
    if concept:
        cff = _set_cff_field(cff, "doi", concept, "url")
        CFF.write_text(cff, encoding="utf-8")
        return
    if not any(s["version"] == version and s["date"] for s in changelog_sections()):
        raise SystemExit(f"{version} is not a released version in CHANGELOG.md")
    entry = (f"  - type: doi\n    value: {doi}\n    description: Version {version} (archived release on Zenodo)\n")
    if f"value: {doi}" not in cff:
        if re.search(r"^identifiers:", cff, re.M):
            cff = re.sub(r"^identifiers:\n", "identifiers:\n" + entry, cff, count=1, flags=re.M)
        else:
            cff = cff.rstrip("\n") + "\nidentifiers:\n" + entry
        CFF.write_text(cff, encoding="utf-8")
    text = CHANGELOG.read_text(encoding="utf-8")
    line = f"Zenodo DOI of this version: https://doi.org/{doi}"
    if line not in text:
        text = re.sub(rf"^(## \[{re.escape(version)}\] - \d{{4}}-\d{{2}}-\d{{2}})$", rf"\1\n\n{line}", text,
                      count=1, flags=re.M)
        CHANGELOG.write_text(text, encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--release", action="store_true")
    c.add_argument("--tag")
    p = sub.add_parser("prepare")
    p.add_argument("version")
    p.add_argument("--date", default=dt.date.today().isoformat())
    n = sub.add_parser("notes")
    n.add_argument("version")
    d = sub.add_parser("set-doi")
    d.add_argument("--concept")
    d.add_argument("--version")
    d.add_argument("doi", nargs="?")
    a = ap.parse_args(argv)
    if a.cmd == "check":
        errs = check(a.release, a.tag)
        for e in errs:
            print(f"✗ {e}")
        if not errs:
            print(f"✓ metadata consistent (version {read_version()})")
        return 1 if errs else 0
    if a.cmd == "prepare":
        prepare(a.version, a.date)
        print(f"Prepared {a.version} ({a.date}). Run `python open_data.py` (the Open data page and catalog.json "
              f"show the version), review, commit, then tag v{a.version}.")
        return 0
    if a.cmd == "notes":
        sec = next((s for s in changelog_sections() if s["version"] == a.version), None)
        if not sec:
            print(f"no CHANGELOG section for {a.version}", file=sys.stderr)
            return 1
        print(sec["body"])
        return 0
    if a.cmd == "set-doi":
        if bool(a.concept) == bool(a.version):
            ap.error("use either --concept DOI or --version X.Y.Z DOI")
        set_doi(a.concept, a.version, a.doi)
        print("DOI recorded. Commit the change.")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
