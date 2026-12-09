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
    return "\n".join(out)


if __name__ == "__main__":
    print(report())
