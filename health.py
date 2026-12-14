"""Data health (proposed ETAPA 7): did each source really refresh?

The modules keep their last good output when a source fails and exit 0, so a green
workflow run can hide stale data. This reads the run logs the pipeline already
writes (no downloads) and reports, per source: the latest outcome, the last time it
was confirmed up to date and how many runs in a row it has failed.

Writes data/processed/health.json, prints one GitHub warning per source that did not
refresh and appends a table to the job summary. It never fails the run.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

LOG_DIR = Path("data/processed")
OUT_JSON = LOG_DIR / "health.json"

# (log file, module name, component keys or None when the log has one outcome per run)
SOURCES = [
    ("run_log.jsonl", "EIA ETL", None),
    ("international_log.jsonl", "Permian vs Vaca Muerta", None),
    ("basins_log.jsonl", "Multi-basin", None),
    ("environment_log.jsonl", "Environment", ("seismicity", "flaring", "methane", "injection")),
    ("well_analytics_log.jsonl", "Well production", ("new_mexico", "texas")),
]
# Outcomes that mean "the source was checked and the output is up to date".
OK = {"published", "unchanged"}


def read_log(path: Path) -> list[dict]:
    if not path.exists():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


def _when(e: dict):
    return e.get("finished_at") or e.get("started_at") or e.get("at")


def source_status(entries: list[dict], component: str | None) -> dict:
    """Status of one source from its log, oldest entry first."""
    runs = []
    for e in entries:
        part = (e.get("components") or {}).get(component) if component else e
        if component and part is None:
            if e.get("components"):
                continue
            # A run with no component detail applies to all of them: it either ended
            # before reaching them or found every source version unchanged.
            part = e
        runs.append((_when(e), part.get("outcome"), part.get("reason")))
    if not runs:
        return {"state": "unknown", "outcome": None, "reason": "no runs logged", "last_run": None,
                "last_ok": None, "failed_runs": 0}
    failed = 0
    for _, outcome, _ in reversed(runs):
        if outcome in OK:
            break
        failed += 1
    at, outcome, reason = runs[-1]
    last_ok = next((t for t, o, _ in reversed(runs) if o in OK), None)
    state = "ok" if outcome in OK else ("stale" if outcome == "kept_previous" else "failed")
    return {"state": state, "outcome": outcome, "reason": None if state == "ok" else reason,
            "last_run": at, "last_ok": last_ok, "failed_runs": failed}


def build(log_dir: Path = LOG_DIR) -> list[dict]:
    rows = []
    for name, module, components in SOURCES:
        entries = read_log(log_dir / name)
        for c in components or (None,):
            rows.append({"module": module, "source": c or module, **source_status(entries, c)})
    return rows


def summary(rows: list[dict]) -> str:
    def cell(v):
        return str(v).replace("|", "\\|").replace("\n", " ") if v else "—"
    bad = sum(r["state"] != "ok" for r in rows)
    out = ["## Data health", "",
           "All sources up to date." if not bad else f"**{bad} of {len(rows)} sources did not refresh.**", "",
           "| Module | Source | State | Last confirmed | Failed runs in a row | Reason |", "|---|---|---|---|---|---|"]
    out += [f"| {r['module']} | {r['source']} | {r['state']} | {cell(r['last_ok'])} | {r['failed_runs']} | {cell(r['reason'])} |"
            for r in rows]
    return "\n".join(out) + "\n"


def main() -> int:
    rows = build()
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT_JSON.with_suffix(".tmp")
    tmp.write_text(json.dumps({"generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                               "sources": rows}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, OUT_JSON)
    for r in rows:
        if r["state"] != "ok":
            print(f"::warning::{r['module']} / {r['source']}: {r['state']} "
                  f"({r['failed_runs']} run(s) in a row). {r['reason'] or ''}".replace("\n", " "))
    text = summary(rows)
    target = os.getenv("GITHUB_STEP_SUMMARY")
    if target:
        with open(target, "a", encoding="utf-8") as f:
            f.write(text)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
