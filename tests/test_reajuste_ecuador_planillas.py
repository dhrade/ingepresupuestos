# SPDX-License-Identifier: GPL-3.0-or-later
import json
import sqlite3

from core import valorizacion


def _db_con_ajustes(monkeypatch, ajustes):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE proyectos (id INTEGER PRIMARY KEY, complementos_ajustes TEXT)")
    conn.execute("INSERT INTO proyectos VALUES (1, ?)", (json.dumps({"pais-ecuador": ajustes}),))
    import core.database as database
    monkeypatch.setattr(database, "get_db", lambda: conn)
    monkeypatch.setattr(valorizacion, "get_db", lambda: conn)
    return conn


def _contrato():
    return {
        "pais_iso": "EC",
        "esquema": 1,
        "activo": True,
        "modalidad": "precios_unitarios",
        "fecha_base": "2026-01",
        "ambito": "Nacional",
        "anticipo_pct": 0.20,
        "cuadrilla_base": 500,
        "cuadrilla_codigo": "B1",
        "componentes": [
            {
                "codigo": "B",
                "nombre": "Mano de obra",
                "coeficiente": 0.500,
                "tipo": "mano_obra",
            },
            {
                "codigo": "CEM",
                "nombre": "Cemento",
                "coeficiente": 0.500,
                "tipo": "principal",
                "indice_base": 100,
                "fuente_base": "INEC IPCO, serie de prueba",
                "vigencia_base": "2026-01",
            },
        ],
    }


def _indices():
    return {
        "pais_iso": "EC",
        "esquema": 1,
        "indices": [
            {"codigo": "B1", "periodo": "2026-02", "ambito": "Nacional",
             "valor": 550, "fuente": "INEC, serie de prueba", "clasificacion": "oficial"},
            {"codigo": "CEM", "periodo": "2026-02", "ambito": "Nacional",
             "valor": 110, "fuente": "INEC IPCO, serie de prueba", "clasificacion": "oficial"},
        ],
    }


def test_valorizacion_usa_formula_ecuador_y_descuenta_anticipo(monkeypatch, tmp_path):
    import core.complementos.gestor as gestor

    contrato = _contrato()
    _db_con_ajustes(monkeypatch, {
        "reajuste_ecuador_contrato_json": json.dumps(contrato)
    })
    raiz = tmp_path
    datos = raiz / "datos" / "pais-ecuador" / "base"
    datos.mkdir(parents=True)
    (datos / "indices_ipco_ecuador.json").write_text(
        json.dumps(_indices()), encoding="utf-8"
    )
    monkeypatch.setattr(gestor, "raiz", lambda: raiz)

    resultado = valorizacion._reajuste_ecuador_del_periodo(1, "2026-02", 1000)

    assert resultado["aplica"] is True
    assert resultado["po"] == 800.0
    assert resultado["pr"] == 880.0
    assert resultado["reajuste"] == 80.0
    assert resultado["periodo"] == "2026-02"
    assert resultado["estado"] == "provisional"
    assert len(resultado["detalle"]) == 2


def test_valorizacion_no_activa_ecuador_si_no_hay_snapshot(monkeypatch):
    _db_con_ajustes(monkeypatch, {})
    assert valorizacion._reajuste_ecuador_del_periodo(1, "2026-02", 1000) is None


def test_valorizacion_ecuador_no_inventa_indice_ausente(monkeypatch, tmp_path):
    import core.complementos.gestor as gestor

    contrato = _contrato()
    _db_con_ajustes(monkeypatch, {
        "reajuste_ecuador_contrato_json": json.dumps(contrato)
    })
    datos = tmp_path / "datos" / "pais-ecuador" / "base"
    datos.mkdir(parents=True)
    indices = _indices()
    indices["indices"] = [x for x in indices["indices"] if x["codigo"] != "CEM"]
    (datos / "indices_ipco_ecuador.json").write_text(
        json.dumps(indices), encoding="utf-8"
    )
    monkeypatch.setattr(gestor, "raiz", lambda: tmp_path)

    resultado = valorizacion._reajuste_ecuador_del_periodo(1, "2026-02", 1000)

    assert resultado["aplica"] is False
    assert resultado["reajuste"] == 0.0
    assert "Falta un índice único CEM" in resultado["motivo"]



def test_valorizacion_legacy_sin_columna_de_complementos_no_se_rompe(monkeypatch):
    import core.database as database

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE proyectos (id INTEGER PRIMARY KEY)")
    conn.execute("INSERT INTO proyectos VALUES (1)")
    monkeypatch.setattr(database, "get_db", lambda: conn)

    assert valorizacion._reajuste_ecuador_del_periodo(1, "2026-02", 1000) is None
