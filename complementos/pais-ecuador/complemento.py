# SPDX-License-Identifier: GPL-3.0-or-later
"""Complemento de adaptación Ecuador para IngePresupuestos.

El núcleo sigue siendo responsable de guardar y calcular el presupuesto.
Este complemento añade terminología, metadatos APU por proyecto, un reporte
de análisis y validaciones. No sustituye ni altera los precios de los insumos.
"""
from __future__ import annotations

from ingepresupuestos import api


BLOQUES = (
    ("MAT", "MATERIALES"),
    ("MO", "MANO DE OBRA"),
    ("EQ", "EQUIPOS Y MAQUINARIA"),
    ("SC", "TRANSPORTE, SUBCONTRATOS Y OTROS"),
)


def _ajustes(ajustes):
    tipo = ajustes.get("tipo_obra", "privada")
    if tipo not in ("publica", "privada"):
        tipo = "privada"
    return {
        "tipo_obra": tipo,
        "fuente_rendimiento": str(ajustes.get("fuente_rendimiento", ""))[:300],
        "fecha_referencia": str(ajustes.get("fecha_referencia", ""))[:30],
        "observaciones": str(ajustes.get("observaciones", ""))[:2000],
    }


def registrar(app):
    app.accion(
        "configurar-apu",
        "Datos del APU Ecuador…",
        configurar,
        ayuda="Modalidad de obra y trazabilidad de fuentes para este proyecto.",
    )
    app.reporte(
        "apu-ecuador",
        "Análisis de Precios Unitarios (APU) — Ecuador",
        reporte_apu,
        ayuda="Desglose de recursos, rendimiento diario y consumo por jornada. No modifica precios.",
    )
    app.validador(
        "revision-apu-ecuador",
        "Revisión de datos APU — Ecuador",
        validar_apu,
        ayuda="Detecta datos faltantes; no certifica precios ni rendimientos.",
    )


def configurar(ctx):
    v = _ajustes(ctx.ajustes)
    r = ctx.pedir_datos(
        "Datos del APU Ecuador",
        [
            api.Dato(
                "tipo_obra", "Modalidad de obra", "opcion",
                valor=v["tipo_obra"],
                opciones=("pública", "privada"),
            ),
            api.Dato(
                "fuente_rendimiento", "Fuente de rendimientos / cuadrillas",
                "texto", valor=v["fuente_rendimiento"],
                ayuda="Indica documento, entidad, contrato, medición propia u otra fuente. No se presume oficial.",
            ),
            api.Dato(
                "fecha_referencia", "Fecha base de precios (AAAA-MM-DD)",
                "texto", valor=v["fecha_referencia"],
                ayuda="Fecha de referencia de los precios y análisis del proyecto.",
            ),
            api.Dato(
                "observaciones", "Observaciones técnicas", "parrafo",
                valor=v["observaciones"],
            ),
        ],
        texto=(
            "Estos datos se guardan con el proyecto. El complemento no asigna "
            "salarios, costos ni rendimientos oficiales automáticamente. "
            "Registra la fuente que realmente utilizaste."
        ),
    )
    if r is None:
        return
    # El selector presenta las opciones traducidas; guardar el valor normalizado.
    r["tipo_obra"] = "publica" if r.get("tipo_obra") == "pública" else "privada"
    ctx.guardar_ajustes(_ajustes(r))
    ctx.avisar("Los datos de trazabilidad APU quedaron guardados en este proyecto.")


def _fmt(p, valor, dec=4):
    return p.moneda.numero(valor, dec)


def _filas_recursos(p, partida):
    filas = []
    for codigo, titulo in BLOQUES:
        recursos = [i for i in partida.acu if i.tipo == codigo or
                    (codigo == "SC" and i.tipo not in {x[0] for x in BLOQUES})]
        if not recursos:
            continue
        filas.append(api.Fila([titulo], "titulo"))
        subtotal = 0.0
        for i in recursos:
            subtotal += i.parcial
            # rendimiento = unidades de obra por jornada; cantidad está expresada
            # por unidad de obra, por lo que cantidad * rendimiento es consumo/día.
            consumo_dia = (
                i.cantidad * partida.rendimiento
                if partida.rendimiento > 0 and not i.es_porcentaje else None
            )
            filas.append([
                i.codigo or "",
                i.descripcion,
                i.unidad,
                i.cuadrilla,
                i.cantidad,
                consumo_dia,
                i.precio,
                i.parcial,
            ])
        filas.append(api.Fila(
            [None, "Subtotal " + titulo, None, None, None, None, None, subtotal],
            "subtotal",
        ))
    return filas


def reporte_apu(p):
    partidas = p.hojas()
    if not partidas:
        raise api.ErrorComplemento("El presupuesto no contiene partidas para analizar.")

    # Presupuesto.ajustes contiene los datos guardados por ESTE complemento
    # para el proyecto abierto (API 2), también dentro de un reporte.
    meta = _ajustes(p.ajustes)
    modalidad = "Obra pública" if meta["tipo_obra"] == "publica" else "Obra privada"
    bloques = [
        api.Parrafo(
            "Documento de análisis basado en los recursos, precios y rendimientos "
            "registrados en este proyecto. No constituye una tabla oficial de "
            "salarios, precios ni rendimientos del Ecuador."
        ),
        api.Campos([
            ("Modalidad", modalidad),
            ("Fuente de rendimientos", meta["fuente_rendimiento"] or "No indicada"),
            ("Fecha base de referencia", meta["fecha_referencia"] or "No indicada"),
            ("Observaciones", meta["observaciones"] or "—"),
        ]),
    ]
    columnas = [
        api.Columna("Código", 9),
        api.Columna("Descripción", 30),
        api.Columna("Unidad", 8, "centro"),
        api.Columna("Cuadrilla", 9, "derecha", 3),
        api.Columna("Consumo / und. obra", 12, "derecha", 4),
        api.Columna("Consumo / jornada", 12, "derecha", 4),
        api.Columna("Precio", 10, "derecha", p.decimales),
        api.Columna("Parcial / und. obra", 12, "derecha", p.decimales),
    ]

    for n, x in enumerate(partidas):
        if n:
            bloques.append(api.SaltoPagina())
        rendimiento = (
            f"{_fmt(p, x.rendimiento, 4)} {x.unidad}/jornada"
            if x.rendimiento > 0 else "No definido"
        )
        bloques.extend([
            api.Titulo(f"{x.item} — {x.descripcion}", 2),
            api.Campos([
                ("Unidad de obra", x.unidad),
                ("Cantidad del presupuesto", _fmt(p, x.metrado, p.decimales_metrado)),
                ("Rendimiento de producción", rendimiento),
                ("Precio unitario registrado", p.moneda.formato(x.precio_unitario, p.decimales)),
            ]),
            api.Tabla(columnas, _filas_recursos(p, x)),
        ])
        if x.rendimiento <= 0:
            bloques.append(api.Parrafo(
                "Advertencia: esta partida no tiene rendimiento diario definido. "
                "No se calcula consumo por jornada."
            ))
        elif not x.acu:
            bloques.append(api.Parrafo(
                "Advertencia: la partida no tiene recursos desglosados en su APU."
            ))

    return api.Documento("Análisis de Precios Unitarios — Ecuador", bloques)


def validar_apu(p):
    avisos = []
    for x in p.hojas():
        if x.rendimiento <= 0:
            avisos.append(api.Aviso(
                f"{x.item} {x.descripcion}: no tiene rendimiento de producción diario definido.",
                partida_id=x.id,
            ))
        if not x.acu:
            avisos.append(api.Aviso(
                f"{x.item} {x.descripcion}: no tiene recursos desglosados en el APU.",
                partida_id=x.id,
            ))
        if x.acu and any(i.precio < 0 for i in x.acu):
            avisos.append(api.Aviso(
                f"{x.item} {x.descripcion}: contiene un precio de recurso negativo; revisa el dato.",
                nivel="error",
                partida_id=x.id,
            ))
    return avisos
