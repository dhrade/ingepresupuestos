# SPDX-License-Identifier: GPL-3.0-or-later
"""Pruebas de integridad y registro del complemento APU Ecuador."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

from core.complementos import esquema
from ingepresupuestos import api


RAIZ = Path(__file__).parents[1]
RUTA_COMPLEMENTO = RAIZ / "complementos" / "pais-ecuador" / "complemento.py"
spec = importlib.util.spec_from_file_location("complemento_pais_ecuador", RUTA_COMPLEMENTO)
complemento = importlib.util.module_from_spec(spec)
spec.loader.exec_module(complemento)


def test_manifiesto_ecuador_es_valido_y_no_duplica_el_perfil_del_nucleo():
    ruta = RAIZ / "complementos" / "pais-ecuador" / "complemento.json"
    manifiesto = esquema.validar(json.loads(ruta.read_text(encoding="utf-8")))
    assert manifiesto["id"] == "pais-ecuador"
    assert manifiesto["paises"] == []
    assert manifiesto["indices"][0]["clave"] == "IPCO"
    assert manifiesto["indices"][0]["valores"] == []


def test_registra_accion_reporte_y_validador_apu():
    app = api.Aplicacion("pais-ecuador")
    complemento.registrar(app)
    registros = {(r.clase, r.clave) for r in app._registros}
    assert registros == {
        ("accion", "configurar-apu"),
        ("reporte", "apu-ecuador"),
        ("validador", "revision-apu-ecuador"),
    }


def test_ficha_proyecto_normaliza_datos_y_rechaza_valores_fuera_de_rango():
    p = SimpleNamespace(
        jornada=9.0,
        moneda=SimpleNamespace(nombre="Dólares"),
        pie=(SimpleNamespace(es_impuesto=True, pct=15.0),),
    )
    ficha = complemento._ajustes({
        "pais_iso": "PE",
        "tipo_obra": "otra",
        "jornada_horas": 80,
        "iva_pct": -1,
        "provincia": "  Guayas  ",
        "fuente_parametros": "  Fuente oficial  ",
    }, p)
    assert ficha["perfil_version"] == complemento.VERSION_PERFIL
    assert ficha["pais_iso"] == "EC"
    assert ficha["tipo_obra"] == "privada"
    assert ficha["jornada_horas"] == 9.0
    assert ficha["iva_pct"] == 15.0
    assert ficha["provincia"] == "Guayas"
    assert ficha["moneda"] == "Dólares"
    assert ficha["fuente_parametros"] == "Fuente oficial"


def test_ficha_no_inventa_iva_si_el_presupuesto_no_tiene_linea_de_impuesto():
    p = SimpleNamespace(
        jornada=8.0,
        moneda=SimpleNamespace(nombre="Dólares"),
        pie=(),
    )
    ficha = complemento._ajustes({}, p)
    assert ficha["iva_pct"] == 0.0
