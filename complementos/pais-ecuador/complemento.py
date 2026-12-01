# SPDX-License-Identifier: GPL-3.0-or-later
"""Complemento de adaptación Ecuador para IngePresupuestos.

Guarda una ficha de parámetros de referencia por proyecto y añade reportes y
validaciones APU. Los datos de la ficha son una instantánea documental: no
cambian silenciosamente salarios, impuestos, precios ni cálculos del núcleo.
"""
from __future__ import annotations

import re
from ingepresupuestos import api


BLOQUES = (
    ("MAT", "MATERIALES"),
    ("MO", "MANO DE OBRA"),
    ("EQ", "EQUIPOS Y MAQUINARIA"),
    ("SC", "TRANSPORTE, SUBCONTRATOS Y OTROS"),
)
VERSION_PERFIL = "EC-APU-1"


def _numero(valor, defecto, minimo=0.0, maximo=1000000.0):
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return defecto
    if not minimo <= valor <= maximo:
        return defecto
    return float(valor)


def _texto(valor, maximo=300):
    return str(valor or "").strip()[:maximo]


def _ajustes(ajustes, presupuesto=None):
    """Lee ajustes persistidos como datos no confiables y normaliza su forma."""
    tipo = ajustes.get("tipo_obra", "privada")
    if tipo not in ("publica", "privada"):
        tipo = "privada"
    iva_defecto = 0.0
    jornada_defecto = 8.0
    moneda_defecto = "Dólares"
    if presupuesto is not None:
        jornada_defecto = _numero(presupuesto.jornada, 8.0, 1.0, 24.0)
        moneda_defecto = _texto(presupuesto.moneda.nombre, 40) or "Dólares"
        iva_defecto = next(
            (_numero(linea.pct, 0.0, 0.0, 50.0)
             for linea in presupuesto.pie if linea.es_impuesto),
            0.0,
        )
    pais = ajustes.get("pais_iso", "EC")
    if pais != "EC":
        pais = "EC"
    return {
        "perfil_version": VERSION_PERFIL,
        "pais_iso": pais,
        "tipo_obra": tipo,
        "provincia": _texto(ajustes.get("provincia"), 80),
        "canton": _texto(ajustes.get("canton"), 80),
        "modalidad_contratacion": _texto(ajustes.get("modalidad_contratacion"), 120),
        "moneda": _texto(ajustes.get("moneda"), 40) or moneda_defecto,
        "jornada_horas": _numero(ajustes.get("jornada_horas"), jornada_defecto, 1.0, 24.0),
        "iva_pct": _numero(ajustes.get("iva_pct"), iva_defecto, 0.0, 50.0),
        "fecha_referencia": _texto(ajustes.get("fecha_referencia"), 30),
        "fuente_parametros": _texto(ajustes.get("fuente_parametros"), 500),
        "fuente_iva": _texto(ajustes.get("fuente_iva"), 300),
        "fuente_rendimiento": _texto(ajustes.get("fuente_rendimiento"), 300),
        "observaciones": _texto(ajustes.get("observaciones"), 2000),
    }


def registrar(app):
    app.accion(
        "configurar-apu",
        "Configurar ficha APU Ecuador del proyecto…",
        configurar,
        ayuda="Guarda modalidad, ubicación, jornada y parámetros de referencia con el proyecto.",
    )
    app.reporte(
        "apu-ecuador",
        "Análisis de Precios Unitarios (APU) — Ecuador",
        reporte_apu,
        ayuda="Desglose de recursos, rendimiento diario y trazabilidad del proyecto.",
    )
    app.validador(
        "revision-apu-ecuador",
        "Revisión de datos APU — Ecuador",
        validar_apu,
        ayuda="Detecta datos faltantes; no certifica precios ni rendimientos.",
    )


def configurar(ctx):
    p = ctx.presupuesto
    v = _ajustes(ctx.ajustes, p)
    r = ctx.pedir_datos(
        "Ficha de parámetros APU Ecuador",
        [
            api.Dato("tipo_obra", "Tipo de obra", "opcion",
                     valor="pública" if v["tipo_obra"] == "publica" else "privada",
                     opciones=("pública", "privada")),
            api.Dato("provincia", "Provincia", "texto", valor=v["provincia"]),
            api.Dato("canton", "Cantón", "texto", valor=v["canton"]),
            api.Dato("modalidad_contratacion", "Modalidad / tipo de contratación",
                     "texto", valor=v["modalidad_contratacion"]),
            api.Dato("moneda", "Moneda del proyecto", "texto", valor=v["moneda"]),
            api.Dato("jornada_horas", "Horas por jornada", "numero",
                     valor=v["jornada_horas"], minimo=1, maximo=24,
                     decimales=2, sufijo=" h"),
            api.Dato("iva_pct", "IVA registrado en este presupuesto", "numero",
                     valor=v["iva_pct"], minimo=0, maximo=50,
                     decimales=2, sufijo="%"),
            api.Dato("fecha_referencia", "Fecha base de precios (AAAA-MM-DD)",
                     "texto", valor=v["fecha_referencia"]),
            api.Dato("fuente_parametros", "Fuente de parámetros / salarios",
                     "texto", valor=v["fuente_parametros"],
                     ayuda="Entidad, resolución, tabla sectorial, año y enlace o documento consultado."),
            api.Dato("fuente_iva", "Fuente y vigencia del IVA", "texto",
                     valor=v["fuente_iva"],
                     ayuda="Registra la disposición y vigencia aplicable; no se presume que la tasa sea permanente."),
            api.Dato("fuente_rendimiento", "Fuente de rendimientos / cuadrillas",
                     "texto", valor=v["fuente_rendimiento"],
                     ayuda="Documento, entidad, contrato, medición propia u otra fuente. No se presume oficial."),
            api.Dato("observaciones", "Observaciones técnicas", "parrafo",
                     valor=v["observaciones"]),
        ],
        texto=(
            "Esta ficha queda guardada dentro del proyecto y conserva los "
            "parámetros declarados como referencia. No modifica automáticamente "
            "los precios, el IVA, los salarios ni los rendimientos del presupuesto. "
            "Verifica y registra la fuente y vigencia de cada dato oficial."
        ),
    )
    if r is None:
        return
    r["tipo_obra"] = "publica" if r.get("tipo_obra") == "pública" else "privada"
    r["pais_iso"] = "EC"
    r["perfil_version"] = VERSION_PERFIL
    r["iva_pct"] = _numero(r.get("iva_pct"), v["iva_pct"], 0.0, 50.0)
    r["jornada_horas"] = _numero(r.get("jornada_horas"), v["jornada_horas"], 1.0, 24.0)
    ctx.guardar_ajustes(_ajustes(r, p))
    ctx.avisar(
        "La ficha APU Ecuador quedó guardada en este proyecto. "
        "Los valores son referencias documentales y no alteran los cálculos."
    )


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
            consumo_dia = (
                i.cantidad * partida.rendimiento
                if partida.rendimiento > 0 and not i.es_porcentaje else None
            )
            filas.append([
                i.codigo or "", i.descripcion, i.unidad, i.cuadrilla,
                i.cantidad, consumo_dia, i.precio, i.parcial,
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
    meta = _ajustes(p.ajustes, p)
    modalidad = "Obra pública" if meta["tipo_obra"] == "publica" else "Obra privada"
    bloques = [
        api.Parrafo(
            "Análisis basado en los recursos, precios y rendimientos registrados "
            "en el proyecto. La ficha de referencia no certifica valores oficiales "
            "ni modifica los cálculos del presupuesto."
        ),
        api.Campos([
            ("País / perfil", "Ecuador / " + meta["perfil_version"]),
            ("Modalidad", modalidad),
            ("Provincia / cantón", " / ".join(
                x for x in (meta["provincia"], meta["canton"]) if x) or "No indicado"),
            ("Contratación", meta["modalidad_contratacion"] or "No indicada"),
            ("Moneda declarada", meta["moneda"]),
            ("Jornada de referencia", f'{_fmt(p, meta["jornada_horas"], 2)} h'),
            ("IVA registrado", f'{_fmt(p, meta["iva_pct"], 2)} %'),
            ("Fecha base de referencia", meta["fecha_referencia"] or "No indicada"),
            ("Fuente de parámetros / salarios", meta["fuente_parametros"] or "No indicada"),
            ("Fuente y vigencia del IVA", meta["fuente_iva"] or "No indicada"),
            ("Fuente de rendimientos", meta["fuente_rendimiento"] or "No indicada"),
            ("Observaciones", meta["observaciones"] or "—"),
        ]),
    ]
    columnas = [
        api.Columna("Código", 9), api.Columna("Descripción", 30),
        api.Columna("Unidad", 8, "centro"), api.Columna("Cuadrilla", 9, "derecha", 3),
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
    meta = _ajustes(p.ajustes, p)
    if meta["perfil_version"] != VERSION_PERFIL:
        avisos.append(api.Aviso(
            "No se ha guardado la ficha de parámetros APU Ecuador para este proyecto."
        ))
    if not meta["fuente_parametros"]:
        avisos.append(api.Aviso(
            "No se ha indicado la fuente y vigencia de salarios o parámetros laborales."
        ))
    if not meta["fuente_rendimiento"]:
        avisos.append(api.Aviso(
            "No se ha indicado la fuente de rendimientos y cuadrillas."
        ))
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
                nivel="error", partida_id=x.id,
            ))
    return avisos
