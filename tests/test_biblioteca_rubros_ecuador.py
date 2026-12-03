# SPDX-License-Identifier: GPL-3.0-or-later
"""Pruebas de la biblioteca de rubros compuestos Ecuador."""
import importlib.util
from pathlib import Path

import pytest

RAIZ = Path(__file__).parents[1]
RUTA = RAIZ / "complementos" / "pais-ecuador" / "biblioteca_rubros.py"
spec = importlib.util.spec_from_file_location("biblioteca_rubros_ec", RUTA)
biblioteca = importlib.util.module_from_spec(spec)
spec.loader.exec_module(biblioteca)


def componente(codigo="MAT-001", tipo="MAT"):
    return {
        "tipo": tipo, "codigo": codigo, "descripcion": "Cemento",
        "unidad": "saco", "cantidad": 2, "precio": 8.5,
        "cuadrilla": 0, "fuente": "Proveedor local",
        "vigencia": "2026-11", "clasificacion": "referencial",
    }


def rubro(codigo="EC-001"):
    return {
        "codigo": codigo, "descripcion": "Hormigón simple",
        "unidad": "m3", "especialidad": "estructuras",
        "rendimiento": 8, "jornada_horas": 8,
        "fuente": "Medición propia", "vigencia": "2026-11",
        "clasificacion": "personalizada",
        "componentes": [componente(), componente("EQ-001", "EQ")],
    }


def test_valida_rubro_compuesto_y_preserva_fuente_vigencia():
    validado = biblioteca.validar_rubro(rubro())
    assert validado["codigo"] == "EC-001"
    assert validado["rendimiento"] == 8
    assert validado["componentes"][0]["fuente"] == "Proveedor local"
    assert validado["componentes"][0]["clasificacion"] == "referencial"


def test_rechaza_componente_duplicado_y_rendimiento_cero():
    duplicado = rubro()
    duplicado["componentes"].append(componente())
    with pytest.raises(Exception, match="duplicado"):
        biblioteca.validar_rubro(duplicado)
    sin_rendimiento = rubro()
    sin_rendimiento["rendimiento"] = 0
    with pytest.raises(Exception, match="rendimiento"):
        biblioteca.validar_rubro(sin_rendimiento)


def test_importacion_json_actualiza_por_codigo_sin_borrar_otros():
    actual = {"pais_iso": "EC", "rubros": [rubro("A"), rubro("B")]}
    importada = {"pais_iso": "EC", "rubros": [rubro("A")]}
    importada["rubros"][0]["descripcion"] = "Hormigón actualizado"
    combinado = biblioteca.combinar_biblioteca(actual, importada)
    assert len(combinado["rubros"]) == 2
    por_codigo = {x["codigo"]: x for x in combinado["rubros"]}
    assert por_codigo["A"]["descripcion"] == "Hormigón actualizado"
    assert por_codigo["B"]["descripcion"] == "Hormigón simple"


def test_snapshot_es_independiente_y_recursos_se_convierten_a_api_v4():
    origen = rubro()
    copia = biblioteca.snapshot_rubro(origen)
    copia["componentes"][0]["precio"] = 99
    assert origen["componentes"][0]["precio"] == 8.5
    recursos = biblioteca.recursos_api(origen)
    assert len(recursos) == 2
    assert recursos[0].codigo == "EC-MAT-MAT-001"
    assert recursos[0].precio == 8.5
    assert recursos[1].tipo == "EQ"


def test_json_rechaza_pais_distinto_y_datos_malformados():
    with pytest.raises(Exception, match="Ecuador"):
        biblioteca.leer_json('{"pais_iso":"PE","rubros":[]}')
    with pytest.raises(Exception, match="JSON"):
        biblioteca.leer_json("{")
