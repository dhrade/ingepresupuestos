# SPDX-License-Identifier: GPL-3.0-or-later
"""Pruebas de integridad del manifiesto del complemento Ecuador."""
import json
from pathlib import Path

from core.complementos import esquema


def test_manifiesto_ecuador_es_valido():
    ruta = Path(__file__).parents[1] / "complementos" / "pais-ecuador" / "complemento.json"
    manifiesto = esquema.validar(json.loads(ruta.read_text(encoding="utf-8")))
    assert manifiesto["id"] == "pais-ecuador"
    assert manifiesto["paises"][0]["iso"] == "EC"
    assert manifiesto["paises"][0]["moneda"] == "Dólares"
    assert manifiesto["paises"][0]["imp"] == ("IVA", 15.0)
    assert manifiesto["indices"][0]["clave"] == "IPCO"
    assert manifiesto["indices"][0]["valores"] == []
