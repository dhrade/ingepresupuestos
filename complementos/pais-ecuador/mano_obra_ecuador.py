# SPDX-License-Identifier: GPL-3.0-or-later
"""Modelo verificable de costos de mano de obra para Ecuador.

No incluye tablas sectoriales inventadas. Las categorías y remuneraciones se
importan con fuente y vigencia; los parámetros legales llevan versión y fuente.
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
from datetime import date, datetime
from typing import Any

from ingepresupuestos import api

ESQUEMA = 1
MAX_JSON = 2_000_000
SBU_2026 = 482.0
PARAMETROS_2026 = {
    "sbu": SBU_2026,
    "aporte_patronal_iess_pct": 11.15,
    "contribuciones_adicionales_pct": 1.0,
    "fuente_contribuciones_adicionales": "Contribución del 1% sobre planillas; Disposición General Décima Primera del Código Orgánico Monetario y Financiero; reflejada en tabla CAMICON 2026",
    "url_contribuciones_adicionales": "https://vigente.ec/norma/comyf/dg-11",
    "fondo_reserva_pct": 8.33,
    "decimo_tercero_meses": 12.0,
    "decimo_cuarto_meses": 12.0,
    "vacaciones_meses": 24.0,
    "fuente_sbu": "Acuerdo Ministerial MDT-2025-195, art. único; vigente desde 01-01-2026",
    "url_sbu": "https://www.trabajo.gob.ec/wp-content/uploads/downloads/2026/01/ACUERDO-MINISTERIAL-MDT-2025-195.pdf",
    "fuente_iess": "IESS: aporte patronal 11,15%; verificar régimen y base aplicables",
    "url_iess": "https://www.iess.gob.ec/es/web/afiliado/servicios-y-prestaciones",
    "fuente_fondo_reserva": "IESS: 8,33% desde que cumple más de un año con el mismo empleador",
    "url_fondo_reserva": "https://www.iess.gob.ec/web/afiliado/fondos-de-reserva",
    "dias_productivos_anuales": 234.0,
    "fuente_dias_productivos": "Tabla de salarios mínimos por ley 2026, CAMICON; jornal real y costo horario",
    "url_tabla_sectorial": "https://camicon.ec/web/download/salarios-minimos-sectoriales-camicon-2026/",
    "vigencia": "2026-01-01",
}


def _texto(v: Any, campo: str, maximo: int = 500) -> str:
    if not isinstance(v, str) or not v.strip() or len(v.strip()) > maximo:
        raise api.ErrorComplemento(f"El campo {campo} es obligatorio y admite hasta {maximo} caracteres.")
    return v.strip()


def _num(v: Any, campo: str, minimo: float = 0, maximo: float = 1e9) -> float:
    if isinstance(v, bool):
        raise api.ErrorComplemento(f"{campo}: valor numérico no válido.")
    try:
        n = float(v)
    except (TypeError, ValueError, OverflowError):
        raise api.ErrorComplemento(f"{campo}: valor numérico no válido.") from None
    if not math.isfinite(n) or not minimo <= n <= maximo:
        raise api.ErrorComplemento(f"{campo}: debe estar entre {minimo:g} y {maximo:g}.")
    return n


def validar_trabajador(d: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(d, dict):
        raise api.ErrorComplemento("Cada categoría laboral debe ser un objeto.")
    clas = _texto(d.get("clasificacion"), "clasificación", 20).lower()
    if clas not in ("oficial", "referencial", "personalizada"):
        raise api.ErrorComplemento("Clasificación inválida: oficial, referencial o personalizada.")
    salario = _num(d.get("remuneracion_mensual"), "remuneración mensual", 0.01)
    return {
        "codigo": _texto(d.get("codigo"), "código", 80),
        "categoria": _texto(d.get("categoria"), "categoría", 120),
        "ocupacion": _texto(d.get("ocupacion"), "ocupación", 160),
        "remuneracion_mensual": salario,
        "clasificacion": clas,
        "fuente": _texto(d.get("fuente"), "fuente"),
        "vigencia_desde": _texto(d.get("vigencia_desde"), "vigencia desde", 20),
        "vigencia_hasta": str(d.get("vigencia_hasta") or "").strip()[:20],
        "observaciones": str(d.get("observaciones") or "").strip()[:1000],
    }


def validar_catalogo(d: Any) -> dict[str, Any]:
    if not isinstance(d, dict) or d.get("pais_iso") != "EC":
        raise api.ErrorComplemento("El catálogo laboral no corresponde a Ecuador.")
    filas = d.get("trabajadores")
    if not isinstance(filas, list) or len(filas) > 5000:
        raise api.ErrorComplemento("El catálogo admite hasta 5.000 categorías laborales.")
    salida, vistos = [], set()
    for fila in filas:
        t = validar_trabajador(fila)
        clave = t["codigo"].casefold()
        if clave in vistos:
            raise api.ErrorComplemento(f"Código laboral duplicado: {t['codigo']}.")
        vistos.add(clave)
        salida.append(t)
    return {"pais_iso": "EC", "esquema": ESQUEMA, "trabajadores": salida}


def leer_csv(contenido: bytes | str) -> dict[str, Any]:
    if isinstance(contenido, bytes):
        try:
            contenido = contenido.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise api.ErrorComplemento("El CSV laboral debe estar codificado en UTF-8.") from None
    if not isinstance(contenido, str) or len(contenido.encode("utf-8")) > MAX_JSON:
        raise api.ErrorComplemento("El archivo laboral supera 2 MB.")
    try:
        lector = csv.DictReader(io.StringIO(contenido))
        requeridas = {"codigo", "categoria", "ocupacion", "remuneracion_mensual",
                      "clasificacion", "fuente", "vigencia_desde"}
        if not lector.fieldnames or not requeridas.issubset(set(lector.fieldnames)):
            raise api.ErrorComplemento("CSV: faltan columnas obligatorias: " + ", ".join(sorted(requeridas)))
        filas = list(lector)
    except csv.Error:
        raise api.ErrorComplemento("El CSV laboral no tiene un formato válido.") from None
    if len(filas) > 5000:
        raise api.ErrorComplemento("El CSV admite hasta 5.000 registros.")
    return validar_catalogo({"pais_iso": "EC", "trabajadores": filas})


def combinar(actual: dict[str, Any], nuevo: dict[str, Any]) -> dict[str, Any]:
    a, b = validar_catalogo(actual), validar_catalogo(nuevo)
    filas = {x["codigo"].casefold(): x for x in a["trabajadores"]}
    for x in b["trabajadores"]:
        filas[x["codigo"].casefold()] = x
    if len(filas) > 5000:
        raise api.ErrorComplemento("El catálogo laboral supera 5.000 registros.")
    return {"pais_iso": "EC", "esquema": ESQUEMA, "trabajadores": list(filas.values())}


def calcular(remuneracion_mensual: float, *, sbu: float = SBU_2026,
             aporte_patronal_pct: float = 11.15, contribuciones_adicionales_pct: float = 1.0,
             fondo_reserva: bool = False,
             fondo_reserva_pct: float = 8.33, jornada_horas: float = 8.0,
             dias_productivos_anuales: float = 234.0) -> dict[str, float]:
    """Costo referencial por hora normal; no sustituye liquidación de nómina.

    Décimos y vacaciones se provisionan por separado. Fondo de reserva solo
    se incluye si el trabajador cumplió más de un año con el mismo empleador.
    """
    sueldo = _num(remuneracion_mensual, "remuneración mensual", 0.01)
    base_sbu = _num(sbu, "SBU", 0.01)
    iess_pct = _num(aporte_patronal_pct, "aporte patronal IESS", 0, 30)
    adicionales_pct = _num(contribuciones_adicionales_pct, "contribuciones adicionales", 0, 10)
    fr_pct = _num(fondo_reserva_pct, "fondo de reserva", 0, 20)
    horas_dia = _num(jornada_horas, "jornada diaria", 1, 24)
    dias = _num(dias_productivos_anuales, "días productivos anuales", 1, 366)
    decimo_tercero_anual = sueldo
    decimo_cuarto_anual = base_sbu
    vacaciones_mensual = sueldo / 24
    aporte_iess_anual = sueldo * 12 * iess_pct / 100
    contribuciones_adicionales_anual = sueldo * 12 * adicionales_pct / 100
    fondo_anual = sueldo * 12 * fr_pct / 100 if fondo_reserva else 0.0
    remuneracion_anual = sueldo * 12
    costo_anual = remuneracion_anual + decimo_tercero_anual + decimo_cuarto_anual + aporte_iess_anual + contribuciones_adicionales_anual + fondo_anual
    horas_anuales = dias * horas_dia
    hora = costo_anual / horas_anuales
    return {
        "remuneracion_mensual": sueldo,
        "decimo_tercero_mensual": decimo_tercero_anual / 12,
        "decimo_cuarto_mensual": decimo_cuarto_anual / 12,
        "vacaciones_mensual_informativo": vacaciones_mensual,
        "aporte_patronal_iess_mensual": aporte_iess_anual / 12,
        "contribuciones_adicionales_mensual": contribuciones_adicionales_anual / 12,
        "fondo_reserva_mensual": fondo_anual / 12,
        "remuneracion_anual": remuneracion_anual,
        "costo_laboral_anual": costo_anual,
        "costo_laboral_mensual": costo_anual / 12,
        "dias_productivos_anuales": dias,
        "horas_productivas_anuales": horas_anuales,
        "costo_hora_normal": hora,
        "costo_jornada": hora * horas_dia,
        "hora_suplementaria_referencial": sueldo / 240 * 1.5,
        "hora_extraordinaria_referencial": sueldo / 240 * 2.0,
    }



def _fecha_iso(valor: str, etiqueta: str) -> date:
    texto = str(valor or "").strip()
    for formato in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            pass
    raise api.ErrorComplemento(
        f"{etiqueta}: usa YYYY-MM-DD o DD/MM/YYYY (también se acepta DD-MM-YYYY)."
    )


def vigente_en_fecha(trabajador: dict[str, Any], fecha_costos: str) -> bool:
    """Comprueba vigencia inclusiva; admite fecha ISO o formatos habituales."""
    t = validar_trabajador(trabajador)
    fecha = _fecha_iso(fecha_costos, "Fecha de costos del proyecto")
    desde = _fecha_iso(t["vigencia_desde"], f"Vigencia inicial de {t['codigo']}")
    hasta = (_fecha_iso(t["vigencia_hasta"], f"Vigencia final de {t['codigo']}")
             if t["vigencia_hasta"] else None)
    if hasta is not None and hasta < desde:
        raise api.ErrorComplemento(
            f"La vigencia de {t['codigo']} termina antes de comenzar."
        )
    return desde <= fecha and (hasta is None or fecha <= hasta)


def recurso_apu(trabajador: dict[str, Any], resultado: dict[str, float],
                cuadrilla: float) -> api.RecursoAPU:
    """Construye una línea MO por hora: el núcleo deriva hh/unidad desde cuadrilla y rendimiento."""
    t = validar_trabajador(trabajador)
    n = _num(cuadrilla, "cuadrilla", 0.0001, 1000)
    fecha_codigo = re.sub(r"[^0-9]", "", t["vigencia_desde"])[:8]
    codigo_base = re.sub(r"[^A-Z0-9_-]", "-", t["codigo"].upper()).strip("-_")
    precio_hora = _num(resultado["costo_hora_normal"], "costo horario", 0)
    # El precio integra el código para no reutilizar un precio antiguo del proyecto
    # cuando se corrige el salario o cambia un parámetro con la misma vigencia.
    precio_codigo = str(int(round(precio_hora * 10000)))
    codigo = f"EC-MO-{codigo_base}-{fecha_codigo}-{precio_codigo}"[:80]
    descripcion = f"{t['ocupacion']} — {t['categoria']} (vigencia {t['vigencia_desde']})"
    return api.RecursoAPU(
        codigo=codigo,
        descripcion=descripcion[:300],
        tipo="MO",
        unidad="hh",
        precio=precio_hora,
        cantidad=0.0,
        cuadrilla=n,
    )


def snapshot(trabajador: dict[str, Any], resultado: dict[str, float],
             parametros: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "trabajador": validar_trabajador(trabajador),
        "parametros": dict(parametros or PARAMETROS_2026),
        "calculo": dict(resultado),
    }
