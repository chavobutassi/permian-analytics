"""
Permian Basin Analytics — reporte del pipeline
==============================================
Resume en Markdown el estado de los datos: último intento y última publicación,
qué meses son actual / estimate / forecast, controles de calidad, linaje por serie
e historial de corridas. El workflow lo agrega al resumen del job
($GITHUB_STEP_SUMMARY); localmente se imprime en la consola.

Uso:
    python pipeline_report.py            # imprime
    python pipeline_report.py >> "$GITHUB_STEP_SUMMARY"
"""
from __future__ import annotations

import json
from pathlib import Path

P = Path("data/processed")


def _json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def report() -> str:
    md, lu = _json(P / "_metadata.json"), _json(P / "last_update.json")
    runs = []
    if (P / "run_log.jsonl").exists():
        runs = [json.loads(x) for x in (P / "run_log.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    out = ["## Permian data pipeline", ""]
    icon = {"published": "✅", "kept_previous": "⏸️", "failed": "⛔"}.get(lu.get("last_attempt_outcome"), "•")
    out += [f"| | |", "|---|---|",
            f"| Last attempt | {icon} {lu.get('last_attempt', '—')} — {lu.get('last_attempt_outcome', '—')}: {lu.get('last_attempt_reason', '—')} |",
            f"| Last successful publication | {lu.get('last_success') or md.get('generado_en', '—')} |",
            f"| Latest actual month | {md.get('ultimo_mes_real', '—')} |",
            f"| Data version | `{md.get('data_fingerprint', '—')}` · code `{md.get('code_version', '—')}` |", ""]
    est = md.get("estado_datos") or {}
    if est:
        out += ["### Data status", "", "| Status | From | To | Months |", "|---|---|---|---|"]
        for k in ("actual", "estimate", "forecast"):
            r = est.get(k) or {}
            out.append(f"| {k} | {r.get('from', '—')} | {r.get('to', '—')} | {r.get('months', 0)} |")
        out += ["", f"_{est.get('convencion', '')}_", ""]
    ch = md.get("controles") or []
    if ch:
        sym = {"pass": "✅", "warn": "⚠️", "fail": "⛔"}
        out += ["### Quality checks", "", "| | Check | Detail |", "|---|---|---|"]
        out += [f"| {sym.get(c['estado'], c['estado'])} | {c['nombre']} | {c['detalle']} |" for c in ch]
        out.append("")
    lin = [x for x in md.get("linaje", []) if x.get("eia_series")]
    if lin:
        out += ["### Lineage", "", "| Column | EIA series | Unit (EIA) | Rows | Range | Source | Attempts |",
                "|---|---|---|---|---|---|---|"]
        out += [f"| {x['column']} | {x['eia_series']} | {x.get('unit_reported') or '—'} | {x.get('rows')} | "
                f"{x.get('period_min')}…{x.get('period_max')} | {x.get('source')} | {x.get('attempts') or '—'} |" for x in lin]
        out.append("")
    if runs:
        out += ["### Recent runs", "", "| Finished | Trigger | Outcome | Reason |", "|---|---|---|---|"]
        out += [f"| {r.get('finished_at')} | {r.get('trigger')} | {r.get('outcome')} | {r.get('reason')} |" for r in runs[-8:][::-1]]
        out.append("")
    out += _international()
    out += _basins()
    out += _environment()
    out += _wells()
    return "\n".join(out)


def _international() -> list[str]:
    """Permian vs Vaca Muerta comparison (international.py)."""
    it = _json(P / "international.json")
    if not it:
        return []
    la = it.get("last_attempt") or {}
    icon = {"published": "✅", "kept_previous": "⏸️", "failed": "⛔"}.get(la.get("outcome"), "•")
    src = it.get("vm_source") or {}
    b = it.get("basins") or {}
    out = ["## International comparison (Permian vs Vaca Muerta)", "", "| | |", "|---|---|",
           f"| Last attempt | {icon} {la.get('at', '—')} — {la.get('outcome', '—')}: {la.get('reason', '—')} |",
           f"| Built | {it.get('generated_at', '—')} |",
           f"| Latest months | Permian {b.get('permian', {}).get('latest', '—')} · Vaca Muerta {b.get('vaca_muerta', {}).get('latest', '—')} |",
           f"| Vaca Muerta source | {src.get('origin', '—')} · pipeline run {src.get('pipeline_run_utc', '—')} |",
           f"| Data versions | `{(it.get('fingerprints') or {}).get('permian', '—')}` / `{(it.get('fingerprints') or {}).get('vaca_muerta', '—')}` |", ""]
    sym = {"pass": "✅", "warn": "⚠️", "fail": "⛔"}
    out += ["| | Vaca Muerta input check | Detail |", "|---|---|---|"]
    out += [f"| {sym.get(c['status'], c['status'])} | {c['check']} | {c['detail']} |" for c in it.get("checks") or []]
    return out + [""]


def _basins() -> list[str]:
    """Multi-basin module (basins.py)."""
    bs = _json(P / "basins.json")
    if not bs:
        return []
    la = bs.get("last_attempt") or {}
    icon = {"published": "✅", "kept_previous": "⏸️", "failed": "⛔"}.get(la.get("outcome"), "•")
    src = bs.get("source") or {}
    out = ["## Multi-basin analytics (U.S. shale basins)", "", "| | |", "|---|---|",
           f"| Last attempt | {icon} {la.get('at', '—')} — {la.get('outcome', '—')}: {la.get('reason', '—')} |",
           f"| Built | {bs.get('generated_at', '—')} |",
           f"| Common latest month | {bs.get('ranking_month', '—')} ({bs.get('ranking_status', '—')}) |",
           f"| Source | {src.get('origin', '—')} · {src.get('series', '—')} series · release {src.get('release_updated') or '—'}"
           + (f" · API error: {src['api_error']}" if src.get("api_error") else "") + " |",
           f"| Data version | `{(bs.get('fingerprints') or {}).get('basins', '—')}` |", ""]
    sym = {"pass": "✅", "warn": "⚠️", "fail": "⛔"}
    out += ["| | Input check | Detail |", "|---|---|---|"]
    out += [f"| {sym.get(c['status'], c['status'])} | {c['check']} | {c['detail']} |" for c in bs.get("checks") or []]
    return out + [""]


def _environment() -> list[str]:
    """Environmental module (environment.py): one row per source component."""
    env = _json(P / "environment.json")
    if not env:
        return []
    icon = {"published": "✅", "kept_previous": "⏸️", "failed": "⛔"}
    la = env.get("last_attempt") or {}
    latest = {"seismicity": (env.get("seismicity") or {}).get("as_of"), "flaring": (env.get("flaring") or {}).get("latest_year"),
              "methane": (env.get("methane") or {}).get("latest_year"), "injection": None}
    out = ["## Environmental intelligence (seismicity, flaring, methane)", "",
           f"Built {env.get('generated_at', '—')} · last attempt {la.get('at', '—')}", "",
           "| Component | Outcome | Latest period | Version | Reason |", "|---|---|---|---|---|"]
    for k, c in (env.get("components") or {}).items():
        out.append(f"| {k} | {icon.get(c.get('outcome'), '•')} {c.get('outcome')} | {latest.get(k) or '—'} | "
                   f"`{(env.get('fingerprints') or {}).get(k, '—')}` | {c.get('reason') or '—'} |")
    sym = {"pass": "✅", "warn": "⚠️", "fail": "⛔"}
    out += ["", "| | Input check | Detail |", "|---|---|---|"]
    out += [f"| {sym.get(c['status'], c['status'])} | {k}: {c['check']} | {c['detail']} |"
            for k, cs in (env.get("checks") or {}).items() for c in cs]
    al = [a for a in env.get("alerts") or [] if a["level"] in ("alert", "watch")]
    if al:
        out += ["", "| Alert | Level | Evidence |", "|---|---|---|"]
        out += [f"| {a['title']} | {a['level']} | {a['evidence']} |" for a in al]
    return out + [""]


def _wells() -> list[str]:
    """Well-level production module (well_analytics.py): one row per state, plus the decline-curve validation."""
    w = _json(P / "well_analytics.json")
    if not w:
        return []
    icon = {"published": "✅", "kept_previous": "⏸️", "failed": "⛔"}
    la = w.get("last_attempt") or {}
    log_lines = (P / "well_analytics_log.jsonl").read_text(encoding="utf-8").splitlines() if (P / "well_analytics_log.jsonl").exists() else []
    last = json.loads(log_lines[-1]) if log_lines else {}
    out = ["## Well-level production analytics (New Mexico OCD, Texas RRC)", "",
           f"Built {w.get('generated_at', '—')} · last build attempt {la.get('at', '—')} · last run: {last.get('outcome', '—')}"
           + (f" ({last.get('reason')})" if last.get("reason") else ""), "",
           "| State | Outcome | Data to | Source version | Analysed | Reason |", "|---|---|---|---|---|---|"]
    for k, c in (w.get("components") or {}).items():
        b = w.get(k) or {}
        out.append(f"| {b.get('name', k)} | {icon.get(c.get('outcome'), '•')} {c.get('outcome')} | {b.get('cutoff', '—')} | "
                   f"{b.get('version', '—')} | {b.get('analysed', '—')} | {c.get('reason') or '—'} |")
    sym = {"pass": "✅", "warn": "⚠️", "fail": "⛔"}
    out += ["", "| | Input check | Detail |", "|---|---|---|"]
    out += [f"| {sym.get(c['status'], c['status'])} | {k}: {c['check']} | {c['detail']} |"
            for k in ("new_mexico", "texas") for c in (w.get(k) or {}).get("checks", [])]
    out += ["", "| State | Model | Wells | Median holdout error % | Within ±20% |", "|---|---|---|---|---|"]
    out += [f"| {v['state']} | {v['model']} | {v['wells']} | {v['median_error_pct']} | {v['share_within_pct']}% |" for v in w.get("validation") or []]
    return out + [""]


if __name__ == "__main__":
    print(report())
