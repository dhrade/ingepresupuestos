# SPDX-License-Identifier: GPL-3.0-or-later
"""Registro contractual ecuatoriano por partida y planilla.

Este módulo conserva la programación contractual, sus reprogramaciones
aprobadas, la ejecución real y los hitos documentales de cada planilla.
No decide por sí solo qué índice corresponde legalmente a un retraso.
Las funciones reciben una conexión SQLite abierta; la transacción pertenece
al llamador para poder coordinarla con el resto del expediente.
"""
from __future__ import annotations

from datetime import date, datetime
import json
import re
import sqlite3


CAUSAS = {
    "sin_desfase", "contratista", "entidad_contratante",
    "fuerza_mayor", "concurrente", "pendiente_revision", "otra",
}
ESTADOS_REPROGRAMACION = {"pendiente", "aprobada", "rechazada"}
CRITERIOS = {
    "cronograma_vigente", "cronograma_original", "revision_manual",
    "pendiente_revision",
}


class ErrorContratoEcuador(ValueError):
    """Dato contractual ausente, ambiguo o inválido."""


def _fecha(valor, campo, *, opcional=False):
    if valor in (None, "") and opcional:
        return ""
    if not isinstance(valor, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", valor):
        raise ErrorContratoEcuador(f"{campo}: usa la fecha AAAA-MM-DD")
    try:
        date.fromisoformat(valor)
    except ValueError:
        raise ErrorContratoEcuador(f"{campo}: fecha inexistente") from None
    return valor


def _texto(valor, campo, maximo=500, obligatorio=False):
    if valor is None:
        valor = ""
    if not isinstance(valor, str):
        raise ErrorContratoEcuador(f"{campo}: debe ser texto")
    valor = valor.strip()
    if obligatorio and not valor:
        raise ErrorContratoEcuador(f"{campo}: es obligatorio")
    if len(valor) > maximo:
        raise ErrorContratoEcuador(f"{campo}: supera {maximo} caracteres")
    return valor


def _id(valor, campo):
    if isinstance(valor, bool) or not isinstance(valor, int) or valor <= 0:
        raise ErrorContratoEcuador(f"{campo}: identificador inválido")
    return valor


def asegurar_esquema(conn: sqlite3.Connection):
    """Crea las tablas aditivas; no altera cronogramas ni planillas existentes."""
    script = """
        CREATE TABLE IF NOT EXISTS ecuador_cronograma_contrato (
            proyecto_id INTEGER PRIMARY KEY,
            fecha_inicio TEXT NOT NULL DEFAULT '',
            fecha_fin TEXT NOT NULL DEFAULT '',
            documento TEXT NOT NULL DEFAULT '',
            version TEXT NOT NULL DEFAULT '1',
            aprobado_en TEXT NOT NULL DEFAULT '',
            aprobado_por TEXT NOT NULL DEFAULT '',
            observaciones TEXT NOT NULL DEFAULT '',
            actualizado_en TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS ecuador_cronograma_partidas (
            proyecto_id INTEGER NOT NULL,
            partida_id INTEGER NOT NULL,
            inicio_contractual TEXT NOT NULL DEFAULT '',
            fin_contractual TEXT NOT NULL DEFAULT '',
            inicio_real TEXT NOT NULL DEFAULT '',
            fin_real TEXT NOT NULL DEFAULT '',
            causa_desfase TEXT NOT NULL DEFAULT 'pendiente_revision',
            soporte TEXT NOT NULL DEFAULT '',
            observaciones TEXT NOT NULL DEFAULT '',
            actualizado_en TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (proyecto_id, partida_id)
        );
        CREATE TABLE IF NOT EXISTS ecuador_reprogramaciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            proyecto_id INTEGER NOT NULL,
            partida_id INTEGER NOT NULL,
            revision INTEGER NOT NULL,
            inicio TEXT NOT NULL,
            fin TEXT NOT NULL,
            fecha_aprobacion TEXT NOT NULL DEFAULT '',
            estado TEXT NOT NULL DEFAULT 'pendiente',
            documento TEXT NOT NULL DEFAULT '',
            causa TEXT NOT NULL DEFAULT 'otra',
            observaciones TEXT NOT NULL DEFAULT '',
            creado_en TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(proyecto_id, partida_id, revision)
        );
        CREATE TABLE IF NOT EXISTS ecuador_planilla_eventos (
            valorizacion_id INTEGER PRIMARY KEY,
            proyecto_id INTEGER NOT NULL,
            presentada_en TEXT NOT NULL DEFAULT '',
            pagada_en TEXT NOT NULL DEFAULT '',
            soporte_presentacion TEXT NOT NULL DEFAULT '',
            soporte_pago TEXT NOT NULL DEFAULT '',
            observaciones TEXT NOT NULL DEFAULT '',
            actualizado_en TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS ecuador_reajuste_partida_criterio (
            valorizacion_id INTEGER NOT NULL,
            proyecto_id INTEGER NOT NULL,
            partida_id INTEGER NOT NULL,
            periodo_programado TEXT NOT NULL DEFAULT '',
            periodo_ejecucion TEXT NOT NULL DEFAULT '',
            causa_desfase TEXT NOT NULL DEFAULT 'pendiente_revision',
            criterio_indice TEXT NOT NULL DEFAULT 'pendiente_revision',
            periodo_indice_aplicado TEXT NOT NULL DEFAULT '',
            soporte TEXT NOT NULL DEFAULT '',
            revisado_por TEXT NOT NULL DEFAULT '',
            revisado_en TEXT NOT NULL DEFAULT '',
            observaciones TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (valorizacion_id, partida_id)
        );
        CREATE INDEX IF NOT EXISTS idx_ecuador_reprog_partida
            ON ecuador_reprogramaciones(proyecto_id, partida_id, revision);
        CREATE INDEX IF NOT EXISTS idx_ecuador_reajuste_proyecto
            ON ecuador_reajuste_partida_criterio(proyecto_id, valorizacion_id);
    """
    for sentencia in script.split(";"):
        if sentencia.strip():
            conn.execute(sentencia)


def _proyecto_partida(conn, proyecto_id, partida_id):
    fila = conn.execute(
        "SELECT 1 FROM partidas WHERE id=? AND proyecto_id=?",
        (partida_id, proyecto_id),
    ).fetchone()
    if not fila:
        raise ErrorContratoEcuador("La partida no pertenece al proyecto indicado")


def guardar_cronograma_contractual(conn, proyecto_id, *, fecha_inicio,
                                    fecha_fin, documento, version="1",
                                    aprobado_en="", aprobado_por="",
                                    observaciones=""):
    asegurar_esquema(conn)
    proyecto_id = _id(proyecto_id, "proyecto")
    inicio = _fecha(fecha_inicio, "fecha de inicio")
    fin = _fecha(fecha_fin, "fecha de fin")
    if fin < inicio:
        raise ErrorContratoEcuador("La fecha final no puede ser anterior a la inicial")
    aprobado_en = _fecha(aprobado_en, "fecha de aprobación", opcional=True)
    documento = _texto(documento, "documento", 300, obligatorio=True)
    version = _texto(version, "versión", 40, obligatorio=True)
    aprobado_por = _texto(aprobado_por, "aprobado por", 160)
    observaciones = _texto(observaciones, "observaciones", 2000)
    conn.execute("""
        INSERT INTO ecuador_cronograma_contrato
        (proyecto_id,fecha_inicio,fecha_fin,documento,version,aprobado_en,
         aprobado_por,observaciones,actualizado_en)
        VALUES (?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)
        ON CONFLICT(proyecto_id) DO UPDATE SET
          fecha_inicio=excluded.fecha_inicio, fecha_fin=excluded.fecha_fin,
          documento=excluded.documento, version=excluded.version,
          aprobado_en=excluded.aprobado_en, aprobado_por=excluded.aprobado_por,
          observaciones=excluded.observaciones, actualizado_en=CURRENT_TIMESTAMP
    """, (proyecto_id, inicio, fin, documento, version, aprobado_en,
          aprobado_por, observaciones))


def guardar_fechas_partida(conn, proyecto_id, partida_id, *,
                           inicio_contractual="", fin_contractual="",
                           inicio_real="", fin_real="",
                           causa_desfase="pendiente_revision", soporte="",
                           observaciones=""):
    asegurar_esquema(conn)
    proyecto_id = _id(proyecto_id, "proyecto")
    partida_id = _id(partida_id, "partida")
    _proyecto_partida(conn, proyecto_id, partida_id)
    fechas = (
        _fecha(inicio_contractual, "inicio contractual", opcional=True),
        _fecha(fin_contractual, "fin contractual", opcional=True),
        _fecha(inicio_real, "inicio real", opcional=True),
        _fecha(fin_real, "fin real", opcional=True),
    )
    if fechas[0] and fechas[1] and fechas[1] < fechas[0]:
        raise ErrorContratoEcuador("Fin contractual anterior al inicio")
    if fechas[2] and fechas[3] and fechas[3] < fechas[2]:
        raise ErrorContratoEcuador("Fin real anterior al inicio")
    if causa_desfase not in CAUSAS:
        raise ErrorContratoEcuador("Causa de desfase no reconocida")
    soporte = _texto(soporte, "soporte", 500)
    observaciones = _texto(observaciones, "observaciones", 2000)
    conn.execute("""
        INSERT INTO ecuador_cronograma_partidas
        (proyecto_id,partida_id,inicio_contractual,fin_contractual,inicio_real,
         fin_real,causa_desfase,soporte,observaciones,actualizado_en)
        VALUES (?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)
        ON CONFLICT(proyecto_id,partida_id) DO UPDATE SET
          inicio_contractual=excluded.inicio_contractual,
          fin_contractual=excluded.fin_contractual, inicio_real=excluded.inicio_real,
          fin_real=excluded.fin_real, causa_desfase=excluded.causa_desfase,
          soporte=excluded.soporte, observaciones=excluded.observaciones,
          actualizado_en=CURRENT_TIMESTAMP
    """, (proyecto_id, partida_id, *fechas, causa_desfase, soporte, observaciones))


def registrar_reprogramacion(conn, proyecto_id, partida_id, *, revision,
                             inicio, fin, estado="pendiente",
                             fecha_aprobacion="", documento="", causa="otra",
                             observaciones=""):
    asegurar_esquema(conn)
    proyecto_id = _id(proyecto_id, "proyecto")
    partida_id = _id(partida_id, "partida")
    _proyecto_partida(conn, proyecto_id, partida_id)
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        raise ErrorContratoEcuador("La revisión debe ser un entero positivo")
    inicio = _fecha(inicio, "inicio reprogramado")
    fin = _fecha(fin, "fin reprogramado")
    if fin < inicio:
        raise ErrorContratoEcuador("Fin reprogramado anterior al inicio")
    fecha_aprobacion = _fecha(fecha_aprobacion, "fecha de aprobación", opcional=True)
    if estado not in ESTADOS_REPROGRAMACION:
        raise ErrorContratoEcuador("Estado de reprogramación no reconocido")
    if causa not in CAUSAS:
        raise ErrorContratoEcuador("Causa de reprogramación no reconocida")
    documento = _texto(documento, "documento", 300)
    if estado == "aprobada" and (not fecha_aprobacion or not documento):
        raise ErrorContratoEcuador(
            "Una reprogramación aprobada requiere fecha y documento de aprobación")
    observaciones = _texto(observaciones, "observaciones", 2000)
    cur = conn.execute("""
        INSERT INTO ecuador_reprogramaciones
        (proyecto_id,partida_id,revision,inicio,fin,fecha_aprobacion,estado,
         documento,causa,observaciones)
        VALUES (?,?,?,?,?,?,?,?,?,?)
    """, (proyecto_id, partida_id, revision, inicio, fin, fecha_aprobacion,
          estado, documento, causa, observaciones))
    return cur.lastrowid


def guardar_eventos_planilla(conn, valorizacion_id, proyecto_id, *,
                             presentada_en="", pagada_en="",
                             soporte_presentacion="", soporte_pago="",
                             observaciones=""):
    asegurar_esquema(conn)
    valorizacion_id = _id(valorizacion_id, "planilla")
    proyecto_id = _id(proyecto_id, "proyecto")
    val = conn.execute(
        "SELECT 1 FROM valorizaciones WHERE id=? AND proyecto_id=?",
        (valorizacion_id, proyecto_id),
    ).fetchone()
    if not val:
        raise ErrorContratoEcuador("La planilla no pertenece al proyecto indicado")
    presentada = _fecha(presentada_en, "fecha de presentación", opcional=True)
    pagada = _fecha(pagada_en, "fecha de pago", opcional=True)
    if pagada and not presentada:
        raise ErrorContratoEcuador("Registra la presentación antes de la fecha de pago")
    if pagada and pagada < presentada:
        raise ErrorContratoEcuador("La fecha de pago no puede preceder a la presentación")
    conn.execute("""
        INSERT INTO ecuador_planilla_eventos
        (valorizacion_id,proyecto_id,presentada_en,pagada_en,
         soporte_presentacion,soporte_pago,observaciones,actualizado_en)
        VALUES (?,?,?,?,?,?,?,CURRENT_TIMESTAMP)
        ON CONFLICT(valorizacion_id) DO UPDATE SET
          presentada_en=excluded.presentada_en, pagada_en=excluded.pagada_en,
          soporte_presentacion=excluded.soporte_presentacion,
          soporte_pago=excluded.soporte_pago, observaciones=excluded.observaciones,
          actualizado_en=CURRENT_TIMESTAMP
    """, (valorizacion_id, proyecto_id, presentada, pagada,
          _texto(soporte_presentacion, "soporte de presentación", 500),
          _texto(soporte_pago, "soporte de pago", 500),
          _texto(observaciones, "observaciones", 2000)))


def guardar_criterio_reajuste_partida(conn, valorizacion_id, proyecto_id,
                                      partida_id, *, periodo_programado="",
                                      periodo_ejecucion="", causa_desfase="pendiente_revision",
                                      criterio_indice="pendiente_revision",
                                      periodo_indice_aplicado="", soporte="",
                                      revisado_por="", revisado_en="",
                                      observaciones=""):
    """Registra la decisión revisada; jamás calcula ni selecciona índices."""
    asegurar_esquema(conn)
    valorizacion_id = _id(valorizacion_id, "planilla")
    proyecto_id = _id(proyecto_id, "proyecto")
    partida_id = _id(partida_id, "partida")
    _proyecto_partida(conn, proyecto_id, partida_id)
    val = conn.execute(
        "SELECT 1 FROM valorizaciones WHERE id=? AND proyecto_id=?",
        (valorizacion_id, proyecto_id),
    ).fetchone()
    if not val:
        raise ErrorContratoEcuador("La planilla no pertenece al proyecto indicado")
    for campo, periodo in (("período programado", periodo_programado),
                           ("período de ejecución", periodo_ejecucion),
                           ("período de índice aplicado", periodo_indice_aplicado)):
        if periodo and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", periodo):
            raise ErrorContratoEcuador(f"{campo}: usa AAAA-MM")
    if causa_desfase not in CAUSAS:
        raise ErrorContratoEcuador("Causa de desfase no reconocida")
    if criterio_indice not in CRITERIOS:
        raise ErrorContratoEcuador("Criterio de índice no reconocido")
    revisado_en = _fecha(revisado_en, "fecha de revisión", opcional=True)
    if criterio_indice == "revision_manual" and (not revisado_por or not revisado_en or not soporte):
        raise ErrorContratoEcuador(
            "La revisión manual exige responsable, fecha y soporte documental")
    conn.execute("""
        INSERT INTO ecuador_reajuste_partida_criterio
        (valorizacion_id,proyecto_id,partida_id,periodo_programado,
         periodo_ejecucion,causa_desfase,criterio_indice,periodo_indice_aplicado,
         soporte,revisado_por,revisado_en,observaciones)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(valorizacion_id,partida_id) DO UPDATE SET
          periodo_programado=excluded.periodo_programado,
          periodo_ejecucion=excluded.periodo_ejecucion,
          causa_desfase=excluded.causa_desfase, criterio_indice=excluded.criterio_indice,
          periodo_indice_aplicado=excluded.periodo_indice_aplicado,
          soporte=excluded.soporte, revisado_por=excluded.revisado_por,
          revisado_en=excluded.revisado_en, observaciones=excluded.observaciones
    """, (valorizacion_id, proyecto_id, partida_id, periodo_programado,
          periodo_ejecucion, causa_desfase, criterio_indice,
          periodo_indice_aplicado, _texto(soporte, "soporte", 500),
          _texto(revisado_por, "revisado por", 160), revisado_en,
          _texto(observaciones, "observaciones", 2000)))


def expediente_partida(conn, proyecto_id, partida_id, valorizacion_id=None):
    """Lee cronograma, revisiones y, opcionalmente, el criterio de una planilla."""
    asegurar_esquema(conn)
    proyecto_id = _id(proyecto_id, "proyecto")
    partida_id = _id(partida_id, "partida")
    _proyecto_partida(conn, proyecto_id, partida_id)
    cabecera = conn.execute(
        "SELECT * FROM ecuador_cronograma_contrato WHERE proyecto_id=?",
        (proyecto_id,),
    ).fetchone()
    fechas = conn.execute(
        "SELECT * FROM ecuador_cronograma_partidas WHERE proyecto_id=? AND partida_id=?",
        (proyecto_id, partida_id),
    ).fetchone()
    reprogramaciones = conn.execute("""
        SELECT * FROM ecuador_reprogramaciones
        WHERE proyecto_id=? AND partida_id=? ORDER BY revision
    """, (proyecto_id, partida_id)).fetchall()
    criterio = None
    if valorizacion_id is not None:
        criterio = conn.execute("""
            SELECT * FROM ecuador_reajuste_partida_criterio
            WHERE valorizacion_id=? AND proyecto_id=? AND partida_id=?
        """, (valorizacion_id, proyecto_id, partida_id)).fetchone()
    return {
        "cronograma_contractual": dict(cabecera) if cabecera else None,
        "fechas_partida": dict(fechas) if fechas else None,
        "reprogramaciones": [dict(x) for x in reprogramaciones],
        "criterio_reajuste": dict(criterio) if criterio else None,
    }


def expediente_planilla(conn, valorizacion_id, proyecto_id):
    asegurar_esquema(conn)
    fila = conn.execute("""
        SELECT * FROM ecuador_planilla_eventos
        WHERE valorizacion_id=? AND proyecto_id=?
    """, (valorizacion_id, proyecto_id)).fetchone()
    criterios = conn.execute("""
        SELECT * FROM ecuador_reajuste_partida_criterio
        WHERE valorizacion_id=? AND proyecto_id=? ORDER BY partida_id
    """, (valorizacion_id, proyecto_id)).fetchall()
    return {
        "eventos": dict(fila) if fila else None,
        "criterios_por_partida": [dict(x) for x in criterios],
    }
