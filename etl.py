"""
Permian Basin Analytics — ETL
==============================
Gemelo US-facing de Vaca Muerta Analytics, con la misma arquitectura.

Fuente
------
U.S. Energy Information Administration (EIA), API v2, ruta STEO
(Short-Term Energy Outlook). Serie mensual, nivel cuenca/región; los
valores posteriores al último mes real son PRONÓSTICO de la EIA.

Flujo
-----
    extraer()      Descarga las series del STEO (reintentos solo ante fallas
                   transitorias; caché local en data/raw/ con vencimiento) y
                   valida el esquema de cada respuesta (períodos, valores,
                   seriesId, duplicados, unidades declaradas).
    transformar()  Normaliza el período, calcula métricas derivadas y marca el
                   estado de cada mes: actual / estimate / forecast.
    validar()      Perfil por serie (cobertura, nulos, rango).
    controles      quality.controles(): esquema, duplicados, calendario, nulos,
                   rangos, unidades, consistencia temporal, anomalías y revisiones
                   contra la versión publicada. Si alguno falla no se publica nada.
    guardar()      Escritura atómica del tablero + metadata con linaje completo.

Salida
------
    data/processed/permian.csv       Tablero ancho (lo consume export_web.py).
    data/processed/permian.parquet   Mismo tablero, columnar.
    data/processed/_metadata.json    Trazabilidad de la última publicación:
                                     linaje por serie, transformaciones, controles.
    data/processed/last_update.json  Último intento y última publicación exitosa.
    data/processed/run_log.jsonl     Historial de corridas (también las fallidas).
    data/reference/eia_units.json    Unidades declaradas por la EIA (referencia fija).
    logs/etl.log                     Log detallado de la corrida (no se versiona).

Credenciales
------------
La clave EIA_API_KEY se lee del entorno (.env local o secreto de GitHub). Nunca se
escribe en logs, caché, metadata ni mensajes de error: todo texto que pueda contener
la URL de la API pasa por _redactar().

Uso
---
    pip install -r requirements.txt
    echo "EIA_API_KEY=tu_clave" > .env          # clave gratuita: eia.gov/opendata
    python etl.py                                # usa la caché si tiene < CACHE_TTL_HORAS
    ETL_FORCE_REFRESH=1 python etl.py            # ignora la caché
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import pandas as pd
import requests
from dotenv import load_dotenv

import quality

try:                                   # barra de progreso opcional (como Vaca Muerta)
    from tqdm import tqdm
except ImportError:                    # pragma: no cover
    def tqdm(it, **_):                 # type: ignore
        return it

# ─── CONFIGURACIÓN ───────────────────────────────────────────────────────────

log = logging.getLogger("etl")

load_dotenv()

BASE = "https://api.eia.gov/v2"        # EIA API v2
RUTA = "steo/data"                     # Short-Term Energy Outlook
START = "2014-01"                      # el shale de la Permian despega ~2014

CARPETA_CACHE  = Path("data/raw")
CARPETA_OUTPUT = Path("data/processed")
CARPETA_REF    = Path("data/reference")
CARPETA_LOGS   = Path("logs")
UNIDADES_REF   = CARPETA_REF / "eia_units.json"
RUN_LOG        = CARPETA_OUTPUT / "run_log.jsonl"
LAST_UPDATE    = CARPETA_OUTPUT / "last_update.json"
RUN_LOG_MAX    = 500                   # corridas que se conservan en el historial

UMBRAL_OBSOLETO_DIAS = 10              # si los datos superan esto sin refresco, se alerta
CACHE_TTL_HORAS = 20                   # una caché más vieja se vuelve a bajar
INTENTOS = 4                           # intentos por serie ante fallas transitorias
BACKOFF_BASE = 10                      # segundos; espera = base · 2^(intento−1) + jitter
BACKOFF_MAX = 90
REINTENTABLES = {408, 425, 429, 500, 502, 503, 504}   # HTTP que vale la pena reintentar
HEADERS = {                            # UA de navegador: algunos WAF cortan el de requests
    "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"),
    "Accept": "application/json,*/*",
}

# ─── SERIES DE LA PERMIAN (EIA STEO) ─────────────────────────────────────────
# clave = seriesId de la EIA ; valor = nombre de columna legible.
SERIES: dict[str, str] = {
    # Producción — petróleo
    "COPRPM":  "crude_oil_prod",       # Crude Oil Production: Permian (región, headline)
    "COPRPUS": "us_crude_prod",        # U.S. Crude Oil Production (total nacional, para el % de la cuenca)
    "TOPRPM":  "tight_oil_prod",       # Tight oil (formaciones Permian)
    # Producción — gas
    "SNGPRPM": "shale_gas_prod",       # Shale natural gas (formaciones Permian)
    "NGMPPM":  "gas_marketed_prod",    # Natural gas marketed production (región)
    # Actividad de perforación
    "RIGSPM":  "active_rigs",          # Equipos de perforación activos
    "NWDPM":   "new_wells_drilled",    # Pozos nuevos perforados / mes
    "NWCPM":   "new_wells_completed",  # Pozos nuevos completados / mes
    "NWRPM":   "wells_drilled_per_rig",# Pozos perforados por rig
    "DUCSPM":  "ducs",                 # Drilled but Uncompleted Wells (inventario real)
    # Productividad y declinación de base — petróleo
    "CONWPM":  "newwell_oil_prod",     # Producción de petróleo de pozos nuevos
    "CONWRPM": "newwell_oil_per_rig",  # ... por rig
    "COEOPPM": "existing_oil_change",  # Cambio de producción de pozos existentes (base)
    # Productividad y declinación de base — gas
    "NGNWPM":  "newwell_gas_prod",     # Producción de gas de pozos nuevos
    "NGNWRPM": "newwell_gas_per_rig",  # ... por rig
    "NGEOPPM": "existing_gas_change",  # Cambio de producción de pozos existentes (gas)
    # Precio de referencia (serie NACIONAL del STEO, no exclusiva de la Permian)
    "WTIPUUS": "wti",                  # WTI spot average
}

# ─── UNIDADES DE REFERENCIA ──────────────────────────────────────────────────
# Fuente del dato: EIA STEO. Documentadas para no mezclar magnitudes al graficar.
#   Petróleo (cuenca)      → millones de barriles/día   (M bbl/d)
#   Pozos nuevos / base    → miles de barriles/día      (k bbl/d)
#   Gas (cuenca)           → miles de millones pie³/día  (Bcf/d)
#   Gas nuevos / base      → millones de pie³/día        (MMcf/d)
#   Rigs, pozos, DUCs      → conteos
#   WTI                    → US$/bbl
UNIDADES: dict[str, str] = {
    "crude_oil_prod": "M bbl/d", "us_crude_prod": "M bbl/d", "tight_oil_prod": "M bbl/d",
    "shale_gas_prod": "Bcf/d",   "gas_marketed_prod": "Bcf/d",
    "active_rigs": "rigs", "new_wells_drilled": "pozos/mes",
    "new_wells_completed": "pozos/mes", "wells_drilled_per_rig": "pozos/rig",
    "ducs": "pozos", "newwell_oil_prod": "k bbl/d", "newwell_oil_per_rig": "k bbl/d",
    "existing_oil_change": "k bbl/d", "newwell_gas_prod": "MMcf/d",
    "newwell_gas_per_rig": "MMcf/d", "existing_gas_change": "MMcf/d",
    "wti": "US$/bbl", "completion_ratio": "ratio", "net_oil_change": "k bbl/d",
}

# ─── ERRORES Y REGISTRO DE LA CORRIDA ────────────────────────────────────────

class EIAError(Exception):
    """Falla al obtener una serie. `transitoria` = vale la pena reintentar más tarde."""

    def __init__(self, msg: str, transitoria: bool = True):
        super().__init__(msg)
        self.transitoria = transitoria


class EsquemaError(Exception):
    """La respuesta de la API no tiene la forma esperada: no se puede usar."""


_PATRON_CLAVE = re.compile(r"(api_key=)[^&\s'\"]+", re.IGNORECASE)


def _redactar(texto: object) -> str:
    """Quita la clave de cualquier texto (URLs de requests, mensajes de error)."""
    t = str(texto)
    t = _PATRON_CLAVE.sub(r"\1REDACTED", t)
    key = os.getenv("EIA_API_KEY")
    if key and len(key) >= 6:
        t = t.replace(key, "REDACTED")
    return t


def _sin_secretos(obj):
    """Copia de un payload sin campos que puedan llevar la clave (la EIA devuelve los parámetros)."""
    if isinstance(obj, dict):
        return {k: _sin_secretos(v) for k, v in obj.items() if k.lower() not in ("api_key", "apikey")}
    if isinstance(obj, list):
        return [_sin_secretos(v) for v in obj]
    return obj


def _ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _git_sha() -> Optional[str]:
    sha = os.getenv("GITHUB_SHA")
    if sha:
        return sha[:12]
    try:
        return subprocess.run(["git", "rev-parse", "--short=12", "HEAD"], capture_output=True,
                              text=True, timeout=5).stdout.strip() or None
    except Exception:
        return None


class Corrida:
    """Junta lo que pasa en la corrida y lo deja en run_log.jsonl y last_update.json,
    tanto si se publica como si se conservan los datos anteriores."""

    def __init__(self) -> None:
        self.reg = {
            "run_id": os.getenv("GITHUB_RUN_ID") or datetime.now(timezone.utc).strftime("local-%Y%m%dT%H%M%S"),
            "trigger": os.getenv("GITHUB_EVENT_NAME") or "local",
            "code_version": _git_sha(),
            "started_at": _ahora(),
            "series": {},
        }

    def serie(self, sid: str, **info) -> None:
        self.reg["series"].setdefault(sid, {}).update(info)

    def cerrar(self, resultado: str, motivo: str, **extra) -> dict:
        """resultado: published | kept_previous | failed."""
        self.reg.update(extra, outcome=resultado, reason=motivo, finished_at=_ahora())
        CARPETA_OUTPUT.mkdir(parents=True, exist_ok=True)
        lineas = RUN_LOG.read_text(encoding="utf-8").splitlines() if RUN_LOG.exists() else []
        lineas.append(json.dumps(self.reg, ensure_ascii=False, sort_keys=True))
        _escribir_atomico(RUN_LOG, "\n".join(lineas[-RUN_LOG_MAX:]) + "\n")

        previo = _leer_json(LAST_UPDATE) or {}
        lu = {
            "last_attempt": self.reg["finished_at"],
            "last_attempt_outcome": resultado,
            "last_attempt_reason": motivo,
            "last_attempt_run_id": self.reg["run_id"],
            "last_success": self.reg["finished_at"] if resultado == "published" else previo.get("last_success"),
            "last_success_run_id": self.reg["run_id"] if resultado == "published" else previo.get("last_success_run_id"),
            "last_actual_month": extra.get("last_actual") or previo.get("last_actual_month"),
            "data_fingerprint": extra.get("fingerprint") or previo.get("data_fingerprint"),
        }
        _escribir_atomico(LAST_UPDATE, json.dumps(lu, ensure_ascii=False, indent=2) + "\n")
        log.info("Registro de corrida: %s — %s", resultado, motivo)
        return self.reg


def _leer_json(p: Path) -> Optional[dict]:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _escribir_atomico(destino: Path, texto: str) -> None:
    """Escribe a un temporal y lo renombra: un corte a mitad nunca deja un archivo a medias."""
    tmp = destino.with_suffix(destino.suffix + ".tmp")
    tmp.write_text(texto, encoding="utf-8")
    os.replace(tmp, destino)


# ─── EXTRACCIÓN ──────────────────────────────────────────────────────────────

def _api_key() -> str:
    """Lee la clave de la EIA de forma perezosa (permite importar el módulo sin ella)."""
    key = os.getenv("EIA_API_KEY")
    if not key:
        raise EIAError("Falta EIA_API_KEY en .env o en los secretos del repositorio "
                       "(clave gratuita en eia.gov/opendata).", transitoria=False)
    return key


def _espera(intento: int, retry_after: Optional[str]) -> float:
    if retry_after:
        try:
            return min(float(retry_after), BACKOFF_MAX)
        except ValueError:
            pass
    return min(BACKOFF_BASE * 2 ** (intento - 1), BACKOFF_MAX) + random.uniform(0, 3)


def _descargar(series_id: str, corrida: Optional[Corrida] = None) -> dict:
    """GET a la API con reintentos solo ante fallas transitorias (timeout, conexión, 429, 5xx).

    Un 4xx distinto de 408/425/429 (clave inválida, parámetro mal formado) no se arregla
    reintentando: se corta enseguida con un error no transitorio.
    """
    params = {
        "api_key": _api_key(),
        "frequency": "monthly",
        "data[0]": "value",
        "facets[seriesId][]": series_id,
        "start": START,
        "sort[0][column]": "period",
        "sort[0][direction]": "asc",
        "length": 5000,
    }
    ultimo = "sin intentos"
    for intento in range(1, INTENTOS + 1):
        retry_after = None
        try:
            r = requests.get(f"{BASE}/{RUTA}/", params=params, timeout=(20, 120), headers=HEADERS)
            if r.status_code >= 400:
                retry_after = r.headers.get("Retry-After")
                if r.status_code not in REINTENTABLES:
                    raise EIAError(f"{series_id}: HTTP {r.status_code} (no se reintenta: revisar clave o parámetros)",
                                   transitoria=False)
                raise requests.HTTPError(f"HTTP {r.status_code}")
            try:
                payload = r.json()
            except ValueError:
                raise requests.RequestException("la respuesta no es JSON")
            if corrida:
                corrida.serie(series_id, attempts=intento)
            return payload
        except EIAError:
            if corrida:
                corrida.serie(series_id, attempts=intento)
            raise
        except requests.RequestException as e:
            ultimo = _redactar(f"{type(e).__name__}: {e}")
            log.warning("  · %s intento %d/%d falló (%s)", series_id, intento, INTENTOS, ultimo)
            if corrida:
                corrida.serie(series_id, attempts=intento, last_error=ultimo)
            if intento < INTENTOS:
                time.sleep(_espera(intento, retry_after))
    raise EIAError(f"EIA no respondió para {series_id} tras {INTENTOS} intentos: {ultimo}", transitoria=True)


def validar_payload(payload: dict, series_id: str, columna: str) -> tuple[pd.DataFrame, dict]:
    """Valida el esquema de una respuesta del STEO y la convierte en [period, <columna>].

    Fatal (EsquemaError): falta response.data, períodos que no son YYYY-MM, filas de otra
    serie, o un mismo mes con dos valores distintos. Se informa (no frena): duplicados
    exactos (se descartan), valores no numéricos (quedan nulos) y la unidad declarada.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("response"), dict):
        raise EsquemaError(f"{series_id}: la respuesta no tiene el bloque 'response'")
    resp = payload["response"]
    filas = resp.get("data")
    if not isinstance(filas, list):
        raise EsquemaError(f"{series_id}: 'response.data' no es una lista")
    info = {"rows_received": len(filas), "warnings": [_redactar(w) for w in (resp.get("warnings") or [])]}
    if not filas:
        info.update(rows=0, unit=None, description=None)
        return pd.DataFrame(columns=["period", columna]), info

    df = pd.DataFrame(filas)
    faltan = {"period", "value"} - set(df.columns)
    if faltan:
        raise EsquemaError(f"{series_id}: faltan campos {sorted(faltan)}")
    df["period"] = df["period"].astype(str)
    malos = df.loc[~df["period"].str.fullmatch(r"\d{4}-\d{2}"), "period"]
    if len(malos):
        raise EsquemaError(f"{series_id}: {len(malos)} período(s) no mensuales, p. ej. {malos.iloc[0]!r}")
    if "seriesId" in df.columns:
        otras = set(df["seriesId"].astype(str)) - {series_id}
        if otras:
            raise EsquemaError(f"{series_id}: la respuesta trae otras series: {sorted(otras)}")
    total = resp.get("total")
    try:
        if total is not None and int(total) > len(filas):
            raise EsquemaError(f"{series_id}: respuesta paginada ({len(filas)} de {total} filas)")
    except (TypeError, ValueError):
        pass

    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    info["non_numeric"] = int(df["value"].isna().sum())
    exactos = int(df.duplicated(["period", "value"]).sum())
    df = df.drop_duplicates(["period", "value"])
    conflictos = df.loc[df["period"].duplicated(keep=False), "period"].unique()
    if len(conflictos):
        raise EsquemaError(f"{series_id}: {len(conflictos)} mes(es) con valores distintos, p. ej. {conflictos[0]}")
    info["duplicates_dropped"] = exactos
    unidades = sorted(set(df["unit"].dropna().astype(str))) if "unit" in df.columns else []
    if len(unidades) > 1:
        raise EsquemaError(f"{series_id}: más de una unidad en la misma serie: {unidades}")
    info["unit"] = unidades[0] if unidades else None
    if "seriesDescription" in df.columns and df["seriesDescription"].notna().any():
        info["description"] = str(df["seriesDescription"].dropna().iloc[0])
    info["rows"] = len(df)
    info["period_min"], info["period_max"] = df["period"].min(), df["period"].max()
    out = df[["period", "value"]].rename(columns={"value": columna}).sort_values("period")
    return out.reset_index(drop=True), info


def _fetch_serie(series_id: str, columna: str, corrida: Optional[Corrida] = None) -> pd.DataFrame:
    """Devuelve una serie mensual del STEO como DataFrame [period, <columna>].

    Usa data/raw/<series_id>.json si tiene menos de CACHE_TTL_HORAS y ETL_FORCE_REFRESH
    no está activo. La caché se guarda solo si la respuesta pasa la validación de
    esquema, y sin los parámetros de la consulta, para que la clave nunca quede en disco.
    """
    cache = CARPETA_CACHE / f"{series_id}.json"
    forzar = os.getenv("ETL_FORCE_REFRESH", "").lower() in ("1", "true", "yes")
    fresca = cache.exists() and (time.time() - cache.stat().st_mtime) < CACHE_TTL_HORAS * 3600
    if fresca and not forzar:
        payload = json.loads(cache.read_text(encoding="utf-8"))
        origen = "cache"
    else:
        payload = _sin_secretos(_descargar(series_id, corrida))
        if isinstance(payload.get("response"), dict):
            payload["response"].pop("request", None)
        origen = "api"
    texto = json.dumps(payload, sort_keys=True).encode("utf-8")
    df, info = validar_payload(payload, series_id, columna)
    if origen == "api":
        cache.write_text(json.dumps(payload), encoding="utf-8")
    info.update(source=origen, payload_sha256=hashlib.sha256(texto).hexdigest()[:16], column=columna)
    if corrida:
        corrida.serie(series_id, **info)
    for w in info.get("warnings", []):
        log.warning("  %s: aviso de la API: %s", series_id, w)
    if info.get("duplicates_dropped"):
        log.warning("  %s: %d fila(s) duplicadas descartadas", series_id, info["duplicates_dropped"])
    if info.get("non_numeric"):
        log.warning("  %s: %d valor(es) no numéricos quedaron nulos", series_id, info["non_numeric"])
    if not info["rows"]:
        log.warning("%s (%s): la API no devolvió datos", series_id, columna)
    return df


def _salir_segun_antiguedad(corrida: Corrida, motivo: str, forzar_error: bool = False) -> None:
    """Cierra la corrida sin publicar y decide el código de salida.

    Sale 0 (silencioso; el dashboard sigue con los últimos datos buenos) si el
    último refresco exitoso es reciente; sale 1 (la corrida queda en rojo y
    GitHub avisa) si los datos ya superan UMBRAL_OBSOLETO_DIAS días, o si el
    problema no se arregla solo (forzar_error: clave inválida, esquema roto,
    controles fallidos). Así una caída puntual de la API no dispara falsas
    alarmas, pero un atraso real o un error de configuración sí.
    """
    meta = CARPETA_OUTPUT / "_metadata.json"
    edad = None
    try:
        ts = json.loads(meta.read_text(encoding="utf-8")).get("generado_en")
        ultimo = datetime.fromisoformat(ts)
        if ultimo.tzinfo is None:
            ultimo = ultimo.replace(tzinfo=timezone.utc)
        edad = (datetime.now(timezone.utc) - ultimo).days
    except Exception as exc:
        log.error("⛔ No se pudo leer la antigüedad de los datos (%s): se alerta por las dudas.", exc)
    obsoleto = edad is None or edad >= UMBRAL_OBSOLETO_DIAS
    falla = forzar_error or obsoleto
    corrida.cerrar("failed" if falla else "kept_previous", motivo, data_age_days=edad)
    if forzar_error:
        log.error("⛔ %s. Se conservan los datos publicados y la corrida falla para alertar.", motivo)
        sys.exit(1)
    if obsoleto:
        log.error("⛔ Datos obsoletos: %s días sin refresco exitoso (umbral %d). "
                  "Se falla a propósito para alertar.", edad, UMBRAL_OBSOLETO_DIAS)
        sys.exit(1)
    log.warning("%s, pero los datos tienen %d día(s) (< %d): se conservan y la corrida termina OK.",
                motivo, edad, UMBRAL_OBSOLETO_DIAS)
    sys.exit(0)


def extraer(corrida: Corrida) -> pd.DataFrame:
    """Descarga y une todas las series de SERIES en un tablero ancho por período.

    Si la EIA no responde (tras los reintentos), o una respuesta no pasa la validación
    de esquema, no se escribe un tablero parcial: se conservan los datos publicados.
    """
    log.info("EXTRACCIÓN — %d series del STEO Permian (%s → hoy)", len(SERIES), START)
    tablero: Optional[pd.DataFrame] = None
    for sid, col in tqdm(SERIES.items(), desc="Series", unit="serie"):
        try:
            df = _fetch_serie(sid, col, corrida)
        except EIAError as e:
            msg = _redactar(e)
            corrida.serie(sid, error=msg)
            log.warning("No se pudo traer la serie %s: %s", sid, msg)
            _salir_segun_antiguedad(corrida, f"EIA no disponible ({sid})" if e.transitoria
                                    else f"Error no transitorio de la API ({sid}): {msg}",
                                    forzar_error=not e.transitoria)
        except EsquemaError as e:
            corrida.serie(sid, error=str(e))
            _salir_segun_antiguedad(corrida, f"Esquema inesperado en la respuesta: {e}", forzar_error=True)
        tablero = df if tablero is None else tablero.merge(df, on="period", how="outer")
    if tablero is None or tablero.empty:
        _salir_segun_antiguedad(corrida, "Extracción vacía desde la EIA")
    return tablero.sort_values("period").reset_index(drop=True)

# ─── TRANSFORMACIÓN ──────────────────────────────────────────────────────────

def transformar(df: pd.DataFrame, pasos: Optional[list] = None) -> pd.DataFrame:
    """Normaliza el período, agrega métricas derivadas y el estado de cada mes.

    Cada paso queda en `pasos` (filas antes/después, columnas tocadas, fórmula).
    """
    pasos = pasos if pasos is not None else []
    log.info("TRANSFORMACIÓN — normalizando período y derivando métricas")
    df = df.copy()
    n0 = len(df)
    df["period"] = pd.PeriodIndex(df["period"].astype(str), freq="M").to_timestamp()
    pasos.append({"step": "normalize_period", "rows_in": n0, "rows_out": len(df), "columns": ["period"],
                  "detail": "YYYY-MM → first day of month (timestamp)"})

    # Ratio de completación: porción de lo perforado que efectivamente se completa.
    if {"new_wells_completed", "new_wells_drilled"} <= set(df.columns):
        df["completion_ratio"] = (df["new_wells_completed"] / df["new_wells_drilled"]).round(3)
        pasos.append({"step": "derive", "rows_in": len(df), "rows_out": len(df), "columns": ["completion_ratio"],
                      "detail": "round(new_wells_completed / new_wells_drilled, 3)"})
        log.info("  + completion_ratio")

    # Balance neto de petróleo: pozos nuevos (+) contra declinación de la base (−).
    # Positivo ⇒ los pozos nuevos superan la caída natural y la cuenca crece.
    if {"newwell_oil_prod", "existing_oil_change"} <= set(df.columns):
        df["net_oil_change"] = df["newwell_oil_prod"] + df["existing_oil_change"]
        pasos.append({"step": "derive", "rows_in": len(df), "rows_out": len(df), "columns": ["net_oil_change"],
                      "detail": "newwell_oil_prod + existing_oil_change"})
        log.info("  + net_oil_change (pozos nuevos + cambio de base)")

    # Estado de cada mes: actual / estimate / forecast (ver quality.estado_datos).
    df["data_status"] = quality.estado_datos(df)
    cuenta = df["data_status"].value_counts().to_dict()
    pasos.append({"step": "classify", "rows_in": len(df), "rows_out": len(df), "columns": ["data_status"],
                  "detail": (f"forecast = after the last month with active_rigs; estimate = the "
                             f"{quality.MESES_ESTIMADOS} most recent actual months; actual = earlier"),
                  "counts": cuenta})
    log.info("  + data_status %s", cuenta)
    return df

# ─── VALIDACIÓN / CALIDAD ────────────────────────────────────────────────────

def validar(df: pd.DataFrame) -> pd.DataFrame:
    """Perfil por columna: cobertura, nulos, rango. Registra avisos."""
    log.info("VALIDACIÓN — perfil por serie")
    filas = []
    for col in df.columns:
        if col in ("period", "data_status"):
            continue
        s = df[col]
        no_nulos = int(s.notna().sum())
        cobertura = round(100 * no_nulos / len(df), 1) if len(df) else 0.0
        filas.append({
            "columna": col,
            "unidad": UNIDADES.get(col, "?"),
            "filas": no_nulos,
            "cobertura_pct": cobertura,
            "nulos": int(s.isna().sum()),
            "min": None if s.dropna().empty else round(float(s.min()), 3),
            "max": None if s.dropna().empty else round(float(s.max()), 3),
        })
        if cobertura < 50:
            log.warning("  cobertura baja en %s: %.1f %%", col, cobertura)
    calidad = pd.DataFrame(filas)
    faltantes = [s for s, c in SERIES.items() if c not in df.columns]
    if faltantes:
        log.warning("  series ausentes en el tablero: %s", ", ".join(faltantes))
    return calidad

# ─── PERSISTENCIA ────────────────────────────────────────────────────────────

def _ultimo_mes_real(df: pd.DataFrame) -> Optional[str]:
    """Último período con rigs cargados: la actividad no se pronostica, la producción sí."""
    if "active_rigs" in df.columns and df["active_rigs"].notna().any():
        return df.loc[df["active_rigs"].notna(), "period"].max().strftime("%Y-%m")
    return None


def _linaje(corrida: Corrida) -> list[dict]:
    """Origen de cada columna: serie EIA, unidad declarada y esperada, filas, caché o API, hash."""
    out = []
    for sid, col in SERIES.items():
        i = corrida.reg["series"].get(sid, {})
        out.append({"column": col, "eia_series": sid, "description": i.get("description"),
                    "unit_expected": UNIDADES.get(col), "unit_reported": i.get("unit"),
                    "rows": i.get("rows"), "period_min": i.get("period_min"), "period_max": i.get("period_max"),
                    "source": i.get("source"), "attempts": i.get("attempts"),
                    "duplicates_dropped": i.get("duplicates_dropped"), "non_numeric": i.get("non_numeric"),
                    "payload_sha256": i.get("payload_sha256")})
    for col, f in (("completion_ratio", "round(new_wells_completed / new_wells_drilled, 3)"),
                   ("net_oil_change", "newwell_oil_prod + existing_oil_change"),
                   ("data_status", "quality.estado_datos(): actual / estimate / forecast")):
        out.append({"column": col, "derived_from": f, "unit_expected": UNIDADES.get(col)})
    return out


def generar_metadata(df: pd.DataFrame, calidad: pd.DataFrame, chequeos: Optional[list] = None,
                     corrida: Optional[Corrida] = None, pasos: Optional[list] = None,
                     huella: Optional[str] = None) -> dict:
    """Escribe _metadata.json con la trazabilidad de la publicación (fuente, rango, linaje, calidad)."""
    est = df.get("data_status")
    def _rango(e):
        if est is None or not (est == e).any():
            return None
        p = df.loc[est == e, "period"]
        return {"from": p.min().strftime("%Y-%m"), "to": p.max().strftime("%Y-%m"), "months": int(len(p))}
    meta = {
        "generado_en": _ahora(),
        "data_fingerprint": huella,
        "fuente": "EIA API v2 — Short-Term Energy Outlook (STEO)",
        "run_id": corrida.reg["run_id"] if corrida else None,
        "code_version": corrida.reg["code_version"] if corrida else _git_sha(),
        "series": len(SERIES),
        "filas": len(df),
        "periodo_min": df["period"].min().strftime("%Y-%m"),
        "periodo_max": df["period"].max().strftime("%Y-%m"),
        "ultimo_mes_real": _ultimo_mes_real(df),
        "estado_datos": {
            "actual": _rango("actual"), "estimate": _rango("estimate"), "forecast": _rango("forecast"),
            "convencion": (f"forecast: months after the last month with active_rigs (EIA forecast). "
                           f"estimate: the {quality.MESES_ESTIMADOS} most recent actual months — a conservative "
                           f"convention, not an EIA label: survey-based monthly reports lag ~2 months and "
                           f"STEO fills those months with estimates. actual: earlier months."),
        },
        "unidades": UNIDADES,
        "linaje": _linaje(corrida) if corrida else [],
        "transformaciones": pasos or [],
        "calidad": calidad.to_dict(orient="records"),
        "controles": chequeos or [],
    }
    _escribir_atomico(CARPETA_OUTPUT / "_metadata.json", json.dumps(meta, ensure_ascii=False, indent=2))
    log.info("  + _metadata.json (último mes real: %s)", meta["ultimo_mes_real"])
    return meta


def guardar(df: pd.DataFrame, calidad: pd.DataFrame, chequeos: Optional[list] = None,
            corrida: Optional[Corrida] = None, pasos: Optional[list] = None) -> dict:
    """Persiste el tablero ancho (csv + parquet, escritura atómica) y la metadata reproducible."""
    csv = CARPETA_OUTPUT / "permian.csv"
    _escribir_atomico(csv, df.to_csv(index=False))
    # La huella se calcula sobre el CSV escrito, que es lo que leen export_web.py e intelligence.py
    # (releer floats puede variar en 1 ULP y cambiar un redondeo).
    from intelligence import fingerprint
    huella = fingerprint(pd.read_csv(csv))
    try:
        pq = CARPETA_OUTPUT / "permian.parquet"
        tmp = pq.with_suffix(".parquet.tmp")
        df.to_parquet(tmp, index=False)
        os.replace(tmp, pq)
        # El parquet debe ser el mismo tablero que el CSV.
        back = pd.read_parquet(pq)
        if back.shape != df.shape or list(back.columns) != list(df.columns):
            log.warning("parquet y CSV difieren en forma (%s vs %s)", back.shape, df.shape)
    except Exception as e:                                   # pragma: no cover
        log.warning("no se pudo escribir parquet (%s); queda el CSV", e)
    meta = generar_metadata(df, calidad, chequeos, corrida, pasos, huella)
    log.info("PERSISTENCIA — %d filas → %s", len(df), csv)
    return meta

# ─── ORQUESTACIÓN ────────────────────────────────────────────────────────────

def configurar_logs() -> None:
    """Consola + logs/etl.log (archivo no versionado; el workflow lo sube como artefacto)."""
    CARPETA_LOGS.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s  %(levelname)-8s  %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for h in list(root.handlers):
        root.removeHandler(h)
    for h in (logging.StreamHandler(sys.stdout), logging.FileHandler(CARPETA_LOGS / "etl.log", encoding="utf-8")):
        h.setFormatter(fmt)
        root.addHandler(h)
    logging.getLogger("urllib3").setLevel(logging.WARNING)   # sus logs incluyen la URL con la clave


def main() -> None:
    configurar_logs()
    for c in (CARPETA_CACHE, CARPETA_OUTPUT, CARPETA_REF):
        c.mkdir(parents=True, exist_ok=True)
    corrida = Corrida()

    df = extraer(corrida)
    pasos = [{"step": "extract_merge", "rows_in": None, "rows_out": len(df),
              "columns": list(SERIES.values()), "detail": f"{len(SERIES)} STEO series outer-joined on period"}]
    df = transformar(df, pasos)
    calidad = validar(df)

    # Referencias para los controles: versión publicada anterior y unidades fijadas.
    csv_prev = CARPETA_OUTPUT / "permian.csv"
    previo = pd.read_csv(csv_prev, parse_dates=["period"]) if csv_prev.exists() else None
    unidades = {sid: i["unit"] for sid, i in corrida.reg["series"].items() if i.get("unit")}
    ref = (_leer_json(UNIDADES_REF) or {}).get("units")

    # Controles de integridad: si algo está roto NO se escribe nada nuevo; se
    # conservan los últimos datos buenos y la corrida falla para alertar.
    chequeos = quality.controles(df, previo=previo, unidades=unidades, unidades_ref=ref)
    for c in chequeos:
        nivel = {"pass": logging.INFO, "warn": logging.WARNING, "fail": logging.ERROR}[c["estado"]]
        log.log(nivel, "  control %-5s %s — %s", c["estado"], c["nombre"], c["detalle"])
    resumen = quality.resumen(chequeos)
    corrida.reg["checks"] = {"status": resumen, "fail": [c["id"] for c in chequeos if c["estado"] == "fail"],
                             "warn": [c["id"] for c in chequeos if c["estado"] == "warn"]}
    if resumen == "fail":
        _salir_segun_antiguedad(corrida, "Los controles de calidad fallaron: "
                                + ", ".join(corrida.reg["checks"]["fail"]), forzar_error=True)

    meta = guardar(df, calidad, chequeos, corrida, pasos)
    if unidades and not ref:
        _escribir_atomico(UNIDADES_REF, json.dumps(
            {"recorded_at": _ahora(), "note": "Units reported by the EIA API at first recording. "
             "A change fails the 'unidades' check; update this file only after reviewing the source.",
             "units": unidades}, ensure_ascii=False, indent=2) + "\n")
        log.info("  + %s (referencia de unidades fijada)", UNIDADES_REF)

    corrida.cerrar("published", f"{len(df)} rows, checks {resumen}", rows=len(df),
                   last_actual=_ultimo_mes_real(df), fingerprint=meta["data_fingerprint"])

    cols = [c for c in ["period", "crude_oil_prod", "active_rigs", "ducs", "data_status"] if c in df.columns]
    log.info("Listo. Últimas filas reales:\n%s",
             df.loc[df["data_status"] != "forecast", cols].tail(6).to_string(index=False))


if __name__ == "__main__":
    main()
