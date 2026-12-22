"""
Weekly Energy Report: an automated, evidence-only summary of the latest Permian data.

Runs in the weekly workflow after export_web.py (Energy Intelligence) and international.py, and
before open_data.py (which lists the reports in the sitemap). It does not extract or recompute
source data: it reads the pipeline outputs.

    python weekly_report.py            publish a report for the current ISO week if the data changed
    python weekly_report.py --force    publish (or rebuild) this week's report even without new data
    python weekly_report.py --date 2026-12-14   act as if run on that date (tests, backfills)

Outputs
  docs/reports/<YYYY-Www>.html|json|png   the report, its structured data and its summary image
  docs/report.html                        the latest report
  docs/reports/index.html, feed.xml       archive and RSS feed
  docs/og.png                             site preview image from the latest data (+ ?v= cache key in pages)
  reports/<YYYY-Www>/                     drafts for review, NOT published by the site and never posted
                                          anywhere: report.md, linkedin_es.txt, linkedin_en.txt, REVIEW.md
  data/processed/report_log.jsonl         one line per run: outcome, reason, inputs, gaps, errors

Rules: every figure comes from a pipeline output and carries its period; statements are those of the
Energy Intelligence module (which lists evidence) or plain arithmetic on the data; missing data are
listed, never filled. A new report is published only when the inputs changed (new EIA data, a new
Vaca Muerta version, or a different alert status), so the feed has no empty weeks; --force overrides.
Everything is built in memory and written at the end: a failure publishes nothing and is logged.
"""
from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import hashlib
import html
import json
import logging
import os
import re
import sys
import traceback
from pathlib import Path
from typing import Optional
from xml.sax.saxutils import escape as xml_escape

import pandas as pd

import report_images

log = logging.getLogger("weekly_report")

BASE_URL = "https://chavobutassi.github.io/permian-analytics/"
PROC = Path("data/processed")
DOCS = Path("docs")
REPORTS = DOCS / "reports"
DRAFTS = Path("reports")
LOG = PROC / "report_log.jsonl"
LOG_KEEP = 500
FEED_ITEMS = 52
STALE_DAYS = 45  # ETL success older than this is reported as a gap

MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
             "October", "November", "December"]
MONTHS_ES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
             "octubre", "noviembre", "diciembre"]

# Raw EIA series in the report tables: column, label, unit, decimals
PRODUCTION = [
    ("crude_oil_prod", "Crude oil", "M bbl/d", 2),
    ("tight_oil_prod", "Tight oil (Permian formations)", "M bbl/d", 2),
    ("gas_marketed_prod", "Marketed natural gas", "Bcf/d", 1),
    ("shale_gas_prod", "Shale gas (Permian formations)", "Bcf/d", 1),
    ("us_crude_prod", "U.S. crude oil", "M bbl/d", 2),
    ("_share", "Permian share of U.S. crude", "%", 1),
]
ACTIVITY = [
    ("active_rigs", "Active rigs", "rigs", 1),
    ("new_wells_drilled", "New wells drilled", "wells/month", 0),
    ("new_wells_completed", "New wells completed", "wells/month", 0),
    ("wells_drilled_per_rig", "Wells drilled per rig", "wells/rig/month", 2),
    ("ducs", "Drilled-but-uncompleted wells (DUCs)", "wells", 0),
    ("completion_ratio", "Completions ÷ wells drilled", "ratio", 3),
]
# Energy Intelligence metrics shown as "indicators": key, decimals, whether a % change is meaningful
INDICATORS = [("out_per_rig", 1, True), ("newwell_add", 0, True), ("base_decline", 0, True),
              ("net_change", 1, False), ("decline_rate", 2, True), ("duc_cover", 2, True), ("wti", 2, True),
              ("wti_margin", 2, False)]
METRIC_ES = {
    "crude": "producción de crudo", "share_us": "participación en el crudo de EE.UU.", "gas": "gas de esquisto",
    "rigs": "equipos activos", "drilled": "pozos perforados", "completed": "pozos completados",
    "out_per_rig": "producción por equipo", "newwell_per_rig": "petróleo de pozos nuevos por equipo",
    "wells_per_rig": "pozos perforados por equipo", "newwell_add": "aporte de pozos nuevos",
    "base_decline": "declinación de base", "decline_rate": "tasa de declinación de base",
    "net_change": "variación neta de petróleo", "net_to_decline": "variación neta sobre declinación de base",
    "ducs": "inventario de DUC", "duc_cover": "cobertura de DUC", "wti": "WTI",
    "wti_margin": "margen WTI sobre breakeven",
}
STAT_ES = {"yoy_pct": "interanual", "mom_pct": "mensual", "value": "", "pctile": "percentil histórico",
           "z": "z de la variación mensual", "streak": "meses consecutivos"}
SEVERITY_ORDER = {"alert": 0, "watch": 1, "info": 2}


# ───────────────────────────── helpers ─────────────────────────────

def _read(p: Path) -> Optional[dict]:
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


def _r(v, d=4):
    return None if v is None else round(v, d)


def ym_shift(p: str, months: int) -> str:
    y, m = int(p[:4]), int(p[5:7])
    t = y * 12 + (m - 1) + months
    return f"{t // 12:04d}-{t % 12 + 1:02d}"


def month_en(p: str) -> str:
    return f"{MONTHS_EN[int(p[5:7]) - 1]} {p[:4]}"


def month_es(p: str) -> str:
    return f"{MONTHS_ES[int(p[5:7]) - 1]} de {p[:4]}"


def fmt(v, d, signed=False, es=False) -> str:
    if v is None:
        return "n/a"
    s = f"{v:+,.{d}f}" if signed else f"{v:,.{d}f}"
    if es:
        s = s.replace(",", "§").replace(".", ",").replace("§", ".")
    return s.replace("-", "−")


def pct(v, d=1, es=False) -> str:
    return "n/a" if v is None else fmt(v, d, True, es) + (" %" if es else "%")


def _strip(s: str) -> str:
    return re.sub(r"<[^>]+>", "", s)


def _md(s: str) -> str:
    return re.sub(r"</?b>", "**", s)


def week_of(d: dt.date) -> tuple[str, dt.date]:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}", dt.date.fromisocalendar(y, w, 1)


# ───────────────────────────── build ─────────────────────────────

def load_inputs() -> dict:
    intel = _read(PROC / "intelligence.json")
    if not intel:
        raise FileNotFoundError("data/processed/intelligence.json is missing: run export_web.py first")
    df = pd.read_csv(PROC / "permian.csv", dtype={"period": str})
    df["period"] = df["period"].str[:7]
    return {"df": df.set_index("period"), "intel": intel, "meta": _read(PROC / "_metadata.json") or {},
            "intl": _read(PROC / "international.json"), "last_update": _read(PROC / "last_update.json") or {}}


def _row(df, col, label, unit, d, p) -> dict:
    def val(q):
        if q not in df.index:
            return None
        if col == "_share":
            a, b = _num(df.at[q, "crude_oil_prod"]), _num(df.at[q, "us_crude_prod"])
            return a / b * 100 if a is not None and b else None
        return _num(df.at[q, col])
    v, vp, vy = val(p), val(ym_shift(p, -1)), val(ym_shift(p, -12))
    return {"key": col, "label": label, "unit": unit, "d": d, "period": p, "status": df.at[p, "data_status"] if p in df.index else None,
            "value": _r(v, 6), "prev": _r(vp, 6), "prev_period": ym_shift(p, -1),
            "mom_abs": _r(v - vp, 6) if v is not None and vp is not None else None,
            "mom_pct": _r((v / vp - 1) * 100, 4) if v is not None and vp else None,
            "yoy_pct": _r((v / vy - 1) * 100, 4) if v is not None and vy else None,
            "source": "Derived: crude_oil_prod ÷ us_crude_prod × 100" if col == "_share" else f"EIA STEO, column {col}"}


def _indicator(intel, key, d, pct_ok) -> dict:
    m = (intel.get("metrics") or {}).get(key) or {}
    v, ma = _num(m.get("value")), _num(m.get("mom_abs"))
    return {"key": key, "label": m.get("label", key), "unit": m.get("unit", ""), "d": d, "period": m.get("period"),
            "value": v, "prev": _r(v - ma, 6) if v is not None and ma is not None else None,
            "mom_abs": ma, "mom_pct": _num(m.get("mom_pct")) if pct_ok else None,
            "yoy_pct": _num(m.get("yoy_pct")) if pct_ok else None, "pct_meaningful": pct_ok,
            "source": f"Energy Intelligence: {m.get('formula', '')}", "status": None}


def find_gaps(inp: dict, p: str, rows: list[dict]) -> list[dict]:
    """Every missing or doubtful input, with where it shows. Nothing is filled in."""
    df, intel, meta, intl, lu = inp["df"], inp["intel"], inp["meta"], inp["intl"], inp["last_update"]
    gaps = []
    actual = df[df["data_status"] != "forecast"]
    for col in [c for c in df.columns if c != "data_status"]:
        s = actual[col].dropna()
        last = s.index[-1] if len(s) else None
        if last is None:
            gaps.append({"id": f"series:{col}", "text": f"{col}: no actual values at all."})
        elif last < p:
            gaps.append({"id": f"series:{col}", "text": f"{col}: latest value is {last}, before the latest actual month {p}."})
    for r in rows:
        if r["value"] is None:
            gaps.append({"id": f"value:{r['key']}", "text": f"{r['label']}: no value for {r['period'] or p}; shown as n/a."})
    for a in intel.get("alerts", []):
        if a.get("status") == "unavailable":
            gaps.append({"id": f"alert:{a['id']}", "text": f"Alert rule '{a['name']}' could not be evaluated (missing inputs)."})
    for c in meta.get("controles", []):
        if c.get("estado") in ("warn", "fail"):
            gaps.append({"id": f"check:{c.get('id')}", "text": f"ETL check '{c.get('nombre')}': {c.get('estado')} ({c.get('detalle')})."})
    if lu.get("last_attempt_outcome") and lu.get("last_attempt_outcome") != "published":
        gaps.append({"id": "etl:last_attempt", "text": f"Last ETL attempt ({lu.get('last_attempt', '')[:10]}) did not publish: "
                                                       f"{lu.get('last_attempt_reason', 'no reason recorded')}. The report uses the last good data."})
    succ = lu.get("last_success")
    if succ:
        age = (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(succ)).days
        if age > STALE_DAYS:
            gaps.append({"id": "etl:stale", "text": f"EIA data last refreshed {succ[:10]} ({age} days ago)."})
    fps = {"_metadata.json": meta.get("data_fingerprint"), "intelligence.json": intel.get("data_fingerprint")}
    if all(fps.values()) and len(set(fps.values())) > 1:
        gaps.append({"id": "version:mismatch", "text": "Data version differs between the ETL metadata "
                     f"({fps['_metadata.json']}) and the derived outputs ({fps['intelligence.json']}); "
                     "it is realigned on the next ETL run. Values in this report come from the derived outputs."})
    if not intl:
        gaps.append({"id": "intl:missing", "text": "No Permian vs Vaca Muerta comparison available."})
    else:
        att = intl.get("last_attempt") or {}
        if att.get("outcome") not in (None, "published"):
            gaps.append({"id": "intl:kept_previous", "text": f"Vaca Muerta comparison not refreshed on {att.get('at', '')[:10]} "
                                                             f"({att.get('reason')}); the previous comparison is used."})
        for c in intl.get("checks", []):
            if c.get("status") in ("warn", "fail"):
                gaps.append({"id": f"intl:{c['check']}", "text": f"Vaca Muerta check '{c['check']}': {c['status']} ({c.get('detail')})."})
        err = (intl.get("vm_source") or {}).get("download_error")
        if err:
            gaps.append({"id": "intl:download", "text": f"Vaca Muerta download failed ({err}); cached files were used."})
    return gaps


def _alerts(intel) -> list[dict]:
    out = []
    for a in intel.get("alerts", []):
        h = a.get("history") or {}
        out.append({"id": a["id"], "name": a["name"], "topic": a.get("topic_label", a.get("topic")), "severity": a["severity"],
                    "status": a["status"], "condition": a.get("condition"), "value": _num(a.get("value")),
                    "unit": a.get("unit"), "threshold": _num(a.get("threshold")), "period": a.get("period"),
                    "metric": (a.get("rule") or {}).get("metric"), "stat": (a.get("rule") or {}).get("stat"),
                    "months_met": h.get("months_met"), "months_evaluable": h.get("months_evaluable"),
                    "rate_pct": h.get("rate_pct"), "history_from": h.get("from"), "current_run": h.get("current_run"),
                    "last_before": h.get("last_before")})
    rank = {"triggered": 0, "near": 1, "clear": 2, "unavailable": 3}
    out.sort(key=lambda a: (rank.get(a["status"], 9), SEVERITY_ORDER.get(a["severity"], 9)))
    return out


def inputs_key(inp: dict, alerts: list[dict], gaps: list[dict]) -> str:
    intl = inp["intl"] or {}
    key = {"permian": inp["intel"].get("data_fingerprint"), "intl": intl.get("fingerprints"),
           "last_actual": inp["intel"].get("last_actual"), "alerts": [(a["id"], a["status"]) for a in alerts],
           "gaps": sorted(g["id"] for g in gaps)}
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:16]


def changes_since(prev: Optional[dict], rep: dict, intel: dict) -> list[str]:
    if not prev:
        return ["First report: there is no earlier report to compare with."]
    out = []
    if prev["period"] != rep["period"]:
        out.append(f"New actual month: the latest EIA actual month moved from {prev['period']} to {rep['period']}.")
    if prev["versions"].get("permian") != rep["versions"]["permian"]:
        out.append(f"EIA data version changed ({prev['versions'].get('permian')} → {rep['versions']['permian']}).")
    if prev["versions"].get("vaca_muerta") != rep["versions"].get("vaca_muerta"):
        out.append("Vaca Muerta data were updated"
                   + (f" (latest month {rep['international']['vm_period']})." if rep.get("international") else "."))
    rev = intel.get("revisions") or {}
    for it in (rev.get("items") or [])[:8]:
        d = f"{it['delta_pct']:+.2f}%" if it.get("delta_pct") is not None else f"{it['delta']:+.1f}"
        out.append(f"EIA revision: {it['series']} {it['period']} {it['old']:,.4g} → {it['new']:,.4g} ({d}).")
    if len(rev.get("items") or []) > 8:
        out.append(f"…and {len(rev['items']) - 8} more revisions (see the dashboard's What to watch block).")
    before = {a["id"]: a["status"] for a in prev.get("alerts", [])}
    for a in rep["alerts"]:
        b = before.get(a["id"])
        if b and b != a["status"] and "triggered" in (a["status"], b):
            out.append(f"Alert '{a['name']}': {b} → {a['status']}.")
    old_gaps = {g["id"]: g["text"] for g in prev.get("gaps", [])}
    new_gaps = {g["id"]: g["text"] for g in rep["gaps"]}
    for gid in sorted(old_gaps.keys() - new_gaps.keys()):
        out.append(f"Resolved since the previous report: {old_gaps[gid]}")
    for gid in sorted(new_gaps.keys() - old_gaps.keys()):
        out.append(f"New data gap: {new_gaps[gid]}")
    if not out:
        out.append("No change in the data or in its quality notes since the previous report.")
    return out


def build(today: dt.date, inp: dict, prev: Optional[dict]) -> dict:
    df, intel = inp["df"], inp["intel"]
    p = intel["last_actual"]
    week, monday = week_of(today)
    prod = [_row(df, *x, p) for x in PRODUCTION]
    act = [_row(df, *x, p) for x in ACTIVITY]
    ind = [_indicator(intel, *x) for x in INDICATORS]
    alerts = _alerts(intel)
    gaps = find_gaps(inp, p, prod + act + ind)
    est = df[df["data_status"] == "estimate"].index
    moves = sorted([r for r in prod + act + ind if r["mom_pct"] is not None and r["key"] != "_share"],
                   key=lambda r: -abs(r["mom_pct"]))[:5]
    intl = inp["intl"]
    intl_block = None
    if intl and intl.get("basins"):
        vm = intl["basins"]["vaca_muerta"]
        intl_block = {"common_latest": intl.get("common_latest"), "vm_period": (intl.get("vm_source") or {}).get("period_to"),
                      "findings": [f["text"] for f in intl.get("findings", [])[:4]],
                      "vm_flagged": vm.get("flagged"), "generated_at": intl.get("generated_at")}
    meta, lu = inp["meta"], inp["last_update"]
    rep = {
        "id": week, "week_monday": monday.isoformat(),
        "week_label": f"Week {int(week[-2:])}, {week[:4]}",
        "period": p, "period_label": month_en(p),
        "estimate_range": [est[0], est[-1]] if len(est) else None,
        "forecast_from": intel.get("forecast_from"),
        "versions": {"permian": intel.get("data_fingerprint"),
                     "vaca_muerta": ((intl or {}).get("fingerprints") or {}).get("vaca_muerta")},
        "updated": {"etl_last_success": lu.get("last_success"), "etl_last_attempt": lu.get("last_attempt"),
                    "etl_last_outcome": lu.get("last_attempt_outcome"), "intelligence": intel.get("generated_at"),
                    "international": (intl or {}).get("generated_at"),
                    "vaca_muerta_pipeline": ((intl or {}).get("vm_source") or {}).get("pipeline_run_utc")},
        "production": prod, "activity": act, "indicators": ind, "largest_moves": [m["key"] for m in moves],
        "highlights": [{"topic": s.get("topic_label"), "text": s["text"]} for s in intel.get("shows", [])],
        "alerts": alerts,
        "alert_counts": {"triggered": sum(a["status"] == "triggered" for a in alerts),
                         "near": sum(a["status"] == "near" for a in alerts), "total": len(alerts)},
        "international": intl_block,
        "gaps": gaps,
        "breakeven": (intel.get("config") or {}).get("breakeven"),
        "next_release": next((_strip(w["text"]).split(" Every block")[0] for w in intel.get("watch", []) if w.get("kind") != "alert"
                              and "Next EIA" in w.get("text", "")), None),
    }
    rep["inputs_key"] = inputs_key(inp, alerts, gaps)
    rep["changes"] = changes_since(prev, rep, intel)
    rep["notes"] = method_notes(rep)
    rep.update(visual_data(rep, df, p))
    return rep


def method_notes(r: dict) -> list[str]:
    n = []
    if r["estimate_range"]:
        n.append(f"{r['estimate_range'][0]} to {r['estimate_range'][1]} are the three most recent actual months, flagged as "
                 "estimates by this project: the EIA fills them with model estimates and revises them in later releases.")
    n.append(f"EIA forecast months (from {r['forecast_from']}) are not used in this report." if r.get("forecast_from")
             else "EIA forecast months are not used in this report.")
    n.append("Month-on-month changes compare the latest actual month with the month before; year-on-year with the same "
             "month a year earlier. Percent changes are not shown where the base can be near zero (net change, WTI margin).")
    n.append("Highlights and alerts come from the Energy Intelligence module: each lists its evidence; alert thresholds "
             "are this project's choices and the historical frequency is not a probability.")
    n.append("Tight oil and shale gas cover Permian formations; crude oil and marketed gas cover the EIA Permian region. "
             "The scopes differ.")
    n.append("WTI is a national benchmark price, not a Permian price.")
    if r["international"]:
        n.append("The Vaca Muerta comparison uses a different source (Secretaría de Energía) with different definitions; "
                 "recent Vaca Muerta months are provisional.")
    n.append("No statement in this report assigns causes or makes forecasts. Methodology: METHODOLOGY.md.")
    return n


def visual_data(r: dict, df, p: str) -> dict:
    def get(key, rows=("production", "activity", "indicators")):
        return next(x for k in rows for x in r[k] if x["key"] == key)
    crude, rigs, ducs, wti, share, net = (get("crude_oil_prod"), get("active_rigs"), get("ducs"), get("wti"),
                                          get("_share"), get("net_change"))
    tiles = [
        {"label": "Crude oil", "value": crude["value"], "d": 2, "unit": "million barrels per day", "mom": crude["mom_pct"], "yoy": crude["yoy_pct"]},
        {"label": "Active rigs", "value": rigs["value"], "d": 0, "unit": "rigs", "mom": rigs["mom_pct"], "yoy": rigs["yoy_pct"], "oil": False},
        {"label": "DUC inventory", "value": ducs["value"], "d": 0, "unit": "drilled, uncompleted wells", "mom": ducs["mom_pct"], "yoy": ducs["yoy_pct"], "oil": False},
        {"label": "WTI", "value": wti["value"], "d": 2, "prefix": "$", "unit": "US$ per barrel (national)", "mom": wti["mom_pct"], "yoy": wti["yoy_pct"]},
        {"label": "Share of U.S. crude", "value": share["value"], "d": 1, "unit": "% of U.S. crude oil", "mom": share["mom_abs"], "mom_unit": " pts", "mom_d": 1},
        {"label": "Net oil change", "value": net["value"], "d": 0, "unit": "k bbl/d: new wells − base decline", "mom": net["mom_abs"], "mom_unit": " k", "mom_d": 1},
    ]
    act = df[df["data_status"] != "forecast"]
    est_idx = list(act.index[-36:]).index(r["estimate_range"][0]) if r["estimate_range"] and r["estimate_range"][0] in act.index[-36:] else None

    def pts(col, n=None, scale=1.0):
        s = act[col] if n is None else act[col].iloc[-n:]
        return [(q, None if _num(v) is None else _num(v) * scale) for q, v in s.items()]
    crude_long = pts("crude_oil_prod")
    og_line = (f"Crude {fmt(crude['value'], 2)} M b/d · Rigs {fmt(rigs['value'], 0)} · DUCs {fmt(ducs['value'], 0)} · "
               f"WTI ${fmt(wti['value'], 2)} · {month_en(p)} (EIA{' estimate' if crude['status'] == 'estimate' else ''})")
    return {"card_tiles": tiles, "og_line": og_line, "trends": {
        "crude": {"title": "Crude oil production", "subtitle": "million barrels per day, last 36 actual months",
                  "points": pts("crude_oil_prod", 36), "est_from": est_idx},
        "rigs": {"title": "Active rigs", "subtitle": "rigs, last 36 actual months", "points": pts("active_rigs", 36),
                 "est_from": est_idx},
        "crude_long": {"points": crude_long,
                       "caption": f"Permian crude oil production, monthly, {crude_long[0][0]} to {p} · EIA Short-Term Energy Outlook"},
    }}


# ───────────────────────────── rendering ─────────────────────────────

NAV = [("index.html", "Dashboard"), ("briefing.html", "Briefing"), ("wells.html", "Wells map"),
       ("diorama.html", "3D diorama"), ("compare.html", "Permian vs Vaca Muerta"), ("basins.html", "U.S. shale basins"), ("environment.html", "Environment"), ("well-production.html", "Well production"), ("open-data.html", "Open data"),
       ("report.html", "Weekly report")]


def _nav(prefix: str) -> str:
    return "".join(f'    <a href="{prefix}{h}"{" class=\"active\"" if h == "report.html" else ""}>{t}</a>\n' for h, t in NAV)


STYLE = """
  :root{--bg:#07141c;--card:#0e2230;--card2:#112a3b;--border:#1c3a4d;--hair:#16303f;--ink:#e8eef3;--muted:#8da4b5;--soft:#b9c9d6;--oil:#f2a33a;--up:#4cc38a;--down:#e86a6a}
  *{box-sizing:border-box}
  body{margin:0;background:radial-gradient(1200px 520px at 80% -120px,#0f2f43 0,rgba(15,47,67,0) 70%),var(--bg);color:var(--ink);font-family:Inter,system-ui,sans-serif;font-size:14px;line-height:1.55}
  .mono{font-family:"IBM Plex Mono",monospace}
  .wrap{max-width:1320px;margin:0 auto;padding:0 clamp(12px,2.5vw,24px)}
  a{color:var(--oil)}
  .hero{padding:30px 0 6px}
  .kicker{font-family:"IBM Plex Mono",monospace;font-size:12px;letter-spacing:.16em;text-transform:uppercase;color:var(--muted);margin:0 0 10px}
  h1{font-family:Archivo,sans-serif;font-size:clamp(28px,4.4vw,44px);line-height:1.05;margin:0 0 12px;letter-spacing:-.015em}
  .lede{color:var(--soft);font-size:15.5px;max-width:90ch;margin:0}
  .lede b{color:#fff}
  section.blk{padding:26px 0 4px}
  .sec-h{display:flex;align-items:baseline;gap:12px;margin:0 0 8px}
  .sec-h .n{font-family:"IBM Plex Mono",monospace;font-size:12px;color:var(--oil);font-weight:600}
  h2{font-family:Archivo,sans-serif;font-size:22px;margin:0}
  .sec-d{color:var(--muted);margin:0 0 12px;max-width:90ch}
  .two{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,.9fr);gap:18px;align-items:start}
  @media(max-width:1000px){.two{grid-template-columns:1fr}}
  .card-img{width:100%;height:auto;border-radius:12px;border:1px solid var(--border);display:block}
  .panel{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:14px 18px;color:var(--soft)}
  .panel li{margin-bottom:6px}
  .panel b{color:#fff}
  .tbl-wrap{overflow-x:auto;background:var(--card);border:1px solid var(--border);border-radius:12px}
  table.f{width:100%;border-collapse:collapse;font-size:13px;min-width:760px}
  table.f th{text-align:left;font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);padding:8px 10px;border-bottom:1px solid var(--border)}
  table.f td{padding:7px 10px;border-bottom:1px solid var(--hair);vertical-align:top;color:var(--soft)}
  table.f td.num{text-align:right;font-family:"IBM Plex Mono",monospace;white-space:nowrap}
  table.f th.num{text-align:right}
  table.f td:first-child{color:#fff}
  .up{color:var(--up)}.down{color:var(--down)}
  .tag{display:inline-block;font-size:10.5px;font-weight:600;text-transform:uppercase;letter-spacing:.04em;padding:1px 7px;border-radius:999px;border:1px solid var(--border);color:var(--muted)}
  .tag.estimate,.tag.near{color:var(--oil);border-color:#5a4220}
  .tag.triggered{color:#1a1205;background:var(--oil);border-color:var(--oil)}
  .sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
  ul.plain{margin:0;padding-left:18px}
  footer{border-top:1px solid var(--hair);color:var(--muted);font-size:12px;padding:18px 0 44px;line-height:1.7;margin-top:26px}
  footer .sig{display:flex;align-items:center;gap:10px;margin-top:12px}
  footer .sig img{height:26px}
"""


def _cls(v):
    return "" if v is None or v == 0 else ("up" if v > 0 else "down")


def _table(rows: list[dict], caption: str, show_status=True) -> str:
    e = html.escape
    body = []
    for r in rows:
        d = r["d"]
        st = f'<span class="tag {e(r["status"] or "")}">{e(r["status"] or "")}</span>' if show_status and r.get("status") else ""
        body.append(
            f"<tr><td>{e(r['label'])}</td><td>{e(r['unit'])}</td><td class=\"num\">{fmt(r['value'], d)}</td>"
            f"<td class=\"num\">{fmt(r['prev'], d)}</td><td class=\"num {_cls(r['mom_abs'])}\">{fmt(r['mom_abs'], d, True)}</td>"
            f"<td class=\"num {_cls(r['mom_pct'])}\">{pct(r['mom_pct'])}</td><td class=\"num {_cls(r['yoy_pct'])}\">{pct(r['yoy_pct'])}</td>"
            + (f"<td>{st}</td>" if show_status else "") + "</tr>")
    p = rows[0]["period"] or ""
    st_h = '<th scope="col">Status</th>' if show_status else ""
    return (f'<div class="tbl-wrap"><table class="f"><caption class="sr">{e(caption)}</caption><thead><tr>'
            f'<th scope="col">Indicator</th><th scope="col">Unit</th><th scope="col" class="num">{e(p)}</th>'
            f'<th scope="col" class="num">{e(ym_shift(p, -1) if p else "")}</th><th scope="col" class="num">Change</th>'
            f'<th scope="col" class="num">m/m</th><th scope="col" class="num">y/y</th>{st_h}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def render_html(r: dict, prefix: str, canonical: str, archive: list[dict]) -> str:
    e = html.escape
    rows_all = {x["key"]: x for k in ("production", "activity", "indicators") for x in r[k]}
    moves = "".join(f"<li><b>{e(rows_all[k]['label'])}</b>: {pct(rows_all[k]['mom_pct'])} m/m "
                    f"({fmt(rows_all[k]['prev'], rows_all[k]['d'])} → {fmt(rows_all[k]['value'], rows_all[k]['d'])} {e(rows_all[k]['unit'])})</li>"
                    for k in r["largest_moves"])
    hl = "".join(f"<li><span class=\"tag\">{e(h['topic'] or '')}</span> {h['text']}</li>" for h in r["highlights"])
    al_rows = []
    for a in r["alerts"]:
        if a["status"] not in ("triggered", "near"):
            continue
        hist = (f"{a['months_met']} of {a['months_evaluable']} months since {a['history_from']} ({a['rate_pct']}%)"
                if a.get("months_evaluable") else "n/a")
        al_rows.append(f"<tr><td>{e(a['name'])}</td><td><span class=\"tag {e(a['status'])}\">{e(a['status'])}</span></td>"
                       f"<td>{e(a['severity'])}</td><td>{e(a['condition'] or '')}</td>"
                       f"<td class=\"num\">{fmt(a['value'], 2)} {e(a['unit'] or '')}</td><td>{e(hist)}</td>"
                       f"<td class=\"num\">{a.get('current_run') or 0}</td></tr>")
    alerts_html = (f'<div class="tbl-wrap"><table class="f"><caption class="sr">Alerts triggered or near their threshold</caption>'
                   f'<thead><tr><th scope="col">Rule</th><th scope="col">Status</th><th scope="col">Severity</th><th scope="col">Condition</th>'
                   f'<th scope="col" class="num">Value</th><th scope="col">Held in history</th><th scope="col" class="num">Run (months)</th>'
                   f'</tr></thead><tbody>{"".join(al_rows)}</tbody></table></div>') if al_rows else '<p class="panel">No rule is triggered or near its threshold.</p>'
    ac = r["alert_counts"]
    gaps = ("<ul class=\"plain\">" + "".join(f"<li>{e(g['text'])}</li>" for g in r["gaps"]) + "</ul>") if r["gaps"] \
        else "<p>No missing data detected: every series has a value for the latest actual month and every check passed.</p>"
    intl = ""
    if r["international"]:
        i = r["international"]
        intl = f"""
  <section class="blk" id="international" aria-labelledby="h-intl">
    <div class="sec-h"><span class="n">07</span><h2 id="h-intl">Permian vs Vaca Muerta</h2></div>
    <p class="sec-d">Latest month both basins report: {e(i['common_latest'] or 'n/a')}. Details and definitions: <a href="{prefix}compare.html">comparison page</a>.</p>
    <div class="panel"><ul class="plain">{''.join(f'<li>{t}</li>' for t in i['findings'])}</ul></div>
  </section>"""
    est = r["estimate_range"]
    u = r["updated"]
    upd = "".join(f"<li>{e(k)}: <span class=\"mono\">{e(v or 'n/a')}</span></li>" for k, v in [
        ("EIA data, last successful ETL run", u["etl_last_success"]), ("EIA data, last ETL attempt", f"{u['etl_last_attempt']} ({u['etl_last_outcome']})"),
        ("Energy Intelligence rebuilt", u["intelligence"]), ("Comparison rebuilt", u["international"]),
        ("Vaca Muerta Analytics pipeline run", u["vaca_muerta_pipeline"]),
        ("Data version (EIA)", r["versions"]["permian"]), ("Data version (Vaca Muerta)", r["versions"]["vaca_muerta"])])
    arch = "".join(f'<li><a href="{prefix}reports/{e(a["id"])}.html">{e(a["id"])}</a> · data through {e(a["period"])}</li>'
                   for a in archive[:6])
    desc = (f"Permian Basin weekly energy report, {r['week_label']}: EIA data through {r['period_label']}. "
            f"Production, drilling activity, month-on-month changes, {ac['triggered']} alerts triggered, data gaps and methodology notes.")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Permian Weekly Energy Report — {e(r['week_label'])} (EIA data through {e(r['period_label'])})</title>
<meta name="description" content="{e(desc)}">
<link rel="canonical" href="{canonical}">
<link rel="alternate" type="application/rss+xml" title="Permian Weekly Energy Report" href="{prefix}reports/feed.xml">
<meta property="og:type" content="article">
<meta property="og:site_name" content="Claudio Butassi · Energy &amp; Data Analytics">
<meta property="og:title" content="Permian Weekly Energy Report — {e(r['week_label'])}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{canonical}">
<meta property="og:image" content="{BASE_URL}reports/{e(r['id'])}.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="1200">
<meta name="twitter:card" content="summary_large_image">
<script src="{prefix}analytics.js" defer></script>
<script src="{prefix}i18n.js" defer></script>
<script src="{prefix}fold.js" defer></script>
<link rel="icon" type="image/svg+xml" href="{prefix}favicon.svg">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Archivo:wght@700;800&family=Inter:wght@400;500;600&family=IBM+Plex+Mono:wght@500;600&display=swap" rel="stylesheet">
<style>{STYLE}</style>
<link rel="stylesheet" href="{prefix}site.css">
</head>
<body>
  <nav class="pagenav"><div class="wrap">
{_nav(prefix)}  </div></nav>

<header class="site-hd"><div class="wrap in">
  <img src="{prefix}logo-primary-dark.svg" alt="Claudio Butassi — Energy & Data Analytics">
  <span class="live"><span class="dot static"></span>Weekly report · <b>{e(r['id'])}</b> · EIA STEO actual through <b>{e(r['period'])}</b> · data <b>{e(r['versions']['permian'] or '—')}</b></span>
</div></header>

<main class="wrap">
  <section class="hero">
    <p class="kicker">Weekly energy report · {e(r['week_label'])} · <a href="{prefix}reports/feed.xml">RSS</a> · <a href="{prefix}reports/index.html">All reports</a></p>
    <h1>Permian Weekly Energy Report</h1>
    <p class="lede">Latest EIA actual month: <b>{e(r['period_label'])}</b>{f" ({e(est[0])} to {e(est[1])} are estimates and can be revised)" if est else ""}. Generated automatically from the project's pipeline outputs: every figure below carries its period and source, missing data are listed, and nothing is forecast or explained causally. <b>{ac['triggered']}</b> of {ac['total']} alert rules are triggered and <b>{ac['near']}</b> are near their threshold.</p>
  </section>

  <section class="blk" id="summary" aria-labelledby="h-sum">
    <div class="sec-h"><span class="n">01</span><h2 id="h-sum">This week</h2></div>
    <div class="two">
      <img class="card-img" src="{prefix}reports/{e(r['id'])}.png" width="1200" height="1200" alt="Summary image: crude oil {fmt(rows_all['crude_oil_prod']['value'], 2)} million barrels per day, {fmt(rows_all['active_rigs']['value'], 0)} active rigs, {fmt(rows_all['ducs']['value'], 0)} DUC wells and WTI ${fmt(rows_all['wti']['value'], 2)} in {e(r['period'])}, with 36-month trends.">
      <div>
        <div class="panel"><b>What changed since the previous report</b><ul class="plain">{''.join(f'<li>{e(c)}</li>' for c in r['changes'])}</ul></div>
        <div class="panel" style="margin-top:14px"><b>Largest month-on-month changes ({e(ym_shift(r['period'], -1))} → {e(r['period'])})</b><ul class="plain">{moves}</ul></div>
        <div class="panel" style="margin-top:14px"><b>Data gaps and quality</b>{gaps}</div>
      </div>
    </div>
  </section>

  <section class="blk" id="production" aria-labelledby="h-prod">
    <div class="sec-h"><span class="n">02</span><h2 id="h-prod">Production</h2></div>
    <p class="sec-d">EIA STEO, latest actual month against the month before and the same month a year earlier.</p>
    {_table(r['production'], 'Production')}
  </section>

  <section class="blk" id="activity" aria-labelledby="h-act">
    <div class="sec-h"><span class="n">03</span><h2 id="h-act">Drilling activity</h2></div>
    <p class="sec-d">Rigs, wells and the inventory of drilled-but-uncompleted wells. The EIA publishes no forecast for these series.</p>
    {_table(r['activity'], 'Drilling activity')}
  </section>

  <section class="blk" id="indicators" aria-labelledby="h-ind">
    <div class="sec-h"><span class="n">04</span><h2 id="h-ind">Key indicators</h2></div>
    <p class="sec-d">Derived indicators of the Energy Intelligence module, with the same definitions as the <a href="{prefix}index.html#intelligence">dashboard</a>.</p>
    {_table(r['indicators'], 'Key indicators', show_status=False)}
    <div class="panel" style="margin-top:14px"><b>Highlights</b> <span class="sec-d">(statements of the Energy Intelligence module; each lists its evidence there)</span><ul class="plain">{hl}</ul></div>
  </section>

  <section class="blk" id="alerts" aria-labelledby="h-al">
    <div class="sec-h"><span class="n">05</span><h2 id="h-al">Alerts</h2></div>
    <p class="sec-d">{ac['triggered']} triggered, {ac['near']} near their threshold, of {ac['total']} rules. "Held in history" is how often the same rule held in past actual months: a frequency, not a probability.</p>
    {alerts_html}
  </section>

  <section class="blk" id="method" aria-labelledby="h-m">
    <div class="sec-h"><span class="n">06</span><h2 id="h-m">Methodological notes</h2></div>
    <div class="panel"><ul class="plain">{''.join(f'<li>{e(n)}</li>' for n in r['notes'])}</ul>
    {f'<p>{e(r["next_release"])}</p>' if r.get('next_release') else ''}</div>
  </section>
{intl}
  <section class="blk" id="sources" aria-labelledby="h-src">
    <div class="sec-h"><span class="n">08</span><h2 id="h-src">Sources, versions and update dates</h2></div>
    <div class="panel"><ul class="plain">
      <li>U.S. Energy Information Administration, <i>Short-Term Energy Outlook</i>, via the EIA API v2.</li>
      <li>Vaca Muerta: Secretaría de Energía de la Nación (Argentina), via <a href="https://github.com/chavobutassi/vaca-muerta-analytics">Vaca Muerta Analytics</a>.</li>
      {upd}
      <li>Structured data of this report: <a href="{prefix}reports/{e(r['id'])}.json">{e(r['id'])}.json</a>. Datasets: <a href="{prefix}open-data.html">Open data</a>.</li>
    </ul></div>
    {f'<div class="panel" style="margin-top:14px"><b>Recent reports</b><ul class="plain">{arch}</ul></div>' if arch else ''}
  </section>

  <footer>
    Generated by <code>weekly_report.py</code> in the weekly pipeline. Sources: U.S. EIA Short-Term Energy Outlook; Secretaría de Energía (Argentina). Visits are measured with PostHog, without cookies or session recording.
    <div class="sig"><img src="{prefix}logo-primary-dark.svg" alt="Claudio Butassi"><span class="mono">Claudio Butassi · Energy &amp; Data Analytics · github.com/chavobutassi</span></div>
  </footer>
</main>
</body>
</html>
"""


def render_archive(archive: list[dict]) -> str:
    e = html.escape
    items = "".join(f'<tr><td><a href="{e(a["id"])}.html">{e(a["id"])}</a></td><td>{e(a["published"][:10])}</td>'
                    f'<td>{e(a["period"])}</td><td class="num">{a["triggered"]}</td><td class="num">{a["gaps"]}</td></tr>'
                    for a in archive)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>All reports — Permian Weekly Energy Report</title>
<meta name="description" content="Archive of the Permian Weekly Energy Report: automated summaries of EIA Permian Basin production, drilling activity and alerts.">
<link rel="canonical" href="{BASE_URL}reports/index.html">
<link rel="alternate" type="application/rss+xml" title="Permian Weekly Energy Report" href="feed.xml">
<script src="../analytics.js" defer></script>
<script src="../i18n.js" defer></script>
<script src="../fold.js" defer></script>
<link rel="icon" type="image/svg+xml" href="../favicon.svg">
<link href="https://fonts.googleapis.com/css2?family=Archivo:wght@700;800&family=Inter:wght@400;500;600&family=IBM+Plex+Mono:wght@500;600&display=swap" rel="stylesheet">
<style>{STYLE}</style>
<link rel="stylesheet" href="../site.css">
</head>
<body>
  <nav class="pagenav"><div class="wrap">
{_nav('../')}  </div></nav>
<main class="wrap">
  <section class="hero">
    <p class="kicker">Weekly energy report · archive · <a href="feed.xml">RSS feed</a></p>
    <h1>All reports</h1>
    <p class="lede">A report is published in the weekly run when the data changed: a new EIA release, new Vaca Muerta data or a different alert status. Weeks without new data have no report.</p>
  </section>
  <section class="blk"><div class="tbl-wrap"><table class="f"><caption class="sr">All reports</caption>
    <thead><tr><th scope="col">Report</th><th scope="col">Published</th><th scope="col">EIA data through</th><th scope="col" class="num">Alerts triggered</th><th scope="col" class="num">Data gaps</th></tr></thead>
    <tbody>{items}</tbody></table></div></section>
  <footer>Generated by <code>weekly_report.py</code>.</footer>
</main>
</body>
</html>
"""


def render_feed(archive: list[dict]) -> str:
    items = []
    for a in archive[:FEED_ITEMS]:
        url = f"{BASE_URL}reports/{a['id']}.html"
        pub = email.utils.format_datetime(dt.datetime.fromisoformat(a["published"]))
        items.append(f"""    <item>
      <title>{xml_escape(a['title'])}</title>
      <link>{url}</link>
      <guid isPermaLink="true">{url}</guid>
      <pubDate>{pub}</pubDate>
      <description>{xml_escape(a['summary'])}</description>
      <enclosure url="{BASE_URL}reports/{a['id']}.png" length="{a['png_bytes']}" type="image/png"/>
    </item>
""")
    last = email.utils.format_datetime(dt.datetime.fromisoformat(archive[0]["published"])) if archive else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>Permian Weekly Energy Report</title>
    <link>{BASE_URL}report.html</link>
    <atom:link href="{BASE_URL}reports/feed.xml" rel="self" type="application/rss+xml"/>
    <description>Automated weekly summary of Permian Basin oil and gas data from the U.S. EIA Short-Term Energy Outlook: production, drilling activity, alerts, data gaps and methodology notes.</description>
    <language>en</language>
    <lastBuildDate>{last}</lastBuildDate>
{''.join(items)}  </channel>
</rss>
"""


def summary_text(r: dict) -> str:
    rows = {x["key"]: x for k in ("production", "activity") for x in r[k]}
    c, g, d, w = rows["crude_oil_prod"], rows["active_rigs"], rows["ducs"], next(x for x in r["indicators"] if x["key"] == "wti")
    return (f"EIA data through {r['period_label']}: crude oil {fmt(c['value'], 2)} M bbl/d ({pct(c['mom_pct'])} m/m, "
            f"{pct(c['yoy_pct'])} y/y); {fmt(g['value'], 0)} active rigs ({pct(g['mom_pct'])} m/m); {fmt(d['value'], 0)} DUC wells; "
            f"WTI ${fmt(w['value'], 2)}. {r['alert_counts']['triggered']} of {r['alert_counts']['total']} alert rules triggered. "
            f"{len(r['gaps'])} data gap(s) noted.")


# ───────────────────────────── drafts for review ─────────────────────────────

def _lead_alert(r):
    return next((a for a in r["alerts"] if a["status"] == "triggered"), None)


def linkedin(r: dict, es: bool) -> str:
    rows = {x["key"]: x for k in ("production", "activity", "indicators") for x in r[k]}
    c, g, dr, co, d, w = (rows[k] for k in ("crude_oil_prod", "active_rigs", "new_wells_drilled", "new_wells_completed", "ducs", "wti"))
    sh = rows["_share"]
    url = f"{BASE_URL}reports/{r['id']}.html"
    p = r["period"]
    est = r["estimate_range"]
    a = _lead_alert(r)
    ac = r["alert_counts"]
    if es:
        L = [f"Cuenca Permian: actualización semanal de datos (EIA, datos hasta {month_es(p)})", ""]
        L.append(f"• Petróleo crudo: {fmt(c['value'], 2, es=True)} millones de barriles/día ({pct(c['mom_pct'], es=True)} mensual, "
                 f"{pct(c['yoy_pct'], es=True)} interanual); {fmt(sh['value'], 1, es=True)} % del crudo de EE.UU.")
        L.append(f"• Equipos de perforación activos: {fmt(g['value'], 0, es=True)} ({fmt(g['mom_abs'], 1, True, es=True)} en el mes, "
                 f"{pct(g['yoy_pct'], es=True)} interanual).")
        L.append(f"• Pozos perforados / completados: {fmt(dr['value'], 0, es=True)} / {fmt(co['value'], 0, es=True)} por mes.")
        L.append(f"• Pozos perforados sin completar (DUC): {fmt(d['value'], 0, es=True)} ({fmt(d['mom_abs'], 0, True, es=True)} en el mes).")
        L.append(f"• WTI: {fmt(w['value'], 2, es=True)} US$/barril ({pct(w['mom_pct'], es=True)} mensual).")
        if a:
            stat = STAT_ES.get(a["stat"] or "", "")
            v = pct(a["value"], 1, es=True) if a["unit"] == "%" else f"{fmt(a['value'], 1, es=True)} {a['unit'] or ''}".strip()
            L.append(f"• Alertas: {ac['triggered']} de {ac['total']} reglas activadas; por ejemplo, "
                     f"{METRIC_ES.get(a['metric'], a['metric'])}{' ' + stat if stat else ''}: {v}.")
        else:
            L.append(f"• Alertas: ninguna de las {ac['total']} reglas está activada.")
        L.append("")
        if est:
            L.append(f"Los meses de {month_es(est[0])} a {month_es(est[1])} son estimaciones de la EIA y pueden revisarse. "
                     "Solo datos: sin pronósticos propios ni atribución de causas.")
        L += ["", f"Informe completo, datos y metodología: {url}", "",
              "#Permian #PetróleoYGas #Energía #DatosAbiertos #EIA"]
    else:
        L = [f"Permian Basin weekly data update (EIA, data through {month_en(p)})", ""]
        L.append(f"• Crude oil: {fmt(c['value'], 2)} million barrels/day ({pct(c['mom_pct'])} m/m, {pct(c['yoy_pct'])} y/y); "
                 f"{fmt(sh['value'], 1)}% of U.S. crude.")
        L.append(f"• Active rigs: {fmt(g['value'], 0)} ({fmt(g['mom_abs'], 1, True)} m/m, {pct(g['yoy_pct'])} y/y).")
        L.append(f"• Wells drilled / completed: {fmt(dr['value'], 0)} / {fmt(co['value'], 0)} per month.")
        L.append(f"• Drilled-but-uncompleted wells (DUCs): {fmt(d['value'], 0)} ({fmt(d['mom_abs'], 0, True)} m/m).")
        L.append(f"• WTI: ${fmt(w['value'], 2)}/bbl ({pct(w['mom_pct'])} m/m).")
        if a:
            L.append(f"• Alerts: {ac['triggered']} of {ac['total']} rules triggered, including \"{a['name']}\" "
                     f"({pct(a['value']) if a['unit'] == '%' else fmt(a['value'], 1) + ' ' + (a['unit'] or '')}).")
        else:
            L.append(f"• Alerts: none of the {ac['total']} rules is triggered.")
        L.append("")
        if est:
            L.append(f"{month_en(est[0])} to {month_en(est[1])} are EIA estimates and may be revised. "
                     "Data only: no forecasts of our own, no causes assigned.")
        L += ["", f"Full report, data and method: {url}", "", "#PermianBasin #OilAndGas #EnergyData #OpenData #EIA"]
    return "\n".join(L) + "\n"


def review_md(r: dict) -> str:
    rows = {x["key"]: x for k in ("production", "activity", "indicators") for x in r[k]}
    ev = []
    for k in ("crude_oil_prod", "_share", "active_rigs", "new_wells_drilled", "new_wells_completed", "ducs", "wti"):
        x = rows[k]
        ev.append(f"| {x['label']} | {x['period']} | {fmt(x['value'], x['d'])} {x['unit']} | {fmt(x['prev'], x['d'])} | "
                  f"{pct(x['mom_pct'])} | {pct(x['yoy_pct'])} | {x['source']} |")
    a = _lead_alert(r)
    gaps = "\n".join(f"- {g['text']}" for g in r["gaps"]) or "- None detected."
    return f"""# Review: {r['id']} (drafts, not published)

These texts are drafts generated by `weekly_report.py`. **Nothing is posted automatically**: the pipeline
does not connect to LinkedIn or any other network. Review, edit and post by hand.

- Report: {BASE_URL}reports/{r['id']}.html (live after the next GitHub Pages deploy)
- Image to attach: `docs/reports/{r['id']}.png` ({BASE_URL}reports/{r['id']}.png)
- Drafts: `linkedin_es.txt`, `linkedin_en.txt`

## Checklist
- [ ] The numbers match the evidence table below and the report.
- [ ] The estimate notice is kept (recent EIA months can be revised).
- [ ] No cause or forecast was added while editing.
- [ ] The report link opens (after deploy).
- [ ] Data gaps below do not affect the figures you post.

## Evidence for each figure in the drafts
| Figure | Period | Value | Previous month | m/m | y/y | Source |
|---|---|---|---|---|---|---|
{chr(10).join(ev)}
{f"| Alert: {a['name']} | {a['period']} | {fmt(a['value'], 2)} {a['unit']} | threshold {fmt(a['threshold'], 2)} | | | Energy Intelligence rule `{a['id']}` |" if a else ""}

Data version: `{r['versions']['permian']}`. Alerts triggered: {r['alert_counts']['triggered']} of {r['alert_counts']['total']}.

## Data gaps noted in the report
{gaps}
"""


def report_md(r: dict) -> str:
    def tbl(rows):
        out = ["| Indicator | Unit | " + rows[0]["period"] + " | " + ym_shift(rows[0]["period"], -1) + " | Change | m/m | y/y | Status |",
               "|---|---|---:|---:|---:|---:|---:|---|"]
        for x in rows:
            out.append(f"| {x['label']} | {x['unit']} | {fmt(x['value'], x['d'])} | {fmt(x['prev'], x['d'])} | "
                       f"{fmt(x['mom_abs'], x['d'], True)} | {pct(x['mom_pct'])} | {pct(x['yoy_pct'])} | {x.get('status') or ''} |")
        return "\n".join(out)
    al = [f"- **{a['name']}** ({a['status']}, {a['severity']}): {a['condition']}; value {fmt(a['value'], 2)} {a['unit']}; "
          f"held in {a['months_met']} of {a['months_evaluable']} months since {a['history_from']}."
          for a in r["alerts"] if a["status"] in ("triggered", "near")]
    intl = ""
    if r["international"]:
        intl = "\n## Permian vs Vaca Muerta\n" + "\n".join(f"- {_md(t)}" for t in r["international"]["findings"]) + "\n"
    return f"""# Permian Weekly Energy Report: {r['week_label']}

EIA STEO data through **{r['period_label']}**{f" ({r['estimate_range'][0]} to {r['estimate_range'][1]} are estimates)" if r['estimate_range'] else ""}. Data version `{r['versions']['permian']}`.
Web version: {BASE_URL}reports/{r['id']}.html

## What changed since the previous report
{chr(10).join('- ' + c for c in r['changes'])}

## Production
{tbl(r['production'])}

## Drilling activity
{tbl(r['activity'])}

## Key indicators
{tbl(r['indicators'])}

### Highlights (Energy Intelligence)
{chr(10).join('- ' + _md(h['text']) for h in r['highlights'])}

## Alerts ({r['alert_counts']['triggered']} triggered, {r['alert_counts']['near']} near, of {r['alert_counts']['total']})
{chr(10).join(al) or '- None triggered or near.'}
{intl}
## Data gaps and quality
{chr(10).join('- ' + g['text'] for g in r['gaps']) or '- None detected.'}

## Methodological notes
{chr(10).join('- ' + n for n in r['notes'])}
"""


# ───────────────────────────── run ─────────────────────────────

OG_RE = re.compile(r'(content="https://chavobutassi\.github\.io/permian-analytics/og\.png)(\?v=[0-9a-f]+)?"')


def _archive(reports_dir: Path) -> list[dict]:
    out = []
    for f in sorted(reports_dir.glob("*-W*.json"), reverse=True):
        r = json.loads(f.read_text(encoding="utf-8"))
        out.append({"id": r["id"], "published": r["published_at"], "period": r["period"],
                    "triggered": r["alert_counts"]["triggered"], "gaps": len(r["gaps"]),
                    "title": f"Permian Weekly Energy Report — {r['week_label']} (EIA data through {r['period_label']})",
                    "summary": r.get("summary", ""), "png_bytes": r.get("png_bytes", 0)})
    return out


def _log(entry: dict) -> None:
    lines = LOG.read_text(encoding="utf-8").splitlines() if LOG.exists() else []
    lines.append(json.dumps(entry, ensure_ascii=False, sort_keys=True))
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text("\n".join(lines[-LOG_KEEP:]) + "\n", encoding="utf-8")


def _atomic(dest: Path, data: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, dest)


def run(today: dt.date, force: bool = False, now: Optional[dt.datetime] = None) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    entry = {"at": now.isoformat(), "week": week_of(today)[0]}
    try:
        inp = load_inputs()
        existing = _archive(REPORTS)
        prev_full = None
        week = week_of(today)[0]
        prior = [a for a in existing if a["id"] != week]
        if prior:
            prev_full = json.loads((REPORTS / f"{prior[0]['id']}.json").read_text(encoding="utf-8"))
        rep = build(today, inp, prev_full)
        latest = json.loads((REPORTS / f"{existing[0]['id']}.json").read_text(encoding="utf-8")) if existing else None
        entry.update({"inputs_key": rep["inputs_key"], "data_version": rep["versions"]["permian"], "period": rep["period"],
                      "gaps": len(rep["gaps"]), "alerts_triggered": rep["alert_counts"]["triggered"]})
        if latest and latest.get("inputs_key") == rep["inputs_key"] and not force:
            entry.update({"outcome": "no_new_data", "reason": f"inputs unchanged since report {latest['id']}"})
            log.info("No new data since %s: no report published", latest["id"])
            if os.environ.get("GITHUB_STEP_SUMMARY"):
                with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                    f.write(f"\n## Weekly Energy Report\n\nNo new data since report {latest['id']}: nothing published.\n")
            _log(entry)
            return entry
        same = REPORTS / f"{week}.json"
        old = json.loads(same.read_text(encoding="utf-8")) if same.exists() else None
        rep["published_at"] = old["published_at"] if old else now.isoformat()
        rep["updated_at"] = now.isoformat() if old else None
        rep["summary"] = summary_text(rep)
        out: dict[Path, bytes] = {}
        png = report_images.weekly_card(rep)
        rep["png_bytes"] = len(png)
        out[REPORTS / f"{week}.png"] = png
        out[DOCS / "og.png"] = report_images.og_image(rep)
        public = {k: v for k, v in rep.items() if k not in ("card_tiles", "trends", "og_line")}
        out[REPORTS / f"{week}.json"] = (json.dumps(public, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        archive = [a for a in existing if a["id"] != week]
        archive.insert(0, {"id": week, "published": rep["published_at"], "period": rep["period"],
                           "triggered": rep["alert_counts"]["triggered"], "gaps": len(rep["gaps"]),
                           "title": f"Permian Weekly Energy Report — {rep['week_label']} (EIA data through {rep['period_label']})",
                           "summary": rep["summary"], "png_bytes": rep["png_bytes"]})
        archive.sort(key=lambda a: a["id"], reverse=True)
        if archive[0]["id"] == week:
            out[DOCS / "report.html"] = render_html(rep, "", f"{BASE_URL}reports/{week}.html", archive).encode("utf-8")
        out[REPORTS / f"{week}.html"] = render_html(rep, "../", f"{BASE_URL}reports/{week}.html", archive).encode("utf-8")
        out[REPORTS / "index.html"] = render_archive(archive).encode("utf-8")
        out[REPORTS / "feed.xml"] = render_feed(archive).encode("utf-8")
        d = DRAFTS / week
        out[d / "report.md"] = report_md(rep).encode("utf-8")
        out[d / "linkedin_es.txt"] = linkedin(rep, es=True).encode("utf-8")
        out[d / "linkedin_en.txt"] = linkedin(rep, es=False).encode("utf-8")
        out[d / "REVIEW.md"] = review_md(rep).encode("utf-8")
        ver = rep["versions"]["permian"] or "0"
        for page in sorted(DOCS.glob("*.html")):
            if page.name == "report.html":
                continue
            txt = page.read_text(encoding="utf-8")
            new = OG_RE.sub(lambda m: f'{m.group(1)}?v={ver}"', txt)
            if new != txt:
                out[page] = new.encode("utf-8")
        for dest, data in out.items():
            _atomic(dest, data)
        entry.update({"outcome": "published" if not old else "updated", "reason": "inputs changed" if not force else "forced",
                      "report": week, "files": sorted(str(p) for p in out)})
        log.info("Report %s %s (%d gaps, %d alerts triggered)", week, entry["outcome"], len(rep["gaps"]),
                 rep["alert_counts"]["triggered"])
        _summary(rep, entry)
    except Exception as e:  # logged with the reason; previous outputs stay untouched
        entry.update({"outcome": "failed", "reason": f"{type(e).__name__}: {e}",
                      "trace": traceback.format_exc(limit=3)[-1500:]})
        log.error("Weekly report failed: %s", entry["reason"])
        _log(entry)
        raise
    _log(entry)
    return entry


def _summary(rep: dict, entry: dict) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    d = DRAFTS / rep["id"]
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"\n## Weekly Energy Report {rep['id']} ({entry['outcome']})\n\n{rep['summary']}\n\n"
                f"Drafts for review (not posted): `{d}/`\n\n<details><summary>LinkedIn (ES)</summary>\n\n```\n"
                f"{linkedin(rep, True)}```\n</details>\n\n<details><summary>LinkedIn (EN)</summary>\n\n```\n"
                f"{linkedin(rep, False)}```\n</details>\n")


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description="Weekly Energy Report")
    ap.add_argument("--force", action="store_true", help="publish even if the inputs did not change")
    ap.add_argument("--date", help="run date (YYYY-MM-DD); default: today (UTC)")
    a = ap.parse_args(argv)
    today = dt.date.fromisoformat(a.date) if a.date else dt.datetime.now(dt.timezone.utc).date()
    force = a.force or os.environ.get("REPORT_FORCE") == "1"
    try:
        run(today, force)
    except Exception:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
