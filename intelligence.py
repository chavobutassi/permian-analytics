"""
Permian Basin Analytics — Energy Intelligence
=============================================
Lee el tablero procesado (data/processed/permian.csv) y genera, sin intervención
manual, tres bloques de lectura más un panel de alertas:

    WHAT THE DATA SHOWS   hechos: niveles, cambios m/m y a/a, rachas, extremos
                          históricos y movimientos inusuales.
    WHAT IT COULD MEAN    implicancias aritméticas (identidades entre series),
                          asociaciones estadísticas (rotuladas como tales) y
                          lecturas alternativas que los propios datos permiten
                          contrastar. Nunca una causa que el dato no muestra.
    WHAT TO WATCH         reglas con umbral configurable (intelligence_config.json)
                          disparadas o cerca de dispararse, con su tasa histórica,
                          y revisiones de la EIA desde la versión anterior de los datos.

Reglas de diseño
----------------
* Solo meses reales (hasta el último mes con rigs). Los meses de pronóstico de la
  EIA no entran en ningún cálculo: el módulo no pronostica nada.
* Cada afirmación lleva su evidencia: indicador, serie EIA, período, valor,
  período de referencia y resultado.
* Correlación ≠ causa: las asociaciones se reportan con r, n, rezago y advertencia.
* Se regenera cuando cambian los datos: export_web.py lo llama en cada refresco y
  el resultado lleva la huella (hash) de los datos con que se construyó.

Uso:
    python intelligence.py            # escribe docs/intelligence.js y data/processed/intelligence.json
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import pandas as pd

SRC = Path("data/processed/permian.csv")
META = Path("data/processed/_metadata.json")
CONFIG = Path("intelligence_config.json")
OUT_JSON = Path("data/processed/intelligence.json")
OUT_JS = Path("docs/intelligence.js")

MODULE_VERSION = "1.0"

# Columnas crudas que entran en la huella y en el registro de revisiones.
RAW_COLS = ["crude_oil_prod", "us_crude_prod", "shale_gas_prod", "active_rigs",
            "new_wells_drilled", "new_wells_completed", "wells_drilled_per_rig", "ducs",
            "newwell_oil_prod", "newwell_oil_per_rig", "existing_oil_change", "net_oil_change", "wti"]
# Series de "cambio" (k bbl/d) en las que la revisión se mide en valor absoluto.
CHANGE_COLS = {"newwell_oil_prod", "existing_oil_change", "net_oil_change"}

TOPICS = {
    "production": "Production",
    "drilling": "Drilling activity",
    "productivity": "Productivity",
    "decline": "Base decline",
    "duc": "DUC inventory",
    "price": "WTI price",
    "data": "Data",
}

GUARDRAILS = [
    "Only actual months are analysed; EIA forecast months are excluded from every calculation.",
    "This module produces no forecasts of its own.",
    "Correlations are reported as associations with r, n and lag; they are not evidence of cause.",
    "Interpretations are limited to arithmetic identities between series and readings the data itself can test; the data does not record why operators act.",
    "Thresholds are working levels set in intelligence_config.json, not industry standards.",
    "Recent actual months are EIA estimates and can be revised.",
]


# --------------------------------------------------------------------------- #
# Indicadores
# --------------------------------------------------------------------------- #
def _col(c: str) -> Callable[[pd.DataFrame], pd.Series]:
    return lambda d: d[c].astype(float)


def _safe_div(a: pd.Series, b: pd.Series) -> pd.Series:
    return a / b.where(b != 0)


def build_metrics(breakeven: float) -> dict:
    """Registro de indicadores. `change` define cómo se mide el cambio (pct o abs)."""
    return {
        "crude": dict(topic="production", label="Crude oil production", unit="M bbl/d", dec=2, change="pct",
                      series="crude_oil_prod", formula="crude_oil_prod (EIA COPRPM)", fn=_col("crude_oil_prod")),
        "share_us": dict(topic="production", label="Share of U.S. crude", unit="%", dec=1, change="abs",
                         series="crude_oil_prod / us_crude_prod", formula="crude_oil_prod ÷ us_crude_prod · 100",
                         fn=lambda d: _safe_div(d["crude_oil_prod"], d["us_crude_prod"]) * 100),
        "gas": dict(topic="production", label="Shale gas production", unit="Bcf/d", dec=1, change="pct",
                    series="shale_gas_prod", formula="shale_gas_prod (EIA SNGPRPM)", fn=_col("shale_gas_prod")),
        "rigs": dict(topic="drilling", label="Active rigs", unit="rigs", dec=0, change="pct",
                     series="active_rigs", formula="active_rigs (EIA RIGSPM)", fn=_col("active_rigs")),
        "drilled": dict(topic="drilling", label="Wells drilled", unit="wells/mo", dec=0, change="pct",
                        series="new_wells_drilled", formula="new_wells_drilled", fn=_col("new_wells_drilled")),
        "completed": dict(topic="drilling", label="Wells completed", unit="wells/mo", dec=0, change="pct",
                          series="new_wells_completed", formula="new_wells_completed", fn=_col("new_wells_completed")),
        "out_per_rig": dict(topic="productivity", label="Output per rig", unit="k bbl/d per rig", dec=1, change="pct",
                            series="crude_oil_prod / active_rigs", formula="crude_oil_prod · 1000 ÷ active_rigs (ratio of totals)",
                            fn=lambda d: _safe_div(d["crude_oil_prod"] * 1000, d["active_rigs"])),
        "newwell_per_rig": dict(topic="productivity", label="New-well oil per rig", unit="k bbl/d per rig", dec=2, change="pct",
                                series="newwell_oil_per_rig", formula="newwell_oil_per_rig (EIA)", fn=_col("newwell_oil_per_rig")),
        "wells_per_rig": dict(topic="productivity", label="Wells drilled per rig", unit="wells/rig/mo", dec=2, change="pct",
                              series="wells_drilled_per_rig", formula="wells_drilled_per_rig (EIA)", fn=_col("wells_drilled_per_rig")),
        "newwell_add": dict(topic="decline", label="New-well oil additions", unit="k bbl/d", dec=0, change="pct",
                            series="newwell_oil_prod", formula="newwell_oil_prod (EIA CONWPM)", fn=_col("newwell_oil_prod")),
        "base_decline": dict(topic="decline", label="Base decline", unit="k bbl/d", dec=0, change="pct",
                             series="existing_oil_change", formula="−existing_oil_change (EIA COEOPPM), shown as a positive loss",
                             fn=lambda d: -d["existing_oil_change"].astype(float)),
        "decline_rate": dict(topic="decline", label="Base decline rate", unit="% of output / mo", dec=2, change="abs",
                             series="existing_oil_change / crude_oil_prod",
                             formula="−existing_oil_change ÷ (crude_oil_prod · 1000) · 100",
                             fn=lambda d: _safe_div(-d["existing_oil_change"], d["crude_oil_prod"] * 1000) * 100),
        "net_change": dict(topic="decline", label="Net oil change", unit="k bbl/d", dec=0, change="abs",
                           series="net_oil_change", formula="newwell_oil_prod + existing_oil_change", fn=_col("net_oil_change")),
        "net_to_decline": dict(topic="decline", label="Net change as % of base decline", unit="%", dec=1, change="abs",
                               series="net_oil_change / existing_oil_change",
                               formula="net_oil_change ÷ −existing_oil_change · 100",
                               fn=lambda d: _safe_div(d["net_oil_change"], -d["existing_oil_change"]) * 100),
        "ducs": dict(topic="duc", label="DUC inventory", unit="wells", dec=0, change="pct",
                     series="ducs", formula="ducs (EIA DUCSPM)", fn=_col("ducs")),
        "duc_cover": dict(topic="duc", label="DUC cover", unit="months", dec=1, change="abs",
                          series="ducs / new_wells_completed", formula="ducs ÷ new_wells_completed",
                          fn=lambda d: _safe_div(d["ducs"], d["new_wells_completed"])),
        "wti": dict(topic="price", label="WTI spot", unit="$/bbl", dec=2, change="pct",
                    series="wti", formula="wti (EIA WTIPUUS)", fn=_col("wti")),
        "wti_margin": dict(topic="price", label="WTI margin vs. breakeven", unit="$/bbl", dec=1, change="abs",
                           series="wti − breakeven", formula=f"wti − {breakeven:g} (survey breakeven)",
                           fn=lambda d: d["wti"].astype(float) - breakeven),
    }


# --------------------------------------------------------------------------- #
# Estadísticos por indicador (vectorizados: sirven para el último mes y para
# las tasas históricas de cada alerta)
# --------------------------------------------------------------------------- #
def _streak(s: pd.Series) -> pd.Series:
    """+n: n subas mensuales seguidas que terminan en t; −n: n bajas; 0: sin cambio o sin dato."""
    out, cur = [], 0
    for d in s.diff():
        if pd.isna(d) or d == 0:
            cur = 0
        elif d > 0:
            cur = cur + 1 if cur > 0 else 1
        else:
            cur = cur - 1 if cur < 0 else -1
        out.append(cur)
    return pd.Series(out, index=s.index, dtype=float).where(s.notna())


def _expanding_pctile(s: pd.Series) -> pd.Series:
    """Percentil del valor en t entre todos los valores reales hasta t (sin mirar el futuro)."""
    vals, out = s.to_numpy(dtype=float), []
    for i, v in enumerate(vals):
        if np.isnan(v):
            out.append(np.nan)
            continue
        past = vals[: i + 1]
        past = past[~np.isnan(past)]
        out.append(float((past <= v).mean() * 100))
    return pd.Series(out, index=s.index)


def series_stats(s: pd.Series, change: str, window: int) -> pd.DataFrame:
    """Tabla de estadísticos para una serie mensual continua (índice = Timestamps de mes)."""
    prev1, prev12 = s.shift(1), s.shift(12)
    st = pd.DataFrame({"value": s})
    st["prev1"], st["prev12"] = prev1, prev12
    st["mom_abs"], st["yoy_abs"] = s - prev1, s - prev12
    st["mom_pct"] = (s / prev1.where(prev1 != 0) - 1) * 100
    st["yoy_pct"] = (s / prev12.where(prev12 != 0) - 1) * 100
    a3 = s.rolling(3).mean()
    st["avg3"], st["avg3_prior"] = a3, a3.shift(3)
    st["avg3_pct"] = (a3 / a3.shift(3).where(a3.shift(3) != 0) - 1) * 100
    st["streak"] = _streak(s)
    st["pctile"] = _expanding_pctile(s)
    chg = st["mom_pct"] if change == "pct" else st["mom_abs"]
    base = chg.shift(1).rolling(window, min_periods=max(12, window // 2))
    st["z_mom"] = (chg - base.mean()) / base.std().where(base.std() > 0)
    return st


def extreme_since(s: pd.Series) -> Optional[dict]:
    """Para el último valor: 'máximo desde' o 'mínimo desde' (la dirección según su percentil)."""
    s = s.dropna()
    if len(s) < 2:
        return None
    v, past = s.iloc[-1], s.iloc[:-1]
    high = (past <= v).mean() >= 0.5
    hit = past[past >= v] if high else past[past <= v]
    first = s.index[0]
    if hit.empty:
        return {"kind": "high" if high else "low", "record": True, "since": None,
                "months": len(past), "history_from": first.strftime("%Y-%m")}
    j = hit.index[-1]
    months = (s.index[-1].year - j.year) * 12 + s.index[-1].month - j.month
    return {"kind": "high" if high else "low", "record": False, "since": j.strftime("%Y-%m"),
            "months": int(months), "history_from": first.strftime("%Y-%m")}


# --------------------------------------------------------------------------- #
# Utilidades de formato y evidencia
# --------------------------------------------------------------------------- #
def _f(v) -> Optional[float]:
    if v is None:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) or math.isinf(v) else v


def num(v, d=1) -> str:
    v = _f(v)
    return "—" if v is None else f"{v:,.{d}f}"


def sg(v, d=1) -> str:
    v = _f(v)
    if v is None:
        return "—"
    if round(v, d) == 0:
        return f"{0:.{d}f}"
    return ("+" if v > 0 else "−") + f"{abs(v):,.{d}f}"


def ym(ts) -> Optional[str]:
    return None if ts is None or pd.isna(ts) else pd.Timestamp(ts).strftime("%Y-%m")


def plural(n: int, w: str) -> str:
    return f"{n} {w}" + ("" if n == 1 else "s")


class Ctx:
    """Estado compartido de una corrida: datos, indicadores, estadísticos y configuración."""

    def __init__(self, df: pd.DataFrame, cfg: dict):
        self.cfg = cfg
        self.rel = cfg["relevance"]
        be = cfg["breakeven"]["value"]
        self.metrics = build_metrics(be)
        d = df.copy()
        d["period"] = pd.to_datetime(d["period"])
        d = d.sort_values("period").drop_duplicates("period").set_index("period")
        d = d.reindex(pd.date_range(d.index.min(), d.index.max(), freq="MS"))
        if "active_rigs" not in d or d["active_rigs"].notna().sum() == 0:
            raise ValueError("No actual months: active_rigs is empty.")
        self.last_actual = d.index[d["active_rigs"].notna()].max()
        later = d.index[d.index > self.last_actual]
        self.forecast_from = later.min() if len(later) else None
        since = pd.Timestamp(cfg["history"]["since"] + "-01")
        self.actual = d.loc[(d.index >= since) & (d.index <= self.last_actual)]
        win = int(cfg["history"]["zscore_window_months"])
        self.stats: dict[str, pd.DataFrame] = {}
        self.series: dict[str, pd.Series] = {}
        for k, m in self.metrics.items():
            try:
                s = m["fn"](self.actual).astype(float)
            except KeyError:
                continue
            s = s.replace([np.inf, -np.inf], np.nan)
            self.series[k] = s
            self.stats[k] = series_stats(s, m["change"], win)
        self.L = self.actual.index[-1]
        self.month = ym(self.L)

    # acceso rápido al último mes
    def v(self, k: str, stat: str = "value") -> Optional[float]:
        st = self.stats.get(k)
        return None if st is None else _f(st[stat].iloc[-1])

    def has(self, *keys: str) -> bool:
        return all(self.v(k) is not None for k in keys)

    def ev(self, k: str, stat: str = "value") -> dict:
        """Evidencia trazable: indicador, serie, período, valor, referencia y resultado."""
        m, st = self.metrics[k], self.stats[k]
        e = {"metric": k, "label": m["label"], "series": m["series"], "unit": m["unit"],
             "stat": stat, "period": self.month, "value": _r(st["value"].iloc[-1])}
        ref = {"mom_pct": 1, "mom_abs": 1, "yoy_pct": 12, "yoy_abs": 12}.get(stat)
        if ref:
            e["ref_period"] = ym(self.L - pd.DateOffset(months=ref))
            e["ref_value"] = _r(st["prev1" if ref == 1 else "prev12"].iloc[-1])
            e["result"] = _r(st[stat].iloc[-1])
            e["result_unit"] = "%" if stat.endswith("pct") else ("pts" if m["unit"] == "%" else m["unit"])
        elif stat == "avg3_pct":
            e["ref_period"] = f"{ym(self.L - pd.DateOffset(months=5))}…{ym(self.L - pd.DateOffset(months=3))}"
            e["period"] = f"{ym(self.L - pd.DateOffset(months=2))}…{self.month}"
            e["value"], e["ref_value"] = _r(st["avg3"].iloc[-1]), _r(st["avg3_prior"].iloc[-1])
            e["result"], e["result_unit"] = _r(st[stat].iloc[-1]), "%"
        elif stat in ("pctile", "z_mom", "streak"):
            e["result"] = _r(st[stat].iloc[-1])
            e["result_unit"] = {"pctile": "percentile", "z_mom": "z", "streak": "months"}[stat]
            if stat == "pctile":
                e["ref_period"] = f"{ym(self.actual.index[0])}…{self.month}"
            if stat == "z_mom":
                w = self.cfg["history"]["zscore_window_months"]
                e["ref_period"] = f"{ym(self.L - pd.DateOffset(months=w))}…{ym(self.L - pd.DateOffset(months=1))}"
        return e


def _r(v, d=4):
    v = _f(v)
    return None if v is None else round(v, d)


def item(topic: str, text: str, evidence: list, **kw) -> dict:
    out = {"topic": topic, "topic_label": TOPICS[topic], "text": text, "evidence": evidence}
    out.update(kw)
    return out


# --------------------------------------------------------------------------- #
# WHAT THE DATA SHOWS
# --------------------------------------------------------------------------- #
def _extreme_phrase(c: Ctx, k: str) -> Optional[str]:
    ex = extreme_since(c.series[k])
    if not ex:
        return None
    if ex["record"]:
        return f"{'highest' if ex['kind'] == 'high' else 'lowest'} actual month since the series starts ({ex['history_from']})"
    if ex["months"] >= c.rel["extreme_min_months"]:
        return f"{'highest' if ex['kind'] == 'high' else 'lowest'} since {ex['since']} ({ex['months']} months)"
    return None


def _streak_phrase(c: Ctx, k: str, up="up", down="down") -> Optional[str]:
    s = c.v(k, "streak")
    if s is None or abs(s) < c.rel["streak_min_months"]:
        return None
    return f"{up if s > 0 else down} {int(abs(s))} months in a row"


def _notables(c: Ctx, topic: str, keys: list[str]) -> list[dict]:
    """Movimientos relevantes por indicador: extremos históricos, rachas y cambios inusuales."""
    out = []
    for k in keys:
        if k not in c.stats or c.v(k) is None:
            continue
        m = c.metrics[k]
        ex = _extreme_phrase(c, k)
        if ex:
            out.append(item(topic, f"<b>{m['label']}</b> at {num(c.v(k), m['dec'])} {m['unit']} is the {ex}.",
                            [c.ev(k), c.ev(k, "pctile")], kind="extreme", salience=2))
        z = c.v(k, "z_mom")
        if z is not None and abs(z) >= c.rel["z_unusual"]:
            stat = "mom_pct" if m["change"] == "pct" else "mom_abs"
            chg = f"{sg(c.v(k, stat), 1)}%" if stat == "mom_pct" else f"{sg(c.v(k, stat), m['dec'])} {m['unit']}"
            w = c.cfg["history"]["zscore_window_months"]
            out.append(item(topic, f"<b>{m['label']}</b> moved {chg} m/m, an unusual move against the previous "
                                   f"{w} monthly changes (z = {sg(z, 1)}).",
                            [c.ev(k, stat), c.ev(k, "z_mom")], kind="unusual", salience=3))
    return out


def shows(c: Ctx) -> list[dict]:
    S = []
    # Producción
    if c.has("crude"):
        t = (f"<b>Crude {num(c.v('crude'), 2)} M bbl/d</b> in {c.month}: {sg(c.v('crude', 'mom_pct'))}% m/m, "
             f"{sg(c.v('crude', 'yoy_pct'))}% y/y; last 3 months {sg(c.v('crude', 'avg3_pct'))}% vs. the 3 before.")
        ev = [c.ev("crude", "mom_pct"), c.ev("crude", "yoy_pct"), c.ev("crude", "avg3_pct")]
        if c.has("share_us"):
            t += f" Share of U.S. crude {num(c.v('share_us'), 1)}% ({sg(c.v('share_us', 'yoy_abs'), 1)} pts y/y)."
            ev.append(c.ev("share_us", "yoy_abs"))
        S.append(item("production", t, ev, kind="headline", salience=1))
    if c.has("gas"):
        S.append(item("production", f"<b>Shale gas {num(c.v('gas'), 1)} Bcf/d</b>: {sg(c.v('gas', 'yoy_pct'))}% y/y "
                                    f"against crude {sg(c.v('crude', 'yoy_pct'))}% y/y.",
                      [c.ev("gas", "yoy_pct"), c.ev("crude", "yoy_pct")], kind="headline", salience=1))
    S += _notables(c, "production", ["crude", "gas", "share_us"])

    # Perforación
    if c.has("rigs"):
        t = (f"<b>Rigs {num(c.v('rigs'), 0)}</b>: {sg(c.v('rigs', 'mom_abs'), 1)} m/m, {sg(c.v('rigs', 'yoy_pct'))}% y/y")
        st = _streak_phrase(c, "rigs")
        t += f"; {st}." if st else "."
        ev = [c.ev("rigs", "mom_abs"), c.ev("rigs", "yoy_pct"), c.ev("rigs", "streak")]
        if c.has("drilled", "completed"):
            t += (f" Wells drilled {num(c.v('drilled'), 0)}/mo ({sg(c.v('drilled', 'yoy_pct'))}% y/y), "
                  f"completed {num(c.v('completed'), 0)}/mo ({sg(c.v('completed', 'yoy_pct'))}% y/y).")
            ev += [c.ev("drilled", "yoy_pct"), c.ev("completed", "yoy_pct")]
        S.append(item("drilling", t, ev, kind="headline", salience=1))
    S += _notables(c, "drilling", ["rigs", "drilled", "completed"])

    # Productividad
    if c.has("out_per_rig"):
        t = f"<b>Output per rig {num(c.v('out_per_rig'), 1)} k bbl/d</b>: {sg(c.v('out_per_rig', 'yoy_pct'))}% y/y."
        ev = [c.ev("out_per_rig", "yoy_pct")]
        if c.has("newwell_per_rig"):
            t += f" New-well oil per rig {num(c.v('newwell_per_rig'), 2)} k bbl/d ({sg(c.v('newwell_per_rig', 'yoy_pct'))}% y/y)."
            ev.append(c.ev("newwell_per_rig", "yoy_pct"))
        if c.has("wells_per_rig"):
            t += f" Wells drilled per rig {num(c.v('wells_per_rig'), 2)}/mo ({sg(c.v('wells_per_rig', 'yoy_pct'))}% y/y)."
            ev.append(c.ev("wells_per_rig", "yoy_pct"))
        S.append(item("productivity", t, ev, kind="headline", salience=1))
    S += _notables(c, "productivity", ["out_per_rig", "newwell_per_rig", "wells_per_rig"])

    # Declinación
    if c.has("newwell_add", "base_decline", "net_change"):
        t = (f"<b>New wells add {num(c.v('newwell_add'), 0)} k bbl/d</b> against a base decline of "
             f"{num(c.v('base_decline'), 0)} k bbl/d; net {sg(c.v('net_change'), 0)} k bbl/d "
             f"({sg(c.v('net_change', 'yoy_abs'), 0)} vs. a year earlier).")
        ev = [c.ev("newwell_add"), c.ev("base_decline"), c.ev("net_change", "yoy_abs")]
        if c.has("decline_rate"):
            t += (f" The base loses {num(c.v('decline_rate'), 2)}% of output per month "
                  f"({sg(c.v('decline_rate', 'yoy_abs'), 2)} pts y/y).")
            ev.append(c.ev("decline_rate", "yoy_abs"))
        S.append(item("decline", t, ev, kind="headline", salience=1))
        # cambio de signo del neto
        net = c.series["net_change"].dropna()
        sign = np.sign(net)
        if len(sign) > 1 and sign.iloc[-1] != 0:
            run = 0
            for x in sign.iloc[::-1]:
                if x == sign.iloc[-1]:
                    run += 1
                else:
                    break
            if run < len(sign) and run <= 6:
                S.append(item("decline", f"<b>Net oil change</b> has been {'positive' if sign.iloc[-1] > 0 else 'negative'} "
                                         f"for {plural(run, 'month')}, after {'negative' if sign.iloc[-1] > 0 else 'positive'} "
                                         f"readings through {ym(net.index[-run - 1])}.",
                              [c.ev("net_change")], kind="sign_change", salience=3))
    S += _notables(c, "decline", ["base_decline", "decline_rate", "net_change"])

    # DUC
    if c.has("ducs"):
        t = f"<b>DUC inventory {num(c.v('ducs'), 0)} wells</b>: {sg(c.v('ducs', 'mom_abs'), 0)} m/m, {sg(c.v('ducs', 'yoy_pct'))}% y/y"
        st = _streak_phrase(c, "ducs", "built", "drawn")
        t += f"; {st}." if st else "."
        ev = [c.ev("ducs", "mom_abs"), c.ev("ducs", "yoy_pct"), c.ev("ducs", "streak")]
        if c.has("duc_cover"):
            t += f" Cover {num(c.v('duc_cover'), 1)} months of completions ({sg(c.v('duc_cover', 'yoy_abs'), 1)} y/y)."
            ev.append(c.ev("duc_cover", "yoy_abs"))
        S.append(item("duc", t, ev, kind="headline", salience=1))
    S += _notables(c, "duc", ["ducs", "duc_cover"])

    # Precio
    if c.has("wti"):
        mg = c.v("wti_margin")
        be = c.cfg["breakeven"]
        t = (f"<b>WTI ${num(c.v('wti'), 2)}</b>: {sg(c.v('wti', 'mom_pct'))}% m/m, {sg(c.v('wti', 'yoy_pct'))}% y/y; "
             f"{'$' + num(mg, 0) + ' above' if mg >= 0 else '$' + num(-mg, 0) + ' below'} the ${be['value']:g} survey breakeven.")
        ev = [c.ev("wti", "mom_pct"), c.ev("wti", "yoy_pct"), c.ev("wti_margin")]
        S.append(item("price", t, ev, kind="headline", salience=1))
    S += _notables(c, "price", ["wti"])

    for i, s in enumerate(S):
        s["id"] = f"show-{i + 1}"
    return S


# --------------------------------------------------------------------------- #
# Asociaciones (rezagos)
# --------------------------------------------------------------------------- #
def lag_association(c: Ctx, lead: str, follow: str) -> Optional[dict]:
    a_cfg = c.cfg["association"]
    since = pd.Timestamp(a_cfg["since"] + "-01")
    if lead not in c.stats or follow not in c.stats:
        return None
    ya, yb = c.stats[lead]["yoy_pct"], c.stats[follow]["yoy_pct"]
    res = []
    for L in range(0, int(a_cfg["max_lag_months"]) + 1):
        pair = pd.DataFrame({"x": ya.shift(L), "y": yb}).loc[lambda d: d.index >= since].dropna()
        if len(pair) >= a_cfg["min_obs"] and pair["x"].std() > 0 and pair["y"].std() > 0:
            res.append({"lag": L, "r": float(pair["x"].corr(pair["y"])), "n": len(pair),
                        "from": ym(pair.index[0]), "to": ym(pair.index[-1])})
    if not res:
        return None
    best = max(res, key=lambda o: abs(o["r"]))
    near = [o["lag"] for o in res if abs(best["r"]) - abs(o["r"]) <= a_cfg["near_best_r"]]
    best = dict(best, lag_lo=min(near), lag_hi=max(near), significant=abs(best["r"]) >= a_cfg["min_abs_r"])
    return best


# --------------------------------------------------------------------------- #
# WHAT IT COULD MEAN
# --------------------------------------------------------------------------- #
def means(c: Ctx, assoc: dict) -> list[dict]:
    M = []
    gap = c.rel["yoy_gap_pp"]

    # 1) Producción vs. actividad — identidad: output/rig = crude / rigs
    if c.has("crude", "rigs", "out_per_rig"):
        yc, yr, yp = c.v("crude", "yoy_pct"), c.v("rigs", "yoy_pct"), c.v("out_per_rig", "yoy_pct")
        ev = [c.ev("crude", "yoy_pct"), c.ev("rigs", "yoy_pct"), c.ev("out_per_rig", "yoy_pct")]
        if yc is not None and yr is not None:
            if yc > yr + gap:
                t = (f"Over 12 months output ({sg(yc)}%) grew faster than the rig count ({sg(yr)}%), so output per rig rose "
                     f"{num(abs(yp), 1)}% by construction.")
            elif yr > yc + gap:
                t = (f"Over 12 months the rig count ({sg(yr)}%) grew faster than output ({sg(yc)}%), so output per rig fell "
                     f"{num(abs(yp), 1)}% by construction.")
            else:
                t = (f"Output ({sg(yc)}%) and rigs ({sg(yr)}%) moved within {gap:g} pts of each other over 12 months; "
                     f"output per rig changed {sg(yp)}%.")
            if c.has("newwell_per_rig", "base_decline"):
                t += (f" Output per rig divides the whole producing base by today's rigs, so it can move against new-well "
                      f"productivity: new-well oil per rig changed {sg(c.v('newwell_per_rig', 'yoy_pct'))}% y/y while the base "
                      f"decline those additions must offset changed {sg(c.v('base_decline', 'yoy_pct'))}% y/y.")
                ev += [c.ev("newwell_per_rig", "yoy_pct"), c.ev("base_decline", "yoy_pct")]
            M.append(item("productivity", t, ev, kind="arithmetic"))

    # 2) Asociación rigs → crudo (rezago)
    a = assoc.get("rigs→crude")
    if a and a["significant"]:
        near = (f"; lags of {a['lag_lo']}–{a['lag_hi']} months fit nearly as well" if a["lag_hi"] > a["lag_lo"] else "")
        M.append(item("drilling",
                      f"From {a['from']} to {a['to']}, year-on-year rig changes line up best with crude changes {a['lag']} months later "
                      f"(r = {a['r']:.2f}, n = {a['n']}{near}). That is consistent with the drill-then-complete sequence, but it is an "
                      f"association on overlapping 12-month windows, which inflate r; it does not show that rigs caused the output change.",
                      [c.ev("rigs", "yoy_pct"), c.ev("crude", "yoy_pct")], kind="association",
                      stat={"r": round(a["r"], 3), "n": a["n"], "lag": a["lag"], "from": a["from"], "to": a["to"]}))

    # 3) Sensibilidad del neto — identidad: net = new-well + base change
    if c.has("newwell_add", "base_decline", "net_change"):
        nw, bd, net = c.v("newwell_add"), c.v("base_decline"), c.v("net_change")
        ev = [c.ev("newwell_add"), c.ev("base_decline"), c.ev("net_change")]
        if net >= 0 and nw:
            share = net / bd * 100 if bd else None
            t = (f"Net growth ({sg(net, 0)} k bbl/d) is {num(share, 1)}% of the base decline. A {num(net / nw * 100, 1)}% drop in "
                 f"new-well additions, with the decline unchanged, would bring net to zero (arithmetic, not a projection).")
            if share is not None and share < c.rel["net_thin_pct"]:
                t += " Because net is a small difference between two large flows, modest revisions to either can change its sign."
            M.append(item("decline", t, ev, kind="arithmetic"))
        elif net < 0:
            M.append(item("decline",
                          f"New-well additions would have to be {num(-net, 0)} k bbl/d higher ({num(-net / nw * 100, 1)}% more) to offset "
                          f"the current base decline (arithmetic, not a projection).", ev, kind="arithmetic"))

    # 4) Descomposición de la declinación: B = tasa · producción → efecto tamaño vs. efecto tasa
    if c.has("base_decline", "decline_rate", "crude") and c.v("base_decline", "yoy_abs") is not None:
        st_r, st_c = c.stats["decline_rate"], c.stats["crude"]
        r1, r0 = c.v("decline_rate") / 100, _f(st_r["prev12"].iloc[-1])
        p1, p0 = c.v("crude") * 1000, _f(st_c["prev12"].iloc[-1])
        if r0 is not None and p0 is not None:
            r0, p0 = r0 / 100, p0 * 1000
            size, rate = r0 * (p1 - p0), p1 * (r1 - r0)
            dB = c.v("base_decline", "yoy_abs")
            t = (f"The base decline changed {sg(dB, 0)} k bbl/d over 12 months. Splitting decline = rate × output: "
                 f"{sg(size, 0)} k bbl/d comes from a {'larger' if p1 >= p0 else 'smaller'} producing base and {sg(rate, 0)} k bbl/d "
                 f"from a {'higher' if r1 >= r0 else 'lower'} decline rate ({num(r0 * 100, 2)}% → {num(r1 * 100, 2)}% per month).")
            pc = c.v("decline_rate", "pctile")
            if pc is not None:
                t += f" The current rate sits at the {num(pc, 0)}th percentile of actual months since {ym(c.actual.index[0])}."
            t += " The aggregate series cannot say which wells or vintages drive the rate."
            M.append(item("decline", t, [c.ev("base_decline", "yoy_abs"), c.ev("decline_rate", "yoy_abs"),
                                         c.ev("crude", "yoy_abs"), c.ev("decline_rate", "pctile")], kind="arithmetic"))

    # 5) DUC: el inventario cambia por pozos perforados − completados
    if c.has("ducs", "drilled", "completed"):
        a12 = c.actual.iloc[-12:]
        gap_w = float((a12["new_wells_drilled"] - a12["new_wells_completed"]).sum())
        dduc = c.v("ducs", "yoy_abs")
        t = (f"Over the last 12 months {num(a12['new_wells_drilled'].sum(), 0)} wells were drilled and "
             f"{num(a12['new_wells_completed'].sum(), 0)} completed ({sg(gap_w, 0)}); the DUC inventory moved {sg(dduc, 0)} wells. "
             f"The inventory is the buffer between the two flows")
        if dduc is not None and abs(gap_w - dduc) > max(10, 0.1 * abs(dduc)):
            t += "; the two figures differ because EIA derives DUCs with its own estimation, so treat the identity as approximate"
        cov = c.v("duc_cover")
        if cov is not None:
            t += (f". At the latest completion pace the buffer equals {num(cov, 1)} months of completions "
                  f"({num(c.v('duc_cover', 'pctile'), 0)}th percentile of history).")
        else:
            t += "."
        t += " The data does not record why operators built or drew the inventory."
        a12_from = ym(a12.index[0])
        ev = [dict(c.ev("drilled"), period=f"{a12_from}…{c.month}", value=_r(a12["new_wells_drilled"].sum()), stat="sum_12m"),
              dict(c.ev("completed"), period=f"{a12_from}…{c.month}", value=_r(a12["new_wells_completed"].sum()), stat="sum_12m"),
              c.ev("ducs", "yoy_abs"), c.ev("duc_cover", "pctile")]
        M.append(item("duc", t, ev, kind="arithmetic"))

    # 6) Precio vs. breakeven y asociación WTI → rigs
    if c.has("wti_margin"):
        mg = c.series["wti_margin"].dropna()
        side = mg.iloc[-1] >= 0
        run = 0
        for x in mg.iloc[::-1]:
            if (x >= 0) == side:
                run += 1
            else:
                break
        be = c.cfg["breakeven"]
        t = (f"WTI has been {'at or above' if side else 'below'} the ${be['value']:g} survey breakeven for {plural(run, 'month')} "
             f"(margin now {sg(mg.iloc[-1], 0)} $/bbl). The breakeven is a survey average ({be['label']}); individual operators differ, "
             f"so the margin describes the average respondent, not every well.")
        ev = [c.ev("wti_margin")]
        a = assoc.get("wti→rigs")
        if a and a["significant"]:
            t += (f" From {a['from']} to {a['to']}, y/y rig changes line up best with y/y WTI changes {a['lag']} months earlier "
                  f"(r = {a['r']:.2f}, n = {a['n']}): an association, not proof that price drives rigs.")
            ev.append(c.ev("rigs", "yoy_pct"))
        elif a:
            t += (f" Since {a['from']}, no lag of 0–{c.cfg['association']['max_lag_months']} months links y/y WTI and rig changes "
                  f"with |r| ≥ {c.cfg['association']['min_abs_r']} (best r = {a['r']:.2f} at {a['lag']} months).")
        M.append(item("price", t, ev, kind="association" if (a and a["significant"]) else "arithmetic"))

    # 7) Movimientos inusuales: advertencia de revisión, sin atribuir causa
    for k in ("crude", "rigs", "ducs", "wti"):
        z = c.v(k, "z_mom") if k in c.stats else None
        if z is not None and abs(z) >= c.rel["z_unusual"]:
            m = c.metrics[k]
            M.append(item(m["topic"],
                          f"The {m['label'].lower()} move in {c.month} is outside its recent range (z = {sg(z, 1)}). "
                          + ("A single unusual month in a recent EIA estimate can be revised; " if k != "wti" else "")
                          + "the dataset holds no information on its cause, so none is assigned here.",
                          [c.ev(k, "z_mom")], kind="data_caveat"))

    for i, s in enumerate(M):
        s["id"] = f"mean-{i + 1}"
    return M


# --------------------------------------------------------------------------- #
# Alertas
# --------------------------------------------------------------------------- #
OPS = {
    "<": lambda x, t: x < t, "<=": lambda x, t: x <= t,
    ">": lambda x, t: x > t, ">=": lambda x, t: x >= t,
    "abs>=": lambda x, t: x.abs() >= t, "abs<": lambda x, t: x.abs() < t,
}
# hacia dónde se corre el umbral para el estado "near" (cerca de dispararse)
NEAR_SHIFT = {"<": 1, "<=": 1, ">": -1, ">=": -1, "abs>=": -1, "abs<": 1}


def _rule_series(c: Ctx, r: dict, near: bool = False) -> Optional[pd.Series]:
    st = c.stats.get(r["metric"])
    if st is None:
        return None
    t = r["type"]
    if t == "streak":
        need = r["value"] - (1 if near else 0)
        s = st["streak"] if r["direction"] == "up" else -st["streak"]
        return (s >= need).where(st["streak"].notna())
    if t == "zscore":
        z = st["z_mom"]
        return (z.abs() >= r["value"] * (0.75 if near else 1)).where(z.notna())
    stat = "pctile" if t == "percentile" else r.get("stat", "value")
    x = st[stat]
    thr = r["value"]
    if near:
        d = r.get("near", 10 if t == "percentile" else None)
        if d is None:
            return None
        thr = thr + NEAR_SHIFT[r["op"]] * d
    return OPS[r["op"]](x, thr).where(x.notna())


def _condition_text(c: Ctx, r: dict) -> str:
    m = c.metrics.get(r["metric"], {"label": r["metric"], "unit": ""})
    t = r["type"]
    if t == "streak":
        return f"{m['label']}: {r['value']}+ monthly {'rises' if r['direction'] == 'up' else 'falls'} in a row"
    if t == "zscore":
        return f"{m['label']}: |z| of the monthly change ≥ {r['value']:g} (vs. previous {c.cfg['history']['zscore_window_months']} months)"
    if t == "percentile":
        return f"{m['label']}: historical percentile {r['op']} {r['value']:g}"
    stat = r.get("stat", "value")
    unit = "%" if stat.endswith("pct") else (" " + m["unit"])
    lab = {"value": "", "mom_pct": " m/m", "yoy_pct": " y/y", "mom_abs": " m/m", "yoy_abs": " y/y"}.get(stat, " " + stat)
    op = r["op"].replace("abs", "|change| ") if r["op"].startswith("abs") else r["op"]
    return f"{m['label']}{lab} {op} {r['value']:g}{unit}".replace("  ", " ")


def _current_value(c: Ctx, r: dict) -> tuple[Optional[float], str, str]:
    m = c.metrics[r["metric"]]
    t = r["type"]
    if t == "streak":
        s = c.v(r["metric"], "streak") or 0
        run = int(s) if r["direction"] == "up" else int(-s)
        return max(run, 0), "streak", "months"
    if t == "zscore":
        return c.v(r["metric"], "z_mom"), "z_mom", "z"
    if t == "percentile":
        return c.v(r["metric"], "pctile"), "pctile", "percentile"
    stat = r.get("stat", "value")
    return c.v(r["metric"], stat), stat, "%" if stat.endswith("pct") else m["unit"]


def alerts(c: Ctx) -> list[dict]:
    out = []
    sev_rank = {"alert": 0, "watch": 1, "info": 2}
    for r in c.cfg["alerts"]:
        base = {"id": r["id"], "name": r["name"], "topic": r["topic"], "topic_label": TOPICS.get(r["topic"], r["topic"]),
                "severity": r["severity"], "rule": r, "period": c.month}
        s = _rule_series(c, r)
        if s is None or r["metric"] not in c.metrics:
            out.append(dict(base, status="unavailable", condition=r["id"], evidence=[]))
            continue
        cur = s.iloc[-1]
        sn = _rule_series(c, r, near=True)
        if pd.isna(cur):
            status = "unavailable"
        elif bool(cur):
            status = "triggered"
        elif sn is not None and not pd.isna(sn.iloc[-1]) and bool(sn.iloc[-1]):
            status = "near"
        else:
            status = "clear"
        # tasa histórica y última vez (sin contar la racha actual)
        valid = s.dropna()
        hits = valid[valid.astype(bool)]
        run = 0
        for x in valid.iloc[::-1]:
            if bool(x):
                run += 1
            else:
                break
        before = valid.iloc[: len(valid) - run] if run else valid
        prev_hits = before[before.astype(bool)]
        value, stat, unit = _current_value(c, r)
        evd = c.ev(r["metric"], stat if stat in c.stats[r["metric"]].columns else "value")
        out.append(dict(base, status=status, condition=_condition_text(c, r),
                        value=_r(value), unit=unit, threshold=r["value"],
                        history={"months_met": int(len(hits)), "months_evaluable": int(len(valid)),
                                 "rate_pct": round(len(hits) / len(valid) * 100, 1) if len(valid) else None,
                                 "from": ym(valid.index[0]) if len(valid) else None,
                                 "current_run": int(run),
                                 "last_before": ym(prev_hits.index[-1]) if len(prev_hits) else None},
                        evidence=[evd]))
    status_rank = {"triggered": 0, "near": 1, "clear": 2, "unavailable": 3}
    out.sort(key=lambda a: (status_rank[a["status"]], sev_rank.get(a["severity"], 9)))
    return out


# --------------------------------------------------------------------------- #
# Revisiones (cambios de la EIA entre versiones de los datos)
# --------------------------------------------------------------------------- #
def snapshot(c: Ctx) -> dict:
    n = int(c.rel["revision_months"])
    tail = c.actual.iloc[-n:]
    return {col: {ym(p): _r(v, 6) for p, v in tail[col].items() if _f(v) is not None}
            for col in RAW_COLS if col in tail.columns}


def revisions(c: Ctx, prev_snap: Optional[dict], prev_last_actual: Optional[str]) -> dict:
    out = {"baseline_last_actual": prev_last_actual, "new_actual_months": [], "items": []}
    if not prev_snap:
        out["note"] = "No earlier data version recorded yet; revisions are tracked from the next refresh."
        return out
    if prev_last_actual and prev_last_actual < c.month:
        out["new_actual_months"] = [ym(p) for p in c.actual.index if ym(p) > prev_last_actual]
    cur = snapshot(c)
    for col, old in prev_snap.items():
        new = cur.get(col, {})
        for p, ov in old.items():
            nv = new.get(p)
            if nv is None or ov is None:
                continue
            delta = nv - ov
            if col in CHANGE_COLS:
                hit = abs(delta) >= c.rel["revision_abs"]
                rel = None
            else:
                rel = (nv / ov - 1) * 100 if ov else None
                hit = rel is not None and abs(rel) >= c.rel["revision_pct"]
            if hit:
                out["items"].append({"series": col, "period": p, "old": round(ov, 4), "new": round(nv, 4),
                                     "delta": round(delta, 4), "delta_pct": None if rel is None else round(rel, 2)})
    out["items"].sort(key=lambda x: -abs(x["delta_pct"] if x["delta_pct"] is not None else x["delta"] / 10))
    return out


# --------------------------------------------------------------------------- #
# WHAT TO WATCH
# --------------------------------------------------------------------------- #
def watch(c: Ctx, al: list[dict], rev: dict) -> list[dict]:
    W = []
    for a in al:
        if a["status"] not in ("triggered", "near"):
            continue
        h = a["history"]
        unit, dec = a["unit"], c.metrics[a["rule"]["metric"]]["dec"]
        val = (plural(int(a["value"]), "month") if a["rule"]["type"] == "streak" else
               f"{int(math.floor(a['value']))}th percentile" if unit == "percentile" else
               f"{sg(a['value'], 1)}%" if unit == "%" else
               f"z = {sg(a['value'], 1)}" if unit == "z" else f"{num(a['value'], max(dec, 1))} {unit}")
        hist = (f" Met in {h['months_met']} of {h['months_evaluable']} actual months since {h['from']}"
                + (f"; met for each of the last {h['current_run']} months" if h["current_run"] > 1 else "")
                + (f"; before this run, last met {h['last_before']}" if h["last_before"] and h["current_run"]
                   else f"; last met {h['last_before']}" if h["last_before"] else "") + ".") if h["months_evaluable"] else ""
        t = (f"<b>{a['name']}</b> — {'triggered' if a['status'] == 'triggered' else 'close to its threshold'}. "
             f"Rule: {a['condition']}. Now {val} ({c.month}).{hist}")
        W.append(item(a["topic"], t, a["evidence"], kind="alert", alert_id=a["id"], status=a["status"], severity=a["severity"]))

    if rev.get("items"):
        by = {}
        for x in rev["items"]:
            by.setdefault(x["series"], []).append(x)
        groups = sorted(by.items(), key=lambda kv: -len(kv[1]))
        parts, evs = [], []
        for col, xs in groups[:4]:
            big = max(xs, key=lambda x: abs(x["delta_pct"]) if x["delta_pct"] is not None else abs(x["delta"]))
            chg = f"{sg(big['delta_pct'], 1)}%" if big["delta_pct"] is not None else f"{sg(big['delta'], 1)}"
            parts.append(f"{col} in {plural(len(xs), 'month')} (largest {big['period']}: {num(big['old'], 2)} → {num(big['new'], 2)}, {chg})")
            evs.append({"metric": col, "label": col, "series": col, "unit": "", "stat": "revision",
                        "period": big["period"], "value": big["new"], "ref_value": big["old"], "ref_period": "previous version",
                        "result": big["delta_pct"] if big["delta_pct"] is not None else big["delta"],
                        "result_unit": "%" if big["delta_pct"] is not None else "abs"})
        more = f"; {len(groups) - 4} more series" if len(groups) > 4 else ""
        W.append(item("data", f"<b>EIA revisions</b> since the previous data version (actual through {rev['baseline_last_actual']}): "
                              + "; ".join(parts) + more + ". Readings for those months on this page use the revised values.",
                      evs, kind="revision"))
    nxt = ym(c.L + pd.DateOffset(months=1))
    W.append(item("data", f"<b>Next EIA STEO release:</b> a first actual estimate for {nxt} and possible revisions to recent months. "
                          f"Every block on this page recalculates when it arrives.",
                  [{"metric": "last_actual", "label": "Latest actual month", "series": "active_rigs", "unit": "",
                    "stat": "boundary", "period": c.month, "value": None}], kind="data_event"))
    for i, s in enumerate(W):
        s["id"] = f"watch-{i + 1}"
    return W


# --------------------------------------------------------------------------- #
# Orquestación
# --------------------------------------------------------------------------- #
def fingerprint(df: pd.DataFrame) -> str:
    """Huella de los datos (todas las columnas crudas, todos los meses) para detectar desfasajes."""
    cols = ["period"] + [c for c in RAW_COLS if c in df.columns]
    d = df[cols].copy()
    d["period"] = pd.to_datetime(d["period"]).dt.strftime("%Y-%m")
    d = d.sort_values("period")
    # Two-step rounding: CSV parsers in different pandas versions can return doubles that
    # differ by 1 ULP; rounding to 9 decimals first collapses that before the 6-decimal cut,
    # so the same CSV gives the same fingerprint in CI and locally.
    num = d.columns.drop("period")
    d[num] = d[num].astype(float).round(9).round(6)
    payload = d.to_csv(index=False, na_rep="")
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def load_config(path: Path = CONFIG) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _public_config(cfg: dict) -> dict:
    return {k: v for k, v in cfg.items() if not k.startswith("_") and k != "alerts"} | {
        "alert_rules": len(cfg.get("alerts", []))}


def _clean(o):
    """JSON estricto: NaN/inf → null."""
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_clean(v) for v in o]
    if isinstance(o, (float, np.floating)):
        return _f(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    return o


def build(df: pd.DataFrame, cfg: dict, previous: Optional[dict] = None,
          data_generated_at: Optional[str] = None, now: Optional[datetime] = None) -> dict:
    c = Ctx(df, cfg)
    fp = fingerprint(df)

    assoc = {}
    for p in cfg["association"]["pairs"]:
        a = lag_association(c, p["lead"], p["follow"])
        if a:
            assoc[f"{p['lead']}→{p['follow']}"] = dict(a, label=p["label"])

    # Línea de base para revisiones: la versión de datos anterior (no la corrida anterior).
    prev_snap = prev_last = None
    if previous:
        if previous.get("data_fingerprint") == fp:
            prev_snap = previous.get("baseline", {}).get("snapshot")
            prev_last = previous.get("baseline", {}).get("last_actual")
        else:
            prev_snap = previous.get("snapshot")
            prev_last = previous.get("last_actual")

    rev = revisions(c, prev_snap, prev_last)
    al = alerts(c)
    S, Mn = shows(c), means(c, assoc)
    W = watch(c, al, rev)

    metrics_out = {}
    for k, m in c.metrics.items():
        if k not in c.stats:
            continue
        st = c.stats[k].iloc[-1]
        metrics_out[k] = {"label": m["label"], "topic": m["topic"], "unit": m["unit"], "formula": m["formula"],
                          "series": m["series"], "period": c.month,
                          **{f: _r(st[f]) for f in ("value", "mom_abs", "mom_pct", "yoy_abs", "yoy_pct",
                                                     "avg3_pct", "streak", "pctile", "z_mom")},
                          "extreme": extreme_since(c.series[k])}

    counts = {s: sum(1 for a in al if a["status"] == s) for s in ("triggered", "near", "clear", "unavailable")}
    out = {
        "module": "Energy Intelligence", "version": MODULE_VERSION,
        "generated_at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
        "data_generated_at": data_generated_at,
        "data_fingerprint": fp,
        "last_actual": c.month,
        "forecast_from": ym(c.forecast_from),
        "history_from": ym(c.actual.index[0]),
        "source": "EIA API v2 — Short-Term Energy Outlook (STEO)",
        "config": _public_config(cfg),
        "guardrails": GUARDRAILS,
        "summary": {"alerts": counts, "shows": len(S), "means": len(Mn), "watch": len(W)},
        "shows": S, "means": Mn, "watch": W, "alerts": al,
        "associations": assoc, "metrics": metrics_out, "revisions": rev,
        "snapshot": snapshot(c),
        "baseline": {"last_actual": prev_last, "snapshot": prev_snap},
    }
    return _clean(out)


def main() -> dict:
    if not SRC.exists():
        raise SystemExit(f"No existe {SRC}. Corré etl.py primero.")
    df = pd.read_csv(SRC, parse_dates=["period"])
    cfg = load_config()
    previous = json.loads(OUT_JSON.read_text(encoding="utf-8")) if OUT_JSON.exists() else None
    gen = json.loads(META.read_text(encoding="utf-8")).get("generado_en") if META.exists() else None

    # Si los datos no cambiaron, se conserva generated_at para no ensuciar el historial de git.
    res = build(df, cfg, previous, gen)
    if previous and previous.get("data_fingerprint") == res["data_fingerprint"]:
        same = {k: v for k, v in previous.items() if k != "generated_at"} == {k: v for k, v in res.items() if k != "generated_at"}
        if same:
            res["generated_at"] = previous.get("generated_at", res["generated_at"])

    OUT_JSON.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    public = {k: v for k, v in res.items() if k not in ("snapshot", "baseline")}
    OUT_JS.write_text("window.PERMIAN_INTEL = " + json.dumps(public, ensure_ascii=False) + ";", encoding="utf-8")
    s = res["summary"]["alerts"]
    print(f"OK — Energy Intelligence {res['last_actual']} · {s['triggered']} alerta(s) disparada(s), {s['near']} cerca · "
          f"{res['summary']['shows']}/{res['summary']['means']}/{res['summary']['watch']} ítems -> {OUT_JS}")
    return res


if __name__ == "__main__":
    main()
