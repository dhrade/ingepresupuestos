# SPDX-License-Identifier: GPL-3.0-or-later
import sqlite3

import pytest

from core import ecuador_cronograma_contractual as ec


def _db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE proyectos (id INTEGER PRIMARY KEY);
        CREATE TABLE partidas (
            id INTEGER PRIMARY KEY, proyecto_id INTEGER NOT NULL
        );
        CREATE TABLE valorizaciones (
            id INTEGER PRIMARY KEY, proyecto_id INTEGER NOT NULL
        );
        INSERT INTO proyectos VALUES (1);
        INSERT INTO partidas VALUES (10, 1);
        INSERT INTO partidas VALUES (11, 1);
        INSERT INTO valorizaciones VALUES (20, 1);
    """)
    ec.asegurar_esquema(conn)
    return conn


def test_cronograma_contractual_y_fechas_por_partida_son_persistentes():
    conn = _db()
    ec.guardar_cronograma_contractual(
        conn, 1, fecha_inicio="2026-01-01", fecha_fin="2026-12-31",
        documento="Contrato y cronograma aprobado.pdf", version="Rev. 0",
        aprobado_en="2025-12-20", aprobado_por="Fiscalizador",
    )
    ec.guardar_fechas_partida(
        conn, 1, 10, inicio_contractual="2026-02-01",
        fin_contractual="2026-02-28", inicio_real="2026-02-04",
        causa_desfase="pendiente_revision", soporte="Bitácora 04",
    )
    expediente = ec.expediente_partida(conn, 1, 10)
    assert expediente["cronograma_contractual"]["version"] == "Rev. 0"
    assert expediente["fechas_partida"]["inicio_real"] == "2026-02-04"
    assert expediente["fechas_partida"]["causa_desfase"] == "pendiente_revision"


def test_reprogramacion_aprobada_exige_fecha_y_documento():
    conn = _db()
    with pytest.raises(ec.ErrorContratoEcuador, match="fecha y documento"):
        ec.registrar_reprogramacion(
            conn, 1, 10, revision=1, inicio="2026-03-01",
            fin="2026-03-31", estado="aprobada",
        )
    rid = ec.registrar_reprogramacion(
        conn, 1, 10, revision=1, inicio="2026-03-01",
        fin="2026-03-31", estado="aprobada",
        fecha_aprobacion="2026-02-25", documento="Resolución 01",
        causa="entidad_contratante",
    )
    assert rid > 0
    assert ec.expediente_partida(conn, 1, 10)["reprogramaciones"][0]["estado"] == "aprobada"


def test_eventos_de_planilla_validan_secuencia_presentacion_pago():
    conn = _db()
    with pytest.raises(ec.ErrorContratoEcuador, match="antes de la fecha de pago"):
        ec.guardar_eventos_planilla(
            conn, 20, 1, pagada_en="2026-03-05",
        )
    ec.guardar_eventos_planilla(
        conn, 20, 1, presentada_en="2026-03-01",
        pagada_en="2026-03-05", soporte_presentacion="Oficio 10",
        soporte_pago="Comprobante 25",
    )
    datos = ec.expediente_planilla(conn, 20, 1)
    assert datos["eventos"]["presentada_en"] == "2026-03-01"
    assert datos["eventos"]["pagada_en"] == "2026-03-05"


def test_criterio_de_indice_no_se_asigna_automaticamente_y_exige_soporte_manual():
    conn = _db()
    ec.guardar_criterio_reajuste_partida(
        conn, 20, 1, 10, periodo_programado="2026-02",
        periodo_ejecucion="2026-03",
        causa_desfase="pendiente_revision",
    )
    with pytest.raises(ec.ErrorContratoEcuador, match="responsable, fecha y soporte"):
        ec.guardar_criterio_reajuste_partida(
            conn, 20, 1, 11, criterio_indice="revision_manual",
            periodo_indice_aplicado="2026-03",
        )
    ec.guardar_criterio_reajuste_partida(
        conn, 20, 1, 11, criterio_indice="revision_manual",
        periodo_indice_aplicado="2026-03", revisado_por="Administrador",
        revisado_en="2026-04-02", soporte="Informe técnico 08",
    )
    criterios = ec.expediente_planilla(conn, 20, 1)["criterios_por_partida"]
    assert len(criterios) == 2
    assert criterios[0]["criterio_indice"] == "pendiente_revision"
    assert criterios[1]["criterio_indice"] == "revision_manual"


def test_no_permite_vincular_partida_o_planilla_de_otro_proyecto():
    conn = _db()
    conn.execute("INSERT INTO proyectos VALUES (2)")
    conn.execute("INSERT INTO partidas VALUES (99, 2)")
    conn.execute("INSERT INTO valorizaciones VALUES (90, 2)")
    with pytest.raises(ec.ErrorContratoEcuador, match="no pertenece"):
        ec.guardar_fechas_partida(conn, 1, 99)
    with pytest.raises(ec.ErrorContratoEcuador, match="no pertenece"):
        ec.guardar_eventos_planilla(conn, 90, 1)


def test_fechas_invalidas_y_reprogramacion_con_fin_anterior_se_rechazan():
    conn = _db()
    with pytest.raises(ec.ErrorContratoEcuador, match="fecha inexistente"):
        ec.guardar_cronograma_contractual(
            conn, 1, fecha_inicio="2026-02-30", fecha_fin="2026-12-31",
            documento="Contrato.pdf",
        )
    with pytest.raises(ec.ErrorContratoEcuador, match="Fin reprogramado anterior"):
        ec.registrar_reprogramacion(
            conn, 1, 10, revision=1, inicio="2026-04-30",
            fin="2026-04-01",
        )


def test_esquema_no_confirma_ni_rompe_transaccion_del_llamador():
    conn = sqlite3.connect(":memory:")
    conn.execute("BEGIN")
    ec.asegurar_esquema(conn)
    assert conn.in_transaction
    conn.rollback()
    tablas = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'ecuador_%'"
    ).fetchall()
    assert tablas == []


def test_periodo_de_indice_exige_mes_real():
    conn = _db()
    with pytest.raises(ec.ErrorContratoEcuador, match="usa AAAA-MM"):
        ec.guardar_criterio_reajuste_partida(
            conn, 20, 1, 10, periodo_indice_aplicado="2026-13"
        )


def test_contexto_real_conecta_expediente_con_sqlite_y_transacciones(tmp_path, monkeypatch):
    import sqlite3
    from core.complementos.contexto import ContextoReal

    db_path = tmp_path / "expediente-contexto.sqlite"

    def abrir():
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        return conn

    conn = abrir()
    conn.executescript("""
        CREATE TABLE proyectos (id INTEGER PRIMARY KEY);
        INSERT INTO proyectos VALUES (1);
        CREATE TABLE partidas (
            id INTEGER PRIMARY KEY, proyecto_id INTEGER, item TEXT,
            descripcion TEXT, es_titulo INTEGER DEFAULT 0,
            es_subanalisis INTEGER DEFAULT 0
        );
        INSERT INTO partidas VALUES (10,1,'01.01','Excavación',0,0);
        INSERT INTO partidas VALUES (11,2,'02.01','Partida ajena',0,0);
        CREATE TABLE valorizaciones (
            id INTEGER PRIMARY KEY, proyecto_id INTEGER,
            periodo_hasta TEXT, estado TEXT
        );
        INSERT INTO valorizaciones VALUES (20,1,'2026-03-31','abierta');
        INSERT INTO valorizaciones VALUES (21,2,'2026-03-31','abierta');
    """)
    conn.commit()
    conn.close()
    monkeypatch.setattr("core.database.get_db", abrir)

    class OperacionesPrueba:
        def _proyecto(self, conn, pid):
            fila = conn.execute("SELECT id FROM proyectos WHERE id=?", (pid,)).fetchone()
            if not fila:
                raise RuntimeError("proyecto inexistente")
            return dict(fila)

        def _escribir(self, herramienta, pid, nivel, cambio):
            conn = abrir()
            try:
                conn.execute("BEGIN")
                proy = self._proyecto(conn, pid)
                resultado = cambio(conn, proy)
                conn.commit()
                return resultado
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    ctx = ContextoReal.__new__(ContextoReal)
    ctx._pid = 1
    ctx.operaciones = OperacionesPrueba()

    listado = ctx.expediente_contractual_ecuador("listar")
    assert [x["id"] for x in listado["partidas"]] == [10]
    assert [x["id"] for x in listado["planillas"]] == [20]

    ctx.expediente_contractual_ecuador("cronograma", {
        "fecha_inicio": "2026-01-01", "fecha_fin": "2026-12-31",
        "documento": "Contrato y cronograma aprobado", "version": "2",
        "aprobado_en": "2025-12-20", "aprobado_por": "Fiscalizador",
        "observaciones": "Prueba de integración",
    })
    ctx.expediente_contractual_ecuador("fechas_partida", {
        "partida_id": 10, "inicio_contractual": "2026-02-01",
        "fin_contractual": "2026-02-28", "inicio_real": "2026-03-01",
        "fin_real": "2026-03-31", "causa_desfase": "entidad_contratante",
        "soporte": "Informe 014", "observaciones": "",
    })
    ctx.expediente_contractual_ecuador("eventos_planilla", {
        "valorizacion_id": 20, "presentada_en": "2026-04-01",
        "pagada_en": "2026-04-20", "soporte_presentacion": "Oficio 01",
        "soporte_pago": "Comprobante 02", "observaciones": "",
    })
    ctx.expediente_contractual_ecuador("criterio_reajuste", {
        "valorizacion_id": 20, "partida_id": 10,
        "periodo_programado": "2026-02", "periodo_ejecucion": "2026-03",
        "causa_desfase": "entidad_contratante", "criterio_indice": "revision_manual",
        "periodo_indice_aplicado": "2026-03", "soporte": "Informe 014",
        "revisado_por": "Fiscalizador", "revisado_en": "2026-04-01",
        "observaciones": "",
    })

    partida = ctx.expediente_contractual_ecuador(
        "partida", {"partida_id": 10, "valorizacion_id": 20}
    )
    assert partida["criterio_reajuste"]["periodo_indice_aplicado"] == "2026-03"
    assert partida["fechas_partida"]["causa_desfase"] == "entidad_contratante"

    conn = abrir()
    try:
        assert conn.execute(
            "SELECT documento FROM ecuador_cronograma_contrato WHERE proyecto_id=1"
        ).fetchone()[0] == "Contrato y cronograma aprobado"
        assert conn.execute(
            "SELECT pagada_en FROM ecuador_planilla_eventos WHERE valorizacion_id=20"
        ).fetchone()[0] == "2026-04-20"
    finally:
        conn.close()
