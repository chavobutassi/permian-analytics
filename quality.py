"""
Permian Basin Analytics — controles de calidad de datos
=======================================================
Funciones puras sobre el tablero ancho (una fila por mes). Las usan etl.py
(para frenar una publicación con datos corruptos) y export_web.py (para
publicar el estado de los controles junto a los datos).

Controles: duplicados, calendario, series clave, nulos en lo real, rangos/unidades,
participación, identidad del neto, frescura, frontera real/pronóstico y, desde la
fase de data engineering: esquema del tablero, consistencia temporal, anomalías
(cambios mensuales extremos), unidades declaradas por la EIA contra la referencia
fijada y revisiones contra la versión publicada anterior.

Además define el estado de cada mes (actual / estimate / forecast).

Cada control devuelve {id, nombre, estado, detalle}:
    pass  — sin hallazgos
    warn  — conviene mirarlo; no frena la publicación
    fail  — el tablero no es confiable; etl.py aborta y conserva el último bueno
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import pandas as pd

SERIES_CLAVE = ["crude_oil_prod", "us_crude_prod", "active_rigs", "ducs",
                "new_wells_drilled", "new_wells_completed", "wti"]

# Rangos de plausibilidad (holgados: sirven para detectar un cambio de unidad
# o una columna corrida, no para juzgar el mercado). Unidades: ver etl.UNIDADES.
RANGOS = {
    "crude_oil_prod": (0.3, 12), "us_crude_prod": (5, 20), "tight_oil_prod": (0.3, 12),
    "shale_gas_prod": (0, 60), "gas_marketed_prod": (0, 80),
    "active_rigs": (0, 700), "new_wells_drilled": (0, 1500), "new_wells_completed": (0, 1500),
    "ducs": (0, 6000), "newwell_oil_prod": (0, 2000), "existing_oil_change": (-2000, 0),
    "net_oil_change": (-1000, 1000), "wti": (5, 250), "completion_ratio": (0, 4),
}
EDAD_MAX_DIAS = 75      # el último mes real no debería quedar más atrás que esto

# Series de actividad: la EIA no las pronostica, así que definen la frontera real/pronóstico.
SERIES_ACTIVIDAD = ["active_rigs", "new_wells_drilled", "new_wells_completed", "ducs"]

# Estado de los datos. La API del STEO no marca qué meses históricos son estimaciones.
# Convención conservadora (no es una etiqueta de la EIA): los MESES_ESTIMADOS meses reales
# más recientes se marcan "estimate", porque los reportes mensuales por encuesta de la EIA
# (EIA-914 / PSM) salen con ~2 meses de rezago y el STEO completa esos meses con estimaciones.
MESES_ESTIMADOS = 3
ESTADOS = ("actual", "estimate", "forecast")

# Esquema del tablero: columnas conocidas (todas numéricas salvo period y data_status).
COLUMNAS_TABLERO = [
    "crude_oil_prod", "us_crude_prod", "tight_oil_prod", "shale_gas_prod", "gas_marketed_prod",
    "active_rigs", "new_wells_drilled", "new_wells_completed", "wells_drilled_per_rig", "ducs",
    "newwell_oil_prod", "newwell_oil_per_rig", "existing_oil_change", "newwell_gas_prod",
    "newwell_gas_per_rig", "existing_gas_change", "wti", "completion_ratio", "net_oil_change",
]

# Anomalías: z robusto (mediana/MAD) del cambio mensual en los últimos meses reales.
SERIES_ANOMALIA = ["crude_oil_prod", "us_crude_prod", "shale_gas_prod", "active_rigs",
                   "new_wells_drilled", "new_wells_completed", "ducs", "wti"]
Z_ANOMALIA = 6.0
MESES_ANOMALIA = 3

# Revisiones contra la versión publicada anterior (meses reales en común).
REVISION_WARN_PCT = 5.0     # una revisión mayor merece mirarse
REVISION_FAIL_PCT = 30.0    # en una serie de nivel, esto es un cambio de unidad o de serie
SERIES_REVISION = ["crude_oil_prod", "us_crude_prod", "shale_gas_prod", "active_rigs", "ducs", "wti"]


def _c(id_: str, nombre: str, estado: str, detalle: str) -> dict:
    return {"id": id_, "nombre": nombre, "estado": estado, "detalle": detalle}


def ultimo_mes_real(df: pd.DataFrame) -> Optional[pd.Timestamp]:
    """Último período con rigs cargados (la actividad no se pronostica; la producción sí)."""
    if "active_rigs" in df.columns and df["active_rigs"].notna().any():
        return df.loc[df["active_rigs"].notna(), "period"].max()
    return None


def estado_datos(df: pd.DataFrame, meses_estimados: int = MESES_ESTIMADOS) -> pd.Series:
    """actual / estimate / forecast por fila (alineado con df)."""
    d = pd.to_datetime(df["period"])
    real = ultimo_mes_real(df.assign(period=d))
    if real is None:
        return pd.Series("forecast", index=df.index)
    corte = real - pd.DateOffset(months=meses_estimados - 1)
    return pd.Series(["forecast" if p > real else ("estimate" if p >= corte else "actual") for p in d],
                     index=df.index)


def controles(df: pd.DataFrame, hoy: Optional[datetime] = None, previo: Optional[pd.DataFrame] = None,
              unidades: Optional[dict] = None, unidades_ref: Optional[dict] = None) -> list[dict]:
    """Corre todos los controles. `previo` = tablero publicado antes (para revisiones);
    `unidades` = unidades declaradas por la EIA en esta extracción; `unidades_ref` = las fijadas."""
    d = df.copy()
    # Copia numérica para los cálculos: un tipo roto lo reporta _esquema() sobre el original,
    # sin que los demás controles caigan con una excepción.
    for col in d.columns:
        if col not in ("period", "data_status") and not pd.api.types.is_numeric_dtype(d[col]):
            d[col] = pd.to_numeric(d[col], errors="coerce")
    d["period"] = pd.to_datetime(d["period"])
    d = d.sort_values("period").reset_index(drop=True)
    out: list[dict] = []

    # 1. Duplicados
    dup = int(d["period"].duplicated().sum())
    out.append(_c("duplicados", "One record per month",
                  "fail" if dup else "pass",
                  f"{dup} repeated period(s)" if dup else f"{len(d)} months, no repeats"))

    # 2. Continuidad de fechas
    esperado = pd.date_range(d["period"].min(), d["period"].max(), freq="MS")
    faltan = sorted(set(esperado) - set(d["period"]))
    out.append(_c("fechas", "Continuous monthly calendar",
                  "fail" if faltan else "pass",
                  f"{len(faltan)} month(s) missing, e.g. {faltan[0]:%Y-%m}" if faltan
                  else f"{d['period'].min():%Y-%m} → {d['period'].max():%Y-%m}"))

    # 3. Series clave presentes
    ausentes = [c for c in SERIES_CLAVE if c not in d.columns]
    out.append(_c("series", "Key series present",
                  "fail" if ausentes else "pass",
                  "missing: " + ", ".join(ausentes) if ausentes else f"{len(SERIES_CLAVE)} of {len(SERIES_CLAVE)}"))
    if ausentes:
        return out                      # sin series clave no tiene sentido seguir

    # 4. Último mes real y nulos hasta ahí
    real = ultimo_mes_real(d)
    if real is None:
        out.append(_c("real", "Latest actual month identifiable", "fail", "no months with rig data"))
        return out
    hasta = d[d["period"] <= real]
    nulos = {c: int(hasta[c].isna().sum()) for c in SERIES_CLAVE if hasta[c].isna().any()}
    out.append(_c("nulos", "No gaps in the actual series",
                  "fail" if nulos else "pass",
                  "gaps: " + ", ".join(f"{k}={v}" for k, v in nulos.items()) if nulos
                  else f"{len(SERIES_CLAVE)} complete series through {real:%Y-%m}"))

    # 5. Rangos / unidades
    fuera = []
    for col, (lo, hi) in RANGOS.items():
        if col in d.columns:
            s = d[col].dropna()
            if not pd.api.types.is_numeric_dtype(s):
                fuera.append(f"{col} is not numeric")
                continue
            if len(s) and (s.min() < lo or s.max() > hi):
                fuera.append(f"{col} [{s.min():.2f}, {s.max():.2f}] outside [{lo}, {hi}]")
    out.append(_c("rangos", "Plausible values and units",
                  "fail" if fuera else "pass",
                  "; ".join(fuera) if fuera else f"{sum(c in d.columns for c in RANGOS)} columns within range"))

    # 6. Participación de la Permian en EE.UU. (guarda contra mezcla de unidades)
    fila = d.loc[d["period"] == real].iloc[0]
    try:
        share = float(fila["crude_oil_prod"]) / float(fila["us_crude_prod"])
    except (TypeError, ValueError, ZeroDivisionError):
        share = float("nan")
    ok = 0.2 <= share <= 0.8
    out.append(_c("participacion", "Permian share of U.S. crude plausible",
                  "pass" if ok else "fail", f"{share:.1%} in {real:%Y-%m}"))

    # 7. Identidad del neto (derivada)
    if {"net_oil_change", "newwell_oil_prod", "existing_oil_change"} <= set(d.columns):
        x = d.dropna(subset=["net_oil_change", "newwell_oil_prod", "existing_oil_change"])
        err = float((x["net_oil_change"] - (x["newwell_oil_prod"] + x["existing_oil_change"])).abs().max())
        out.append(_c("neto", "Net = new wells + base change",
                      "pass" if err < 0.01 else "fail", f"max error {err:.4f} k bbl/d"))

    # 8. Frescura
    ahora = hoy or datetime.now(timezone.utc)
    edad = (ahora.replace(tzinfo=None) - real.to_pydatetime()).days - 31   # el mes cierra a fin de mes
    out.append(_c("frescura", "Data freshness",
                  "warn" if edad > EDAD_MAX_DIAS else "pass",
                  f"latest actual month {real:%Y-%m} (about {max(edad, 0)} days since month end)"))

    # 9. Frontera real / pronóstico
    fut = d[d["period"] > real]
    n_fc = int(fut["crude_oil_prod"].notna().sum())
    out.append(_c("pronostico", "Forecast kept separate from actuals",
                  "pass" if n_fc else "warn",
                  f"{n_fc} month(s) of EIA forecast from {fut['period'].min():%Y-%m}" if len(fut)
                  else "no forecast months"))

    out += _esquema(df)
    out += _temporal(d, real, ahora)
    out += _anomalias(d, real)
    out.append(_unidades(unidades, unidades_ref))
    out.append(_revisiones(d, real, previo))
    return out


def _esquema(df: pd.DataFrame) -> list[dict]:
    """Tipos y columnas del tablero."""
    problemas, avisos = [], []
    p = pd.to_datetime(df["period"], errors="coerce")
    if p.isna().any():
        problemas.append(f"{int(p.isna().sum())} unparseable period(s)")
    elif (p.dt.day != 1).any():
        problemas.append("periods are not month starts")
    for col in df.columns:
        if col in ("period", "data_status"):
            continue
        if not pd.api.types.is_numeric_dtype(df[col]):
            problemas.append(f"{col} is not numeric")
        if col not in COLUMNAS_TABLERO:
            avisos.append(col)
    if "data_status" in df.columns:
        malos = set(df["data_status"].dropna()) - set(ESTADOS)
        if malos:
            problemas.append("unknown data_status: " + ", ".join(sorted(malos)))
    estado = "fail" if problemas else ("warn" if avisos else "pass")
    det = "; ".join(problemas) if problemas else (
        "unexpected column(s): " + ", ".join(avisos) if avisos else
        f"{sum(c in df.columns for c in COLUMNAS_TABLERO)} known numeric columns, monthly periods")
    return [_c("esquema", "Board schema and types", estado, det)]


def _temporal(d: pd.DataFrame, real: pd.Timestamp, ahora: datetime) -> list[dict]:
    """Frontera coherente: lo real no está en el futuro y la actividad no se 'pronostica'."""
    problemas = []
    mes_actual = pd.Timestamp(ahora.replace(tzinfo=None)).to_period("M").to_timestamp()
    if real >= mes_actual:
        problemas.append(f"latest actual month {real:%Y-%m} is not yet complete")
    fut = d[d["period"] > real]
    con_valor = [c for c in SERIES_ACTIVIDAD if c in d.columns and fut[c].notna().any()]
    if con_valor:
        problemas.append("activity series with values after the actual boundary: " + ", ".join(con_valor))
    hasta = d[d["period"] <= real]
    sin_prod = int(hasta["crude_oil_prod"].isna().sum())
    if sin_prod:
        problemas.append(f"crude production missing in {sin_prod} actual month(s)")
    return [_c("temporal", "Temporal consistency (actual ≤ last complete month, no activity forecasts)",
               "fail" if problemas else "pass",
               "; ".join(problemas) if problemas else
               f"actual through {real:%Y-%m} < current month {mes_actual:%Y-%m}; activity series end at the boundary")]


def _anomalias(d: pd.DataFrame, real: pd.Timestamp) -> list[dict]:
    """Cambios mensuales extremos en los últimos meses reales (z robusto). Avisa, no frena."""
    hasta = d[d["period"] <= real].set_index("period")
    hallazgos = []
    for col in SERIES_ANOMALIA:
        if col not in hasta.columns:
            continue
        ch = hasta[col].pct_change(fill_method=None).replace([float("inf"), float("-inf")], pd.NA).dropna()
        if len(ch) < 24:
            continue
        hist = ch.iloc[:-MESES_ANOMALIA]
        med = hist.median()
        mad = (hist - med).abs().median() * 1.4826
        if not mad:
            continue
        for p, v in ch.iloc[-MESES_ANOMALIA:].items():
            z = (v - med) / mad
            if abs(z) >= Z_ANOMALIA:
                hallazgos.append(f"{col} {p:%Y-%m} {v:+.1%} m/m (robust z {z:+.1f})")
    return [_c("anomalias", "No extreme monthly jumps in recent actual months",
               "warn" if hallazgos else "pass",
               "; ".join(hallazgos) if hallazgos else
               f"{len(SERIES_ANOMALIA)} series, last {MESES_ANOMALIA} months within robust |z| < {Z_ANOMALIA:g}")]


def _unidades(unidades: Optional[dict], ref: Optional[dict]) -> dict:
    """Unidades que declara la EIA contra la referencia fijada (data/reference/eia_units.json)."""
    if not unidades:
        return _c("unidades", "Source units unchanged", "pass",
                  "no unit metadata in this run (data from previous extraction); value ranges guard magnitudes")
    if not ref:
        return _c("unidades", "Source units unchanged", "pass",
                  f"reference recorded for {len(unidades)} series in this run")
    cambios = [f"{s}: '{ref[s]}' → '{u}'" for s, u in unidades.items() if s in ref and u != ref[s]]
    nuevas = [s for s in unidades if s not in ref]
    if cambios:
        return _c("unidades", "Source units unchanged", "fail", "; ".join(cambios))
    return _c("unidades", "Source units unchanged", "pass",
              f"{len(unidades)} series match the recorded EIA units" + (f" ({len(nuevas)} new)" if nuevas else ""))


def _revisiones(d: pd.DataFrame, real: pd.Timestamp, previo: Optional[pd.DataFrame]) -> dict:
    """Compara meses reales en común con la versión publicada anterior."""
    if previo is None or previo.empty:
        return _c("revisiones", "Revisions vs. previous published version", "pass",
                  "no previous version to compare (first run)")
    pv = previo.copy()
    pv["period"] = pd.to_datetime(pv["period"])
    real_prev = ultimo_mes_real(pv)
    if real_prev is None:
        return _c("revisiones", "Revisions vs. previous published version", "pass", "previous version had no actual months")
    problemas, avisos, maximo = [], [], (0.0, "")
    perdidos = sorted(set(pv.loc[pv["period"] <= real_prev, "period"]) - set(d["period"]))
    if perdidos:
        problemas.append(f"{len(perdidos)} previously published month(s) missing, e.g. {perdidos[0]:%Y-%m}")
    if real < real_prev:
        problemas.append(f"latest actual month went back from {real_prev:%Y-%m} to {real:%Y-%m}")
    m = d.merge(pv, on="period", suffixes=("", "_prev"))
    m = m[m["period"] <= min(real, real_prev)]
    for col in SERIES_REVISION:
        if col not in d.columns or col not in pv.columns:
            continue
        a, b = m[col], m[col + "_prev"]
        ok = a.notna() & b.notna() & (b != 0)
        if not ok.any():
            continue
        rel = ((a[ok] / b[ok]) - 1).abs() * 100
        i = rel.idxmax()
        if rel[i] > maximo[0]:
            maximo = (float(rel[i]), f"{col} {m.loc[i, 'period']:%Y-%m}")
        n_fail = int((rel >= REVISION_FAIL_PCT).sum())
        n_warn = int((rel >= REVISION_WARN_PCT).sum())
        if n_fail:
            problemas.append(f"{col}: {n_fail} month(s) revised ≥ {REVISION_FAIL_PCT:g}% (unit or series change?)")
        elif n_warn:
            avisos.append(f"{col}: {n_warn} month(s) revised ≥ {REVISION_WARN_PCT:g}%")
    estado = "fail" if problemas else ("warn" if avisos else "pass")
    det = "; ".join(problemas or avisos) or (
        f"largest revision {maximo[0]:.1f}% ({maximo[1]})" if maximo[1] else "no overlapping values changed")
    return _c("revisiones", "Revisions vs. previous published version", estado, det)


def resumen(chequeos: list[dict]) -> str:
    if any(c["estado"] == "fail" for c in chequeos):
        return "fail"
    if any(c["estado"] == "warn" for c in chequeos):
        return "warn"
    return "pass"
