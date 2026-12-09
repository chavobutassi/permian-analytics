"""
Permian Basin Analytics — controles de calidad de datos
=======================================================
Funciones puras sobre el tablero ancho (una fila por mes). Las usan etl.py
(para frenar una publicación con datos corruptos) y export_web.py (para
publicar el estado de los controles junto a los datos).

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


def _c(id_: str, nombre: str, estado: str, detalle: str) -> dict:
    return {"id": id_, "nombre": nombre, "estado": estado, "detalle": detalle}


def ultimo_mes_real(df: pd.DataFrame) -> Optional[pd.Timestamp]:
    """Último período con rigs cargados (la actividad no se pronostica; la producción sí)."""
    if "active_rigs" in df.columns and df["active_rigs"].notna().any():
        return df.loc[df["active_rigs"].notna(), "period"].max()
    return None


def controles(df: pd.DataFrame, hoy: Optional[datetime] = None) -> list[dict]:
    d = df.copy()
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
            if len(s) and (s.min() < lo or s.max() > hi):
                fuera.append(f"{col} [{s.min():.2f}, {s.max():.2f}] outside [{lo}, {hi}]")
    out.append(_c("rangos", "Plausible values and units",
                  "fail" if fuera else "pass",
                  "; ".join(fuera) if fuera else f"{sum(c in d.columns for c in RANGOS)} columns within range"))

    # 6. Participación de la Permian en EE.UU. (guarda contra mezcla de unidades)
    fila = d.loc[d["period"] == real].iloc[0]
    share = fila["crude_oil_prod"] / fila["us_crude_prod"] if fila["us_crude_prod"] else float("nan")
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
    return out


def resumen(chequeos: list[dict]) -> str:
    if any(c["estado"] == "fail" for c in chequeos):
        return "fail"
    if any(c["estado"] == "warn" for c in chequeos):
        return "warn"
    return "pass"
