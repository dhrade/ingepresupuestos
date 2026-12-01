# SPDX-License-Identifier: GPL-3.0-or-later
"""Modelo y validación de rubros compuestos para la biblioteca APU Ecuador.

Este módulo no contiene precios ni rendimientos oficiales. Valida registros
importados o personalizados y conserva fuente, vigencia y clasificación.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any

from ingepresupuestos import api

TIPOS_RECURSO = ("MAT", "MO", "EQ", "SC")
CLASIFICACIONES = ("oficial", "referencial", "personalizada")
MAX_RUBROS = 5000
MAX_COMPONENTES = 500
MAX_JSON = 2_000_000


def _texto(valor: Any, limite: int, campo: str, obligatorio: bool = True) -> str:
    if not isinstance(valor, str):
        valor = "" if valor is None else str(valor)
    valor = valor.strip()
    if obligatorio and not valor:
        raise api.ErrorComplemento(f"El campo {campo} es obligatorio.")
    if len(valor) > limite:
        raise api.ErrorComplemento(f"El campo {campo} supera {limite} caracteres.")
    return valor


def _numero(valor: Any, campo: str, minimo: float = 0.0,
            maximo: float = 1_000_000_000.0) -> float:
    if isinstance(valor, bool):
        raise api.ErrorComplemento(f"El campo {campo} debe ser numérico.")
    try:
        numero = float(valor)
    except (TypeError, ValueError, OverflowError):
        raise api.ErrorComplemento(f"El campo {campo} debe ser numérico.") from None
    if not math.isfinite(numero) or not minimo <= numero <= maximo:
        raise api.ErrorComplemento(
            f"El campo {campo} debe estar entre {minimo:g} y {maximo:g}."
        )
    return numero


def validar_componente(fila: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(fila, dict):
        raise api.ErrorComplemento("Cada componente del rubro debe ser un objeto.")
    tipo = _texto(fila.get("tipo"), 2, "tipo").upper()
    if tipo not in TIPOS_RECURSO:
        raise api.ErrorComplemento("Tipo de componente no válido; usa MAT, MO, EQ o SC.")
    clasificacion = _texto(fila.get("clasificacion"), 20, "clasificación").lower()
    if clasificacion not in CLASIFICACIONES:
        raise api.ErrorComplemento(
            "La clasificación debe ser oficial, referencial o personalizada."
        )
    return {
        "tipo": tipo,
        "codigo": _texto(fila.get("codigo"), 80, "código"),
        "descripcion": _texto(fila.get("descripcion"), 300, "descripción"),
        "unidad": _texto(fila.get("unidad"), 40, "unidad"),
        "cantidad": _numero(fila.get("cantidad"), "cantidad"),
        "precio": _numero(fila.get("precio"), "precio"),
        "cuadrilla": _numero(fila.get("cuadrilla", 0), "cuadrilla"),
        "fuente": _texto(fila.get("fuente"), 500, "fuente"),
        "vigencia": _texto(fila.get("vigencia"), 40, "vigencia"),
        "clasificacion": clasificacion,
    }


def validar_rubro(fila: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(fila, dict):
        raise api.ErrorComplemento("Cada rubro debe ser un objeto.")
    componentes = fila.get("componentes")
    if not isinstance(componentes, list) or not 1 <= len(componentes) <= MAX_COMPONENTES:
        raise api.ErrorComplemento(
            f"El rubro debe contener entre 1 y {MAX_COMPONENTES} componentes."
        )
    codigo = _texto(fila.get("codigo"), 80, "código del rubro")
    vistos = set()
    salida = []
    for componente in componentes:
        dato = validar_componente(componente)
        clave = (dato["tipo"], dato["codigo"].casefold())
        if clave in vistos:
            raise api.ErrorComplemento(
                f"El componente {dato['codigo']} está duplicado dentro del rubro."
            )
        vistos.add(clave)
        salida.append(dato)
    rendimiento = _numero(fila.get("rendimiento"), "rendimiento", 0.000001)
    return {
        "codigo": codigo,
        "descripcion": _texto(fila.get("descripcion"), 300, "descripción del rubro"),
        "unidad": _texto(fila.get("unidad"), 40, "unidad del rubro"),
        "especialidad": _texto(fila.get("especialidad", "general"), 100, "especialidad"),
        "rendimiento": rendimiento,
        "jornada_horas": _numero(fila.get("jornada_horas", 8), "jornada", 1, 24),
        "fuente": _texto(fila.get("fuente"), 500, "fuente del rendimiento"),
        "vigencia": _texto(fila.get("vigencia"), 40, "vigencia del rendimiento"),
        "clasificacion": _texto(fila.get("clasificacion"), 20, "clasificación").lower(),
        "componentes": salida,
    } | _validar_clasificacion(fila.get("clasificacion"))


def _validar_clasificacion(valor: Any) -> dict[str, str]:
    clasificacion = _texto(valor, 20, "clasificación").lower()
    if clasificacion not in CLASIFICACIONES:
        raise api.ErrorComplemento(
            "La clasificación del rubro debe ser oficial, referencial o personalizada."
        )
    return {"clasificacion": clasificacion}


def validar_biblioteca(datos: Any) -> dict[str, Any]:
    if not isinstance(datos, dict) or datos.get("pais_iso") != "EC":
        raise api.ErrorComplemento("La biblioteca no corresponde al país Ecuador.")
    rubros = datos.get("rubros")
    if not isinstance(rubros, list) or len(rubros) > MAX_RUBROS:
        raise api.ErrorComplemento(f"La biblioteca admite hasta {MAX_RUBROS} rubros.")
    salida, codigos = [], set()
    for fila in rubros:
        rubro = validar_rubro(fila)
        clave = rubro["codigo"].casefold()
        if clave in codigos:
            raise api.ErrorComplemento(f"El código de rubro {rubro['codigo']} está duplicado.")
        codigos.add(clave)
        salida.append(rubro)
    return {
        "pais_iso": "EC",
        "esquema": 1,
        "rubros": salida,
    }


def leer_json(contenido: str | bytes) -> dict[str, Any]:
    if isinstance(contenido, bytes):
        try:
            contenido = contenido.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise api.ErrorComplemento("La biblioteca debe estar codificada en UTF-8.") from None
    if not isinstance(contenido, str) or len(contenido.encode("utf-8")) > MAX_JSON:
        raise api.ErrorComplemento("El archivo de rubros supera el límite de 2 MB.")
    try:
        datos = json.loads(contenido)
    except (ValueError, TypeError, RecursionError):
        raise api.ErrorComplemento("El archivo de rubros no contiene JSON válido.") from None
    return validar_biblioteca(datos)


def snapshot_rubro(rubro: dict[str, Any]) -> dict[str, Any]:
    """Crea una copia inmutable por valor para guardar con el presupuesto."""
    validado = validar_rubro(rubro)
    return json.loads(json.dumps(validado, ensure_ascii=False, allow_nan=False))


def recursos_api(rubro: dict[str, Any]) -> list[api.RecursoAPU]:
    """Convierte una composición validada a recursos aceptados por API v4."""
    validado = validar_rubro(rubro)
    return [
        api.RecursoAPU(
            codigo=f"EC-{componente['tipo']}-{componente['codigo']}",
            descripcion=componente["descripcion"],
            tipo=componente["tipo"],
            unidad=componente["unidad"],
            precio=componente["precio"],
            cantidad=componente["cantidad"],
            cuadrilla=componente["cuadrilla"],
        )
        for componente in validado["componentes"]
    ]


def combinar_biblioteca(actual: dict[str, Any], importada: dict[str, Any]) -> dict[str, Any]:
    """Actualiza por código sin borrar rubros que no estén en el archivo importado."""
    base = validar_biblioteca(actual)
    nueva = validar_biblioteca(importada)
    por_codigo = {x["codigo"].casefold(): x for x in base["rubros"]}
    for rubro in nueva["rubros"]:
        por_codigo[rubro["codigo"].casefold()] = rubro
    if len(por_codigo) > MAX_RUBROS:
        raise api.ErrorComplemento(f"La biblioteca supera {MAX_RUBROS} rubros.")
    return {"pais_iso": "EC", "esquema": 1, "rubros": list(por_codigo.values())}
