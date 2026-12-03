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



def test_snapshot_no_se_muestra_mientras_planilla_sigue_abierta(monkeypatch, tmp_path):
    conectar = _db_persistente(monkeypatch, tmp_path)
    conn = conectar()
    conn.execute(
        "INSERT INTO valorizacion_reajuste_snapshot "
        "(valorizacion_id, proyecto_id, periodo, snapshot_json, sha256) "
        "VALUES (10, 1, '2026-02', '{\"resultado\":{}}', 'huella')")
    conn.commit()
    conn.close()

    assert valorizacion._leer_snapshot_reajuste(10) is None


def _criterios_db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE partidas (id INTEGER PRIMARY KEY, proyecto_id INTEGER);
        CREATE TABLE valorizaciones (id INTEGER PRIMARY KEY, proyecto_id INTEGER);
        INSERT INTO partidas VALUES (10, 1), (11, 1);
        INSERT INTO valorizaciones VALUES (20, 1);
    """)
    return conn


def test_reajuste_segmenta_por_partida_y_usa_periodo_revisado(monkeypatch):
    conn = _criterios_db()
    from core import ecuador_cronograma_contractual as expediente
    expediente.asegurar_esquema(conn)
    for partida, periodo in ((10, "2026-02"), (11, "2026-03")):
        expediente.guardar_criterio_reajuste_partida(
            conn, 20, 1, partida,
            periodo_programado="2026-02",
            periodo_ejecucion=periodo,
            causa_desfase="entidad_contratante",
            criterio_indice="revision_manual",
            periodo_indice_aplicado=periodo,
            soporte=f"Oficio de revisión partida {partida}",
            revisado_por="Fiscalizador",
            revisado_en="2026-04-01",
        )
    conn.commit()
    monkeypatch.setattr(valorizacion, "get_db", lambda: conn)
    monkeypatch.setattr(valorizacion, "_contrato_reajuste_ecuador",
                        lambda proyecto: {"activo": True})
    llamadas = []

    def calcular(proyecto, periodo, monto):
        llamadas.append((periodo, monto))
        return {"aplica": True, "po": monto * 0.8, "pr": monto * 0.9,
                "reajuste": monto * 0.1, "periodo": periodo}

    monkeypatch.setattr(valorizacion, "_reajuste_ecuador_del_periodo", calcular)
    resultado = valorizacion._reajuste_ecuador_por_partida(
        1, 20, "2026-03-31", {10: 100.0, 11: 200.0})

    assert llamadas == [("2026-02", 100.0), ("2026-03", 200.0)]
    assert resultado["aplica"] is True
    assert resultado["po"] == 240.0
    assert resultado["pr"] == 270.0
    assert resultado["reajuste"] == 30.0
    assert [x["criterio"]["periodo_indice_aplicado"]
            for x in resultado["detalle_partidas"]] == ["2026-02", "2026-03"]


def test_reajuste_por_partida_no_totaliza_si_falta_criterio_revisado(monkeypatch):
    conn = _criterios_db()
    from core import ecuador_cronograma_contractual as expediente
    expediente.asegurar_esquema(conn)
    expediente.guardar_criterio_reajuste_partida(
        conn, 20, 1, 10,
        criterio_indice="revision_manual",
        periodo_indice_aplicado="2026-02",
        soporte="Acta de revisión", revisado_por="Fiscalizador",
        revisado_en="2026-04-01",
    )
    conn.commit()
    monkeypatch.setattr(valorizacion, "get_db", lambda: conn)
    monkeypatch.setattr(valorizacion, "_contrato_reajuste_ecuador",
                        lambda proyecto: {"activo": True})
    monkeypatch.setattr(
        valorizacion, "_reajuste_ecuador_del_periodo",
        lambda proyecto, periodo, monto: {
            "aplica": True, "po": monto, "pr": monto * 1.1,
            "reajuste": monto * .1, "periodo": periodo,
        })
    resultado = valorizacion._reajuste_ecuador_por_partida(
        1, 20, "2026-03-31", {10: 100.0, 11: 200.0})

    assert resultado["aplica"] is False
    assert resultado["estado"] == "incompleto"
    assert resultado["reajuste"] == 0.0
    assert any("Partida 11" in e for e in resultado["errores"])


def test_snapshot_conserva_indices_de_varios_periodos_por_partida(monkeypatch, tmp_path):
    import core.complementos.gestor as gestor

    raiz = tmp_path
    base = raiz / "datos" / "pais-ecuador" / "base"
    base.mkdir(parents=True)
    indices = _indices()
    indices["indices"].extend([
        {"codigo": "B1", "periodo": "2026-03", "ambito": "Nacional",
         "valor": 560, "fuente": "INEC, marzo", "clasificacion": "oficial"},
        {"codigo": "CEM", "periodo": "2026-03", "ambito": "Nacional",
         "valor": 115, "fuente": "INEC IPCO, marzo", "clasificacion": "oficial"},
    ])
    (base / "indices_ipco_ecuador.json").write_text(
        json.dumps(indices), encoding="utf-8")
    monkeypatch.setattr(gestor, "raiz", lambda: raiz)
    resultado = {
        "detalle_partidas": [
            {"criterio": {"periodo_indice_aplicado": "2026-02"}},
            {"criterio": {"periodo_indice_aplicado": "2026-03"}},
        ]
    }
    capturados = valorizacion._indices_para_snapshot(
        _contrato(), resultado, "2026-03-31")
    assert {x["periodo"] for x in capturados} == {"2026-02", "2026-03"}
    assert len(capturados) == 4


def test_get_valorizacion_detalle_conecta_criterios_con_ids_reales_de_partidas(monkeypatch, tmp_path):
    """La ruta de lectura de planilla debe pasar IDs reales, no números de ítem."""
    ruta = tmp_path / "planilla.sqlite"

    def conectar():
        db = sqlite3.connect(ruta)
        db.row_factory = sqlite3.Row
        return db

    conn = conectar()
    conn.executescript("""
        CREATE TABLE proyectos (
            id INTEGER PRIMARY KEY, complementos_ajustes TEXT
        );
        CREATE TABLE partidas (
            id INTEGER PRIMARY KEY, proyecto_id INTEGER, item TEXT,
            descripcion TEXT, unidad TEXT, metrado REAL,
            precio_unitario REAL, nivel INTEGER, es_titulo INTEGER,
            es_subanalisis INTEGER DEFAULT 0, sub_presupuesto_id INTEGER,
            rendimiento REAL DEFAULT 1
        );
        CREATE VIEW partidas_ppto AS
            SELECT * FROM partidas WHERE COALESCE(es_subanalisis,0)=0;
        CREATE TABLE valorizaciones (
            id INTEGER PRIMARY KEY, proyecto_id INTEGER, numero INTEGER,
            periodo_desde TEXT, periodo_hasta TEXT, estado TEXT
        );
        CREATE TABLE valorizacion_detalle (
            valorizacion_id INTEGER, partida_id INTEGER,
            metrado_periodo REAL, origen TEXT,
            UNIQUE(valorizacion_id,partida_id)
        );
        INSERT INTO proyectos VALUES (1, '{}');
        INSERT INTO partidas VALUES
            (10,1,'01','Excavación','m3',1,100,1,0,0,NULL,1),
            (11,1,'02','Hormigón','m3',2,100,1,0,0,NULL,1);
        INSERT INTO valorizaciones VALUES
            (20,1,1,'2026-02-01','2026-02-28','abierta');
        INSERT INTO valorizacion_detalle VALUES
            (20,10,1,'manual'), (20,11,2,'manual');
    """)
    from core import ecuador_cronograma_contractual as expediente
    expediente.asegurar_esquema(conn)
    for partida, periodo in ((10, "2026-02"), (11, "2026-03")):
        expediente.guardar_criterio_reajuste_partida(
            conn, 20, 1, partida,
            periodo_programado="2026-02",
            periodo_ejecucion=periodo,
            causa_desfase="entidad_contratante",
            criterio_indice="revision_manual",
            periodo_indice_aplicado=periodo,
            soporte=f"Acta partida {partida}",
            revisado_por="Fiscalizador",
            revisado_en="2026-04-01",
        )
    conn.commit()
    conn.close()

    monkeypatch.setattr(valorizacion, "get_db", conectar)
    monkeypatch.setattr(valorizacion, "_contrato_reajuste_ecuador",
                        lambda proyecto: {"activo": True})
    llamadas = []

    def calcular(proyecto, periodo, monto):
        llamadas.append((periodo, monto))
        return {
            "aplica": True, "po": monto, "pr": monto * 1.1,
            "reajuste": monto * 0.1, "periodo": periodo,
            "detalle": [], "estado": "provisional",
        }

    monkeypatch.setattr(valorizacion, "_reajuste_ecuador_del_periodo", calcular)
    filas, resumen = valorizacion.get_valorizacion_detalle(20)

    assert [(x["id"], x["act_val"]) for x in filas] == [(10, 100.0), (11, 200.0)]
    assert llamadas == [("2026-02", 100.0), ("2026-03", 200.0)]
    assert resumen["reajuste"]["aplica"] is True
    assert resumen["reajuste"]["reajuste"] == 30.0
    assert [x["partida_id"] for x in resumen["reajuste"]["detalle_partidas"]] == [10, 11]
