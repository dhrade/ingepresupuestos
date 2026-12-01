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



def _db_persistente(monkeypatch, tmp_path):
    import core.database as database

    ruta = tmp_path / "snapshot.sqlite"

    def conectar():
        conn = sqlite3.connect(ruta)
        conn.row_factory = sqlite3.Row
        return conn

    conn = conectar()
    conn.executescript("""
        CREATE TABLE proyectos (
            id INTEGER PRIMARY KEY,
            complementos_ajustes TEXT
        );
        CREATE TABLE valorizaciones (
            id INTEGER PRIMARY KEY,
            proyecto_id INTEGER NOT NULL,
            periodo_hasta TEXT,
            estado TEXT DEFAULT 'abierta'
        );
        CREATE TABLE valorizacion_reajuste_snapshot (
            valorizacion_id INTEGER PRIMARY KEY,
            proyecto_id INTEGER NOT NULL,
            periodo TEXT,
            snapshot_json TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            creado_en TEXT DEFAULT CURRENT_TIMESTAMP
        );
    """)
    conn.execute(
        "INSERT INTO proyectos VALUES (1, ?)",
        (json.dumps({"pais-ecuador": {
            "reajuste_ecuador_contrato_json": json.dumps(_contrato())
        }}),))
    conn.execute(
        "INSERT INTO valorizaciones VALUES (10, 1, '2026-02-28', 'abierta')")
    conn.commit()
    conn.close()
    import core.obra_crud as obra_crud
    monkeypatch.setattr(database, "get_db", conectar)
    monkeypatch.setattr(valorizacion, "get_db", conectar)
    monkeypatch.setattr(obra_crud, "get_db", conectar)
    return conectar


def test_snapshot_congela_formula_indices_y_calculo(monkeypatch, tmp_path):
    import core.complementos.gestor as gestor

    conectar = _db_persistente(monkeypatch, tmp_path)
    raiz = tmp_path / "complementos"
    base_dir = raiz / "datos" / "pais-ecuador" / "base"
    base_dir.mkdir(parents=True)
    ruta_indices = base_dir / "indices_ipco_ecuador.json"
    ruta_indices.write_text(json.dumps(_indices()), encoding="utf-8")
    monkeypatch.setattr(gestor, "raiz", lambda: raiz)

    resultado = valorizacion._reajuste_ecuador_del_periodo(1, "2026-02-28", 1000)
    assert resultado["aplica"] is True
    assert valorizacion._guardar_snapshot_reajuste(10, {"reajuste": resultado}, cerrar=True) is True

    indices_nuevos = _indices()
    for indice in indices_nuevos["indices"]:
        indice["valor"] = 999
        indice["fuente"] = "Actualización posterior"
    ruta_indices.write_text(json.dumps(indices_nuevos), encoding="utf-8")

    congelado = valorizacion._leer_snapshot_reajuste(10)
    assert congelado["snapshot"] is True
    assert congelado["pr"] == 880.0
    assert congelado["reajuste"] == 80.0

    conn = conectar()
    fila = conn.execute(
        "SELECT snapshot_json, sha256 FROM valorizacion_reajuste_snapshot "
        "WHERE valorizacion_id=10").fetchone()
    conn.close()
    snapshot = json.loads(fila["snapshot_json"])
    assert snapshot["indices"][1]["valor"] == 110
    assert snapshot["resultado"]["pr"] == 880.0
    assert len(fila["sha256"]) == 64


def test_reabrir_valorizacion_elimina_snapshot_para_nuevo_calculo(monkeypatch, tmp_path):
    conectar = _db_persistente(monkeypatch, tmp_path)
    conn = conectar()
    conn.execute(
        "INSERT INTO valorizacion_reajuste_snapshot "
        "(valorizacion_id, proyecto_id, periodo, snapshot_json, sha256) "
        "VALUES (10, 1, '2026-02', '{}', 'hash')")
    conn.execute("UPDATE valorizaciones SET estado='cerrada' WHERE id=10")
    conn.commit()
    conn.close()

    valorizacion.reabrir_valorizacion(10)

    conn = conectar()
    estado = conn.execute(
        "SELECT estado FROM valorizaciones WHERE id=10").fetchone()["estado"]
    snapshot = conn.execute(
        "SELECT 1 FROM valorizacion_reajuste_snapshot WHERE valorizacion_id=10"
    ).fetchone()
    conn.close()
    assert estado == "abierta"
    assert snapshot is None



def test_cerrar_valorizacion_guarda_snapshot_y_cambia_estado(monkeypatch, tmp_path):
    import core.complementos.gestor as gestor

    conectar = _db_persistente(monkeypatch, tmp_path)
    raiz = tmp_path / "complementos"
    base_dir = raiz / "datos" / "pais-ecuador" / "base"
    base_dir.mkdir(parents=True)
    (base_dir / "indices_ipco_ecuador.json").write_text(
        json.dumps(_indices()), encoding="utf-8")
    monkeypatch.setattr(gestor, "raiz", lambda: raiz)

    calculo = valorizacion._reajuste_ecuador_del_periodo(1, "2026-02-28", 1000)
    monkeypatch.setattr(
        valorizacion, "get_valorizacion_detalle",
        lambda val_id: ([], {"reajuste": calculo}))

    valorizacion.cerrar_valorizacion(10)

    conn = conectar()
    estado = conn.execute(
        "SELECT estado FROM valorizaciones WHERE id=10").fetchone()["estado"]
    snapshot = conn.execute(
        "SELECT snapshot_json FROM valorizacion_reajuste_snapshot "
        "WHERE valorizacion_id=10").fetchone()
    conn.close()
    assert estado == "cerrada"
    assert snapshot is not None
    assert json.loads(snapshot["snapshot_json"])["resultado"]["reajuste"] == 80.0


def test_snapshot_alterado_no_se_recalcula_silenciosamente(monkeypatch, tmp_path):
    conectar = _db_persistente(monkeypatch, tmp_path)
    conn = conectar()
    conn.execute(
        "INSERT INTO valorizacion_reajuste_snapshot "
        "(valorizacion_id, proyecto_id, periodo, snapshot_json, sha256) "
        "VALUES (10, 1, '2026-02', '{\"resultado\":{}}', 'huella-incorrecta')")
    conn.execute("UPDATE valorizaciones SET estado='cerrada' WHERE id=10")
    conn.commit()
    conn.close()

    resultado = valorizacion._leer_snapshot_reajuste(10)
    assert resultado["estado"] == "snapshot_invalido"
    assert resultado["reajuste"] == 0.0



def test_pdf_valorizacion_incluye_detalle_y_huella_del_reajuste(monkeypatch):
    from core import pdf_reports

    monkeypatch.setattr(pdf_reports, "_moneda_simbolo", lambda moneda: "$")
    monkeypatch.setattr(pdf_reports, "get_decimales_metrado", lambda: 2)
    monkeypatch.setattr(pdf_reports, "get_decimales_ppto", lambda: 2)
    monkeypatch.setattr(pdf_reports, "_brand_colors", lambda: ("#F00", "#0F0", "#00F"))
    monkeypatch.setattr(pdf_reports, "colores_titulos", lambda: {1: "#334455"})

    resumen = {
        "pct_fisico": 50,
        "reajuste": {
            "aplica": True,
            "normativa": "RGLOSNCP arts. 380-397",
            "po": 800,
            "k": 1.1,
            "pr": 880,
            "reajuste": 80,
            "periodo": "2026-02",
            "fecha_base": "2026-01",
            "ambito": "Nacional",
            "snapshot": True,
            "snapshot_hash": "a" * 64,
            "detalle": [{
                "codigo": "CEM", "nombre": "Cemento", "tipo": "principal",
                "coeficiente": "0.500", "base": "100", "periodo": "110",
                "relacion": "1.1", "aporte": "0.55",
                "fuente": "INEC IPCO",
            }],
        },
    }
    html = pdf_reports._html_valorizacion(
        {"numero": 2, "periodo_desde": "2026-02-01",
         "periodo_hasta": "2026-02-28"},
        {"moneda": "Dólares"}, [], resumen)

    assert "Reajuste contractual" in html
    assert "Cemento" in html
    assert "INEC IPCO" in html
    assert "Huella SHA-256" in html
