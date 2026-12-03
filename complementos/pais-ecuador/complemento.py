# SPDX-License-Identifier: GPL-3.0-or-later
"""Complemento de adaptación Ecuador para IngePresupuestos.

Guarda una ficha de parámetros de referencia por proyecto y añade reportes y
validaciones APU. Los datos de la ficha son una instantánea documental: no
cambian silenciosamente salarios, impuestos, precios ni cálculos del núcleo.
"""
from __future__ import annotations

import csv
import io
import json
import re
import types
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


def _modulo_biblioteca(ctx):
    """Carga el validador incluido en el ZIP, sin depender de paquetes externos."""
    modulo = types.ModuleType("biblioteca_rubros_ec")
    codigo = ctx.recurso("biblioteca_rubros.py")
    if isinstance(codigo, bytes):
        codigo = codigo.decode("utf-8")
    exec(compile(codigo, "biblioteca_rubros.py", "exec"), modulo.__dict__)
    return modulo


def _biblioteca_actual(ctx, modulo):
    """Carga las plantillas iniciales y conserva cualquier personalización del usuario."""
    semilla = ctx.recurso("datos/biblioteca_rubros_inicial.json")
    if isinstance(semilla, bytes):
        semilla = semilla.decode("utf-8")
    inicial = modulo.leer_json(semilla)
    contenido = ctx.leer_datos("biblioteca_rubros.json")
    if not contenido:
        combinada = inicial
    else:
        actual = modulo.leer_json(contenido)
        # Los códigos del usuario prevalecen; solo se añaden plantillas que falten.
        combinada = modulo.combinar_biblioteca(inicial, actual)
    serializado = json.dumps(combinada, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if not contenido or json.dumps(modulo.leer_json(contenido), ensure_ascii=False, separators=(",", ":"), allow_nan=False) != serializado:
        ctx.guardar_datos("biblioteca_rubros.json", serializado)
    return combinada


def gestionar_biblioteca_rubros(ctx):
    """Consulta, importa y conserva la biblioteca compuesta en datos privados."""
    modulo = _modulo_biblioteca(ctx)
    actual = _biblioteca_actual(ctx, modulo)
    ruta = ctx.pedir_archivo(("json",))
    if ruta is None:
        lineas = [
            f"Biblioteca Ecuador: {len(actual['rubros'])} rubros disponibles.",
            "Las plantillas iniciales no contienen precios ni rendimientos oficiales.",
            "Edita y verifica cada APU según el proyecto y las cotizaciones locales.",
            "",
        ]
        for rubro in actual["rubros"][:30]:
            lineas.append(
                f"{rubro['codigo']} — {rubro['descripcion']} ({rubro['unidad']}) | "
                f"Rendimiento de plantilla: {rubro['rendimiento']:g} "
                f"unidades/jornada | {len(rubro['componentes'])} componentes"
            )
        ctx.avisar("\n".join(lineas))
        return
    try:
        with open(ruta, "rb") as archivo:
            contenido = archivo.read(modulo.MAX_JSON + 1)
    except OSError as exc:
        raise api.ErrorComplemento(f"No se pudo leer el archivo seleccionado: {exc}") from None
    importada = modulo.leer_json(contenido)
    combinada = modulo.combinar_biblioteca(actual, importada)
    nuevos = len(combinada["rubros"]) - len(actual["rubros"])
    if not ctx.preguntar(
        f"Rubros actuales: {len(actual['rubros'])}. "
        f"Rubros en archivo: {len(importada['rubros'])}. "
        f"Rubros nuevos: {nuevos if nuevos > 0 else 0}. "
        "Los códigos coincidentes se actualizarán; los demás se conservarán. "
        "¿Importar esta biblioteca?"
    ):
        ctx.avisar("No se modificó la biblioteca Ecuador.")
        return
    serializado = json.dumps(combinada, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    ctx.guardar_datos("biblioteca_rubros.json", serializado)
    ctx.avisar(
        f"Biblioteca Ecuador guardada: {len(combinada['rubros'])} rubros. "
        "Los datos quedan dentro del almacenamiento privado del complemento."
    )


def aplicar_rubro_biblioteca(ctx):
    """Traslada una composición guardada a una partida con snapshot verificable."""
    p = ctx.presupuesto
    if p.moneda.nombre != "Dólares":
        ctx.avisar("La biblioteca está expresada en USD. Cambia la moneda del proyecto a Dólares; no se realizará conversión automática.")
        return
    modulo = _modulo_biblioteca(ctx)
    base = _biblioteca_actual(ctx, modulo)
    if not base["rubros"]:
        ctx.avisar("La biblioteca está vacía. Importa primero un archivo JSON de rubros Ecuador.")
        return
    partidas = p.hojas()
    if not partidas:
        ctx.avisar("El presupuesto no contiene partidas.")
        return
    por_codigo = {f"{r['codigo']} — {r['descripcion']} [{r['clasificacion']}]": r for r in base["rubros"]}
    opciones_rubros = tuple(por_codigo)
    por_partida = {f"{x.id} — {x.item} — {x.descripcion}": x for x in partidas}
    opciones_partidas = tuple(por_partida)
    respuesta = ctx.pedir_datos(
        "Aplicar rubro de la biblioteca Ecuador",
        [
            api.Dato("rubro", "Rubro compuesto", "opcion", valor=opciones_rubros[0], opciones=opciones_rubros),
            api.Dato("partida", "Partida de destino", "opcion", valor=opciones_partidas[0], opciones=opciones_partidas),
        ],
        texto="Se reemplazará la composición APU de la partida seleccionada por todos los componentes del rubro. Revisa el código, rendimiento, fuentes, vigencias y clasificación antes de confirmar."
    )
    if respuesta is None:
        return
    rubro = por_codigo.get(respuesta.get("rubro"))
    partida = por_partida.get(respuesta.get("partida"))
    if rubro is None or partida is None:
        raise api.ErrorComplemento("La selección ya no está disponible. Vuelve a ejecutar la acción.")
    sin_precio = [
        c for c in rubro["componentes"]
        if _numero(c.get("precio"), "precio del componente", 0) <= 0
    ]
    if sin_precio:
        faltantes = ", ".join(
            f"{c['codigo']} — {c['descripcion']}" for c in sin_precio[:12]
        )
        ctx.avisar(
            "Esta plantilla APU todavía no tiene precios cotizados para todos sus "
            "componentes. No se modificó el presupuesto. Completa los precios con "
            "cotizaciones verificables e importa la biblioteca actualizada. "
            f"Componentes pendientes: {faltantes}"
        )
        return
    if any(i.es_subpartida or i.es_porcentaje for i in partida.acu):
        raise api.ErrorComplemento(
            "La partida contiene subpartidas o recursos porcentuales. "
            "No se reemplazó para evitar perder componentes que esta acción no puede reconstruir."
        )
    recursos = modulo.recursos_api(rubro)
    snapshot = modulo.snapshot_rubro(rubro)
    resumen = [
        f"Rubro: {rubro['codigo']} — {rubro['descripcion']}",
        f"Unidad: {rubro['unidad']}",
        f"Rendimiento: {rubro['rendimiento']:g} unidades por jornada de {rubro['jornada_horas']:g} horas",
        f"Componentes: {len(recursos)}",
        f"Fuente del rendimiento: {rubro['fuente']} | Vigencia: {rubro['vigencia']} | {rubro['clasificacion']}",
        "",
    ]
    for c in snapshot["componentes"][:35]:
        resumen.append(
            f"{c['tipo']} | {c['codigo']} — {c['descripcion']} | "
            f"{c['cantidad']:g} {c['unidad']} | {c['precio']:.4f} USD | "
            f"{c['clasificacion']} | {c['vigencia']} | {c['fuente']}"
        )
    if len(snapshot["componentes"]) > 35:
        resumen.append(f"… y {len(snapshot['componentes']) - 35} componentes adicionales.")
    resumen.extend([
        "",
        f"Partida destino: {partida.item} — {partida.descripcion}",
        "Se reemplazará todo el APU actual de esta partida.",
        "El rubro completo quedará guardado como snapshot histórico del proyecto.",
    ])
    if not ctx.preguntar("\n".join(resumen) + "\n\n¿Confirmas aplicar este rubro?"):
        ctx.avisar("No se modificó el APU.")
        return
    ajustes = dict(ctx.ajustes)
    try:
        historico = json.loads(ajustes.get("snapshots_rubros_ec_json", "{}"))
    except (ValueError, TypeError, RecursionError):
        historico = {}
    if not isinstance(historico, dict):
        historico = {}
    historico[str(partida.id)] = {
        "perfil": VERSION_PERFIL,
        "rubro": snapshot,
        "fecha_aplicacion": p.fecha_costos or "",
    }
    ajustes["snapshots_rubros_ec_json"] = json.dumps(historico, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if len(ajustes["snapshots_rubros_ec_json"].encode("utf-8")) > 50_000:
        raise api.ErrorComplemento("El historial de rubros supera 50 KB. Exporta una copia antes de continuar.")
    ctx.editar.reemplazar_apu(partida.id, rubro["rendimiento"], recursos, ajustes=ajustes)
    ctx.avisar(
        f"Rubro {rubro['codigo']} aplicado a {partida.item}. "
        f"Se incorporaron {len(recursos)} componentes; revisa el precio unitario recalculado."
    )



def _modulo_mano_obra(ctx):
    modulo = types.ModuleType("mano_obra_ecuador")
    codigo = ctx.recurso("mano_obra_ecuador.py")
    if isinstance(codigo, bytes):
        codigo = codigo.decode("utf-8")
    exec(compile(codigo, "mano_obra_ecuador.py", "exec"), modulo.__dict__)
    return modulo


def _catalogo_laboral_actual(ctx, modulo):
    """Carga salarios CAMICON iniciales y conserva cambios del usuario."""
    semilla = ctx.recurso("datos/mano_obra_ecuador_inicial.json")
    if isinstance(semilla, bytes):
        semilla = semilla.decode("utf-8")
    inicial = modulo.validar_catalogo(json.loads(semilla))
    crudo = ctx.leer_datos("mano_obra_ecuador.json")
    if crudo:
        actual = modulo.validar_catalogo(json.loads(crudo))
        combinada = modulo.combinar(inicial, actual)
    else:
        combinada = inicial
    serializado = json.dumps(combinada, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if not crudo or json.dumps(modulo.validar_catalogo(json.loads(crudo)), ensure_ascii=False, separators=(",", ":"), allow_nan=False) != serializado:
        ctx.guardar_datos("mano_obra_ecuador.json", serializado)
    return combinada


def gestionar_catalogo_mano_obra(ctx):
    modulo = _modulo_mano_obra(ctx)
    actual = _catalogo_laboral_actual(ctx, modulo)
    ruta = ctx.pedir_archivo(("csv",))
    if ruta is None:
        ctx.avisar(f"Catálogo laboral Ecuador: {len(actual['trabajadores'])} categorías guardadas. No se modificaron datos.")
        return
    try:
        with open(ruta, "rb") as archivo:
            contenido = archivo.read(modulo.MAX_JSON + 1)
    except OSError as exc:
        raise api.ErrorComplemento(f"No se pudo leer el CSV: {exc}") from None
    nuevo = modulo.leer_csv(contenido)
    combinado = modulo.combinar(actual, nuevo)
    if not ctx.preguntar(
        f"Categorías actuales: {len(actual['trabajadores'])}. "
        f"Registros importados: {len(nuevo['trabajadores'])}. "
        "Los códigos coincidentes se actualizarán y los demás se conservarán. ¿Continuar?"
    ):
        ctx.avisar("No se modificó el catálogo laboral.")
        return
    ctx.guardar_datos("mano_obra_ecuador.json",
                      json.dumps(combinado, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    ctx.avisar(f"Catálogo laboral guardado: {len(combinado['trabajadores'])} categorías. Verifica fuente y vigencia antes de ofertar.")



def incorporar_mano_obra_apu_ecuador(ctx):
    """Reemplaza solo las líneas MO, preservando materiales/equipos/subcontratos."""
    p = ctx.presupuesto
    if p.moneda.nombre != "Dólares":
        ctx.avisar("El costo laboral se expresa en USD. Cambia primero la moneda del proyecto a Dólares; no se hará conversión automática.")
        return
    if not p.fecha_costos:
        ctx.avisar("El proyecto no tiene fecha de costos. Registra una fecha para comprobar qué tabla salarial está vigente.")
        return
    modulo = _modulo_mano_obra(ctx)
    catalogo = _catalogo_laboral_actual(ctx, modulo)
    vigentes = [t for t in catalogo["trabajadores"]
                if modulo.vigente_en_fecha(t, p.fecha_costos)]
    if not vigentes:
        ctx.avisar(
            f"No hay categorías laborales vigentes para la fecha de costos {p.fecha_costos}. "
            "Importa la tabla sectorial que corresponda antes de continuar."
        )
        return
    partidas = p.hojas()
    if not partidas:
        ctx.avisar("El presupuesto no tiene partidas.")
        return
    por_nombre = {
        f"{t['codigo']} — {t['ocupacion']} ({t['categoria']}) — {t['remuneracion_mensual']:.2f} USD/mes [{t['clasificacion']}]": t
        for t in vigentes
    }
    opciones_partidas = tuple(f"{x.id} — {x.item} — {x.descripcion}" for x in partidas)
    por_partida = {f"{x.id} — {x.item} — {x.descripcion}": x for x in partidas}
    seleccion = ctx.pedir_datos(
        "Seleccionar partida para mano de obra Ecuador",
        [api.Dato("partida", "Partida del presupuesto", "opcion",
                  valor=opciones_partidas[0], opciones=opciones_partidas)],
        texto="Primero selecciona la partida. Después se abrirá el formulario con su rendimiento actual para evitar aplicar por error el rendimiento de otra partida."
    )
    if seleccion is None:
        return
    partida = por_partida.get(seleccion.get("partida"))
    if partida is None:
        raise api.ErrorComplemento("La partida seleccionada ya no está disponible.")
    if any(i.es_subpartida or i.es_porcentaje for i in partida.acu):
        raise api.ErrorComplemento(
            "La partida contiene subpartidas o recursos porcentuales. No se modificó para evitar pérdidas."
        )
    jornada = modulo._num(p.jornada, "jornada del proyecto", 1, 24)
    respuesta = ctx.pedir_datos(
        "Definir cuadrillas de mano de obra Ecuador",
        [
            api.Dato("rendimiento", "Rendimiento (unidades de partida por jornada)",
                     "numero", valor=max(partida.rendimiento, 0.0001),
                     minimo=0.0001, maximo=1_000_000, decimales=4),
            api.Dato("lineas", "Cuadrillas de mano de obra", "tabla", valor=[],
                     columnas=[
                         api.Dato("trabajador", "Categoría laboral", "opcion",
                                  opciones=tuple(por_nombre)),
                         api.Dato("cuadrilla", "Número de trabajadores", "numero",
                                  valor=1, minimo=0.0001, maximo=1000, decimales=3),
                         api.Dato("antiguedad", "Más de un año con el empleador", "si_no",
                                  valor=False),
                     ]),
        ],
        texto=(
            f"Partida seleccionada: {partida.item} — {partida.descripcion}. "
            f"Fecha de costos: {p.fecha_costos}. Jornada del proyecto: {jornada:g} horas. "
            "Solo se muestran categorías cuya vigencia incluye esa fecha. "
            "El costo por hora se convierte en un recurso MO de unidad hh; el núcleo "
            "calcula las horas por unidad mediante cuadrilla ÷ rendimiento × jornada. "
            "Se reemplazarán las líneas MO existentes, pero se conservarán materiales, equipos y subcontratos."
        ),
    )
    if respuesta is None:
        return
    rendimiento = modulo._num(respuesta.get("rendimiento"), "rendimiento", 0.0001, 1_000_000)
    lineas = respuesta.get("lineas") or []
    if not isinstance(lineas, list) or not lineas:
        ctx.avisar("Añade al menos una categoría laboral y su cuadrilla. No se modificó el APU.")
        return
    recursos = []
    for ins in partida.acu:
        if ins.tipo == "MO":
            continue
        recursos.append(api.RecursoAPU(
            codigo=ins.codigo, descripcion=ins.descripcion, tipo=ins.tipo,
            unidad=ins.unidad, precio=ins.precio, cantidad=ins.cantidad,
            cuadrilla=ins.cuadrilla,
        ))
    filas_snapshot = []
    vistos = set()
    resumen = [
        f"Partida: {partida.item} — {partida.descripcion}",
        f"Fecha de costos: {p.fecha_costos}",
        f"Rendimiento: {rendimiento:g} unidades/jornada",
        f"Jornada: {jornada:g} horas",
        "",
        "Líneas laborales que se incorporarán:",
    ]
    for n, fila in enumerate(lineas, 1):
        if not isinstance(fila, dict):
            raise api.ErrorComplemento(f"Fila laboral {n}: formato no válido.")
        trabajador = por_nombre.get(fila.get("trabajador"))
        if trabajador is None:
            raise api.ErrorComplemento(f"Fila laboral {n}: categoría no disponible o fuera de vigencia.")
        codigo = trabajador["codigo"].casefold()
        if codigo in vistos:
            raise api.ErrorComplemento(f"La categoría {trabajador['codigo']} está repetida; usa una sola fila con la cuadrilla total.")
        vistos.add(codigo)
        cuadrilla = modulo._num(fila.get("cuadrilla"), "cuadrilla", 0.0001, 1000)
        antiguedad = bool(fila.get("antiguedad"))
        calculo = modulo.calcular(
            trabajador["remuneracion_mensual"],
            sbu=modulo.PARAMETROS_2026["sbu"],
            aporte_patronal_pct=modulo.PARAMETROS_2026["aporte_patronal_iess_pct"],
            contribuciones_adicionales_pct=modulo.PARAMETROS_2026["contribuciones_adicionales_pct"],
            fondo_reserva=antiguedad,
            fondo_reserva_pct=modulo.PARAMETROS_2026["fondo_reserva_pct"],
            jornada_horas=jornada,
            dias_productivos_anuales=modulo.PARAMETROS_2026["dias_productivos_anuales"],
        )
        recurso = modulo.recurso_apu(trabajador, calculo, cuadrilla)
        recursos.append(recurso)
        filas_snapshot.append({
            "trabajador": trabajador,
            "antiguedad_mayor_un_anio": antiguedad,
            "cuadrilla": cuadrilla,
            "calculo": calculo,
            "recurso": {
                "codigo": recurso.codigo, "unidad": recurso.unidad,
                "precio_hora": recurso.precio,
                "cantidad_derivada": cuadrilla / rendimiento * jornada,
            },
        })
        resumen.append(
            f"- {trabajador['ocupacion']} ({trabajador['categoria']}) × {cuadrilla:g} "
            f"| USD {recurso.precio:.4f}/hh | {trabajador['clasificacion']} "
            f"| vigencia {trabajador['vigencia_desde']} a {trabajador['vigencia_hasta'] or 'abierta'} "
            f"| fuente: {trabajador['fuente']}"
        )
    if not recursos:
        raise api.ErrorComplemento("El APU debe conservar o incorporar al menos un recurso.")
    if len(recursos) > 500:
        raise api.ErrorComplemento("El APU superaría el límite de 500 recursos.")
    resumen.extend([
        "",
        f"Líneas no laborales conservadas: {len(recursos) - len(filas_snapshot)}",
        f"Líneas MO nuevas: {len(filas_snapshot)}",
        "Las líneas MO anteriores se reemplazarán. Los precios de materiales/equipos/subcontratos se conservan.",
        "El costo horario incluye las cargas configuradas en el perfil; no es salario neto.",
    ])
    if not ctx.preguntar("\\n".join(resumen) + "\\n\\n¿Confirmas actualizar el APU?"):
        ctx.avisar("No se modificó el APU.")
        return
    ajustes = dict(ctx.ajustes)
    try:
        historico = json.loads(ajustes.get("snapshots_mano_obra_apu_ec_json", "{}"))
    except (ValueError, TypeError, RecursionError):
        historico = {}
    if not isinstance(historico, dict):
        historico = {}
    historico[str(partida.id)] = {
        "fecha_costos": p.fecha_costos,
        "jornada_horas": jornada,
        "rendimiento": rendimiento,
        "parametros": dict(modulo.PARAMETROS_2026),
        "lineas": filas_snapshot,
    }
    ajustes["snapshots_mano_obra_apu_ec_json"] = json.dumps(
        historico, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if len(json.dumps(ajustes, ensure_ascii=False).encode("utf-8")) > 58_000:
        raise api.ErrorComplemento(
            "El snapshot laboral supera el espacio de ajustes del proyecto. Exporta o depura el historial antes de continuar."
        )
    ctx.editar.reemplazar_apu(partida.id, rendimiento, recursos, ajustes=ajustes)
    ctx.avisar(
        f"APU actualizado correctamente. Se incorporaron {len(filas_snapshot)} categorías laborales "
        f"y se conservaron {len(recursos) - len(filas_snapshot)} recursos no laborales. "
        "El snapshot quedó guardado en el proyecto."
    )


def calcular_mano_obra_ecuador(ctx):
    modulo = _modulo_mano_obra(ctx)
    catalogo = _catalogo_laboral_actual(ctx, modulo)
    if not catalogo["trabajadores"]:
        ctx.avisar("El catálogo laboral está vacío. Importa primero las categorías y remuneraciones con su fuente y vigencia.")
        return
    por_nombre = {
        f"{t['codigo']} — {t['ocupacion']} ({t['categoria']}) — {t['clasificacion']}": t
        for t in catalogo["trabajadores"]
    }
    opciones = tuple(por_nombre)
    r = ctx.pedir_datos(
        "Costo horario de mano de obra — Ecuador",
        [
            api.Dato("trabajador", "Categoría / ocupación", "opcion", valor=opciones[0], opciones=opciones),
            api.Dato("antiguedad", "¿Más de un año con el mismo empleador?", "si_no", valor=False),
            api.Dato("jornada", "Horas de jornada diaria", "numero", valor=8, minimo=1, maximo=24, decimales=2, sufijo=" h"),
        ],
        texto="Se usa el SBU 2026 de USD 482 y el aporte patronal IESS del 11,15%, con fuente institucional. El décimo cuarto se calcula sobre SBU; el fondo de reserva solo se incluye si corresponde por antigüedad. Revisa el régimen laboral y los parámetros antes de usar el resultado en un APU."
    )
    if r is None:
        return
    trabajador = por_nombre.get(r.get("trabajador"))
    if trabajador is None:
        raise api.ErrorComplemento("La categoría seleccionada ya no está disponible.")
    parametros = dict(modulo.PARAMETROS_2026)
    calculo = modulo.calcular(
        trabajador["remuneracion_mensual"], sbu=parametros["sbu"],
        aporte_patronal_pct=parametros["aporte_patronal_iess_pct"],
        contribuciones_adicionales_pct=parametros["contribuciones_adicionales_pct"],
        fondo_reserva=bool(r.get("antiguedad")),
        fondo_reserva_pct=parametros["fondo_reserva_pct"],
        jornada_horas=r.get("jornada", 8),
        dias_productivos_anuales=parametros["dias_productivos_anuales"],
    )
    snapshot = modulo.snapshot(trabajador, calculo, parametros)
    historial_crudo = ctx.leer_datos("snapshots_mano_obra_ec.json")
    try:
        historial = json.loads(historial_crudo) if historial_crudo else []
    except (ValueError, TypeError, RecursionError):
        historial = []
    if not isinstance(historial, list):
        historial = []
    historial.append(snapshot)
    if len(historial) > 500:
        historial = historial[-500:]
    ctx.guardar_datos("snapshots_mano_obra_ec.json",
                      json.dumps(historial, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    ctx.avisar(
        f"{trabajador['ocupacion']} — {trabajador['categoria']}\n"
        f"Remuneración mensual: USD {calculo['remuneracion_mensual']:.2f}\n"
        f"Décimo tercero provisionado: USD {calculo['decimo_tercero_mensual']:.2f}/mes\n"
        f"Décimo cuarto provisionado: USD {calculo['decimo_cuarto_mensual']:.2f}/mes\n"
        f"Vacaciones (referencia informativa, no sumada): USD {calculo['vacaciones_mensual_informativo']:.2f}/mes\n"
        f"Aporte patronal IESS (11,15%): USD {calculo['aporte_patronal_iess_mensual']:.2f}/mes\n"
        f"Contribución adicional de planillas (1%, separada del IESS): USD {calculo['contribuciones_adicionales_mensual']:.2f}/mes\n"
        f"Fondo de reserva: USD {calculo['fondo_reserva_mensual']:.2f}/mes\n"
        f"Costo laboral anual estimado: USD {calculo['costo_laboral_anual']:.2f}/año\n"
        f"Costo laboral mensual promedio: USD {calculo['costo_laboral_mensual']:.2f}/mes\n"
        f"Días productivos anuales: {calculo['dias_productivos_anuales']:.0f}\n"
        f"Costo horario normal: USD {calculo['costo_hora_normal']:.4f}/h\n"
        f"Costo por jornada: USD {calculo['costo_jornada']:.2f}\n"
        f"Hora suplementaria referencial (1,5): USD {calculo['hora_suplementaria_referencial']:.4f}\n"
        f"Hora extraordinaria referencial (2,0): USD {calculo['hora_extraordinaria_referencial']:.4f}\n\n"
        "Cálculo referencial: no incluye contribuciones adicionales, seguros, indemnizaciones ni reglas especiales. "
        "Las horas suplementarias y extraordinarias requieren validar horario, autorización y régimen. "
        f"Fuentes: {parametros['fuente_sbu']}; {parametros['fuente_iess']}; {parametros['fuente_fondo_reserva']}. Snapshot guardado."
    )



def aplicar_comercial_al_pie(ctx):
    """Lleva indirectos/utilidad al Pie real del presupuesto, sin duplicar."""
    p = ctx.presupuesto
    if p.moneda.nombre != "Dólares":
        raise api.ErrorComplemento("El Pie Ecuador requiere que el proyecto use Dólares (USD). No se hizo ninguna conversión.")
    v = _politica_comercial(ctx.ajustes)
    if v["modo"] != "oferta":
        raise api.ErrorComplemento(
            "Para aplicar los porcentajes al Pie, selecciona primero el modo «oferta» "
            "en la configuración comercial. El modo APU permanece como simulación."
        )
    if v["partidas"]:
        raise api.ErrorComplemento(
            "Hay porcentajes particulares por partida. El Pie general no puede "
            "representar esos valores distintos; conserva la simulación por rubro "
            "y no los apliques como porcentaje global."
        )
    categorias = [
        (clave, titulo, v["categorias"][clave])
        for clave, titulo in _CATEGORIAS_INDIRECTOS
        if v["categorias"][clave] > 0
    ]
    suma_cat = sum(x[2] for x in categorias)
    if not categorias and v["indirectos_general_pct"] > 0:
        categorias = [("indirectos_general_pct", "Gastos indirectos", v["indirectos_general_pct"])]
    elif categorias and abs(suma_cat - v["indirectos_general_pct"]) > 0.01:
        raise api.ErrorComplemento(
            "El porcentaje general de indirectos no coincide con la suma del "
            "desglose por categorías. Ajusta los valores para evitar diferencias."
        )
    iva = next((x.pct for x in p.pie if x.es_impuesto), 0.0)
    lineas = []
    for clave, nombre, pct in categorias:
        codigo = "EC_" + clave.upper()
        lineas.append(api.RubroPie(codigo, nombre, "pct_cd", pct, True, True))
    if categorias:
        lineas.append(api.RubroPie("SUB_CD_IND", "Subtotal costo directo + indirectos", "subtotal", 0, True, False))
    if v["utilidad_general_pct"] > 0:
        lineas.append(api.RubroPie("UTIL", "Utilidad", "pct_sub",
                                   v["utilidad_general_pct"], True, True))
    lineas.append(api.RubroPie("SUB", "Subtotal", "subtotal", 0, True, False))
    if iva > 0:
        lineas.append(api.RubroPie("IVA", "IVA", "pct_sub", iva, True, True))
    resumen = [
        "Se reemplazarán las líneas actuales del Pie por esta estructura:",
        *[f"{x.nombre}: {x.pct:g}%" if x.tipo != "subtotal" else x.nombre for x in lineas],
        "",
        "Los indirectos se aplican al costo directo; la utilidad se calcula "
        "sobre el subtotal posterior a indirectos. El IVA se aplica al "
        "subtotal final. Los detalles de gastos generales existentes se "
        "conservan en la base, pero ya no aparecerán si sus códigos no están "
        "en las líneas nuevas.",
        "",
        "Esta operación sustituye las líneas actuales del Pie. No cambia los "
        "precios unitarios ni los APU. Los porcentajes personalizados por "
        "partida no se pueden convertir a un Pie global."
    ]
    if not ctx.preguntar("\n".join(resumen) + "\n\n¿Aplicar esta estructura al presupuesto?"):
        ctx.avisar("No se modificó el Pie del presupuesto.")
        return
    nuevos = dict(ctx.ajustes)
    nuevos["pie_ecuador_aplicado"] = "1"
    nuevos["pie_ecuador_version"] = "EC-PIE-1"
    ctx.editar.reemplazar_pie(lineas, ajustes=nuevos)
    ctx.avisar(
        "El Pie del presupuesto se actualizó mediante una transacción deshacible. "
        "Revisa el resumen y los reportes antes de presentar la oferta."
    )



def _indices_ipco_actuales(ctx):
    """Carga series INEC definitivas incluidas y combina las importadas por el usuario."""
    semilla_cruda = ctx.recurso("datos/indices_ipco_inicial.json")
    if isinstance(semilla_cruda, bytes):
        semilla_cruda = semilla_cruda.decode("utf-8")
    try:
        semilla = json.loads(semilla_cruda)
    except (ValueError, TypeError, RecursionError):
        raise api.ErrorComplemento("La biblioteca inicial de índices IPCO no es válida.") from None
    crudo = ctx.leer_datos("indices_ipco_ecuador.json")
    if crudo:
        try:
            actual = json.loads(crudo)
        except (ValueError, TypeError, RecursionError):
            raise api.ErrorComplemento("La base de índices está dañada.") from None
        if not isinstance(actual, dict) or actual.get("pais_iso") != "EC" or not isinstance(actual.get("indices"), list):
            raise api.ErrorComplemento("La estructura de la base de índices no es compatible.")
        por_clave = {
            (x.get("codigo"), x.get("periodo"), x.get("ambito")): x
            for x in semilla["indices"] if isinstance(x, dict)
        }
        # Los datos importados por el usuario prevalecen sobre la semilla.
        for x in actual["indices"]:
            if isinstance(x, dict):
                por_clave[(x.get("codigo"), x.get("periodo"), x.get("ambito"))] = x
        base = dict(semilla)
        base["indices"] = list(por_clave.values())
    else:
        base = semilla
    serializado = json.dumps(base, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if not crudo or json.dumps(json.loads(crudo), ensure_ascii=False, separators=(",", ":"), allow_nan=False) != serializado:
        ctx.guardar_datos("indices_ipco_ecuador.json", serializado)
    return base


def gestionar_reajuste_precios_ecuador(ctx):
    """Consulta series INEC incluidas o importa actualizaciones CSV trazables."""
    archivo = ctx.pedir_archivo(("csv",))
    if not archivo:
        base = _indices_ipco_actuales(ctx)
        por_codigo = {}
        for fila in base["indices"]:
            por_codigo.setdefault(fila["codigo"], []).append(fila)
        lineas = [
            f"Biblioteca IPCO Ecuador: {len(base['indices'])} índices oficiales.",
            "Fuente: archivo oficial INEC IPCO Nivel Nacional, octubre 2026.",
            "Incluye 103 series con datos de octubre 2025, septiembre 2026 y octubre 2026; conserva históricos mensuales de series seleccionadas.",
            "El archivo oficial de octubre 2026 incorpora septiembre ya revisado y el dato de octubre.",
            "Los índices no sustituyen los coeficientes de la fórmula contractual.",
            "",
        ]
        for codigo, filas in sorted(por_codigo.items()):
            filas.sort(key=lambda x: x["periodo"])
            lineas.append(
                f"{codigo} — {filas[0].get('nombre', codigo)} | "
                f"{filas[0]['periodo']} a {filas[-1]['periodo']} | "
                f"último índice definitivo: {filas[-1]['valor']:g}"
            )
        ctx.avisar("\n".join(lineas))
        return
    if isinstance(archivo, tuple):
        posible_contenido = archivo[-1]
        if isinstance(posible_contenido, bytes):
            contenido = posible_contenido
        else:
            ruta = archivo[0]
            try:
                with open(ruta, "rb") as entrada:
                    contenido = entrada.read(5 * 1024 * 1024 + 1)
            except OSError as exc:
                raise api.ErrorComplemento(f"No se pudo leer el CSV seleccionado: {exc}") from None
    elif isinstance(archivo, bytes):
        contenido = archivo
    elif isinstance(archivo, str) or hasattr(archivo, "__fspath__"):
        try:
            with open(archivo, "rb") as entrada:
                contenido = entrada.read(5 * 1024 * 1024 + 1)
        except OSError as exc:
            raise api.ErrorComplemento(f"No se pudo leer el CSV seleccionado: {exc}") from None
    else:
        raise api.ErrorComplemento("No se recibió un archivo CSV válido.")
    if not isinstance(contenido, bytes) or len(contenido) > 5 * 1024 * 1024:
        raise api.ErrorComplemento("El CSV debe pesar como máximo 5 MB.")
    try:
        lector = csv.DictReader(io.StringIO(contenido.decode("utf-8-sig")))
        requeridos = {"codigo", "periodo", "ambito", "valor", "fuente", "clasificacion"}
        if not lector.fieldnames or not requeridos.issubset(set(lector.fieldnames)):
            raise ValueError("Columnas requeridas: codigo,periodo,ambito,valor,fuente,clasificacion.")
        filas = []
        for n, f in enumerate(lector, 2):
            codigo = _texto(f.get("codigo"), 80).upper()
            periodo = _texto(f.get("periodo"), 7)
            ambito = _texto(f.get("ambito"), 100)
            fuente = _texto(f.get("fuente"), 500)
            clasificacion = _texto(f.get("clasificacion"), 20).lower()
            valor = _valor_csv(f.get("valor"))
            if not codigo or not re.fullmatch(r"\d{4}-\d{2}", periodo):
                raise ValueError(f"Fila {n}: período inválido; usa YYYY-MM.")
            if valor is None or valor <= 0 or not fuente:
                raise ValueError(f"Fila {n}: índice positivo y fuente obligatorios.")
            if clasificacion not in ("oficial", "referencial", "personalizada"):
                raise ValueError(f"Fila {n}: clasificación inválida.")
            filas.append({"codigo": codigo, "periodo": periodo, "ambito": ambito,
                          "valor": valor, "fuente": fuente, "clasificacion": clasificacion})
        if not filas or len(filas) > 20000:
            raise ValueError("El CSV debe contener entre 1 y 20.000 filas.")
    except (UnicodeDecodeError, csv.Error, ValueError, TypeError) as exc:
        raise api.ErrorComplemento(f"No se importó: {exc}") from None
    base = _indices_ipco_actuales(ctx)
    por_clave = {(x.get("codigo"), x.get("periodo"), x.get("ambito")): x
                 for x in base["indices"] if isinstance(x, dict)}
    for x in filas:
        por_clave[(x["codigo"], x["periodo"], x["ambito"])] = x
    base["indices"] = list(por_clave.values())
    ctx.guardar_datos("indices_ipco_ecuador.json",
                      json.dumps(base, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    ctx.avisar(f"Se guardaron {len(filas)} índices con fuente y clasificación. La importación no modifica contratos ni planillas.")



def configurar_formula_contractual_ecuador(ctx):
    """Carga el snapshot de fórmula contractual que utilizará Control de Obra."""
    archivo = ctx.pedir_archivo(("json",))
    if not archivo:
        return
    if isinstance(archivo, tuple):
        archivo = archivo[-1]
    if isinstance(archivo, bytes):
        contenido = archivo
    elif isinstance(archivo, str):
        try:
            with open(archivo, "rb") as fh:
                contenido = fh.read(2_000_001)
        except OSError as exc:
            raise api.ErrorComplemento(f"No se pudo leer el archivo: {exc}") from None
    else:
        raise api.ErrorComplemento("No se recibió un archivo JSON válido.")
    if len(contenido) > 2_000_000:
        raise api.ErrorComplemento("La fórmula contractual supera 2 MB.")
    try:
        datos = json.loads(contenido.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError, TypeError):
        raise api.ErrorComplemento("El archivo de fórmula debe ser JSON UTF-8 válido.") from None
    if not isinstance(datos, dict) or datos.get("pais_iso") != "EC" or datos.get("esquema") != 1:
        raise api.ErrorComplemento("El archivo debe declarar pais_iso='EC' y esquema=1.")
    if datos.get("modalidad") != "precios_unitarios":
        raise api.ErrorComplemento("Solo se admite reajuste para contratos por precios unitarios.")
    fecha_base = str(datos.get("fecha_base") or "")
    if not re.fullmatch(r"\d{4}-\d{2}", fecha_base):
        raise api.ErrorComplemento("fecha_base debe tener formato YYYY-MM.")
    ambito = _texto(datos.get("ambito"), 100)
    if not ambito:
        raise api.ErrorComplemento("El ámbito contractual es obligatorio.")
    anticipo = _numero(datos.get("anticipo_pct"), -1, 0, 1)
    if not 0 <= anticipo <= 1:
        raise api.ErrorComplemento("anticipo_pct debe ser una proporción entre 0 y 1.")
    cuadrilla_base = _numero(datos.get("cuadrilla_base"), -1, 0.000001, 1_000_000)
    if cuadrilla_base <= 0:
        raise api.ErrorComplemento("cuadrilla_base debe ser mayor que cero.")
    cuadrilla_codigo = _texto(datos.get("cuadrilla_codigo") or "B1", 80).upper()
    filas = datos.get("componentes")
    if not isinstance(filas, list) or not 1 <= len(filas) <= 11:
        raise api.ErrorComplemento("La fórmula debe contener entre 1 y 11 componentes.")
    modulo = _modulo_reajuste(ctx)
    componentes = []
    normalizados = []
    for n, fila in enumerate(filas, 1):
        if not isinstance(fila, dict):
            raise api.ErrorComplemento(f"Componente {n}: formato inválido.")
        codigo = _texto(fila.get("codigo"), 80).upper()
        nombre = _texto(fila.get("nombre"), 160)
        tipo = str(fila.get("tipo") or "principal")
        coef = _numero(fila.get("coeficiente"), -1, 0, 1)
        if tipo == "mano_obra":
            componentes.append(modulo.Componente(codigo, nombre, coef, tipo))
            normalizados.append({"codigo": codigo, "nombre": nombre,
                                 "coeficiente": coef, "tipo": tipo})
        else:
            indice_base = _numero(fila.get("indice_base"), -1, 0.000001, 1e12)
            fuente_base = _texto(fila.get("fuente_base"), 500)
            vigencia_base = _texto(fila.get("vigencia_base"), 7)
            if not re.fullmatch(r"\d{4}-\d{2}", vigencia_base):
                raise api.ErrorComplemento(f"Componente {codigo}: vigencia_base debe ser YYYY-MM.")
            if vigencia_base != fecha_base:
                raise api.ErrorComplemento(f"Componente {codigo}: vigencia_base debe coincidir con fecha_base del contrato ({fecha_base}).")
            componentes.append(modulo.Componente(
                codigo, nombre, coef, tipo, indice_base, indice_base,
                fuente_base, vigencia_base, vigencia_base))
            normalizados.append({
                "codigo": codigo, "nombre": nombre, "coeficiente": coef,
                "tipo": tipo, "indice_base": indice_base,
                "fuente_base": fuente_base, "vigencia_base": vigencia_base,
            })
    try:
        modulo.validar_formula(componentes)
    except modulo.ErrorReajuste as exc:
        raise api.ErrorComplemento(str(exc)) from None
    contrato = {
        "pais_iso": "EC", "esquema": 1, "activo": True,
        "modalidad": "precios_unitarios", "fecha_base": fecha_base,
        "ambito": ambito, "anticipo_pct": anticipo,
        "cuadrilla_base": cuadrilla_base,
        "cuadrilla_codigo": cuadrilla_codigo,
        "componentes": normalizados,
    }
    serializado = json.dumps(contrato, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if len(serializado.encode("utf-8")) > 50_000:
        raise api.ErrorComplemento("La fórmula contractual supera el límite de 50 KB.")
    if not ctx.preguntar(
        f"Fórmula contractual Ecuador\nFecha base: {fecha_base}\nÁmbito: {ambito}\n"
        f"Anticipo proporcional: {anticipo * 100:.3f}%\nCuadrilla base Bo: {cuadrilla_base:g}\n"
        f"Componentes: {len(normalizados)}\n\n"
        "Se guardará una copia de la fórmula en este proyecto. Los índices mensuales "
        "se tomarán de la base importada por separado. El cálculo de cada planilla "
        "se mostrará como provisional y no modifica metrados ni valores contractuales. "
        "¿Guardar esta fórmula?"
    ):
        ctx.avisar("No se modificó la fórmula contractual.")
        return
    ajustes = dict(ctx.ajustes)
    ajustes["reajuste_ecuador_contrato_json"] = serializado
    ctx.editar.agregar_metrados([], ajustes=ajustes)
    ctx.avisar("Fórmula contractual Ecuador guardada como snapshot del proyecto. Importa los índices IPCO/IPC del período para calcular el reajuste en Control de Obra.")


def _modulo_reajuste(ctx):
    modulo = types.ModuleType("reajuste_precios_ecuador")
    codigo = ctx.recurso("reajuste_precios_ecuador.py")
    if isinstance(codigo, bytes):
        codigo = codigo.decode("utf-8")
    exec(compile(codigo, "reajuste_precios_ecuador.py", "exec"), modulo.__dict__)
    return modulo


def gestionar_expediente_contractual_ecuador(ctx):
    """Registra y consulta cronograma, reprogramaciones y eventos de planillas."""
    datos = ctx.expediente_contractual_ecuador("listar")
    partidas = datos.get("partidas", [])
    planillas = datos.get("planillas", [])
    if not partidas:
        ctx.avisar("El proyecto no tiene partidas para registrar en el expediente contractual.")
        return
    op = ctx.pedir_datos(
        "Expediente contractual Ecuador",
        [api.Dato(
            "operacion", "Qué deseas gestionar", "opcion",
            valor="cronograma",
            opciones=(
                "cronograma", "fechas_partida", "reprogramacion",
                "eventos_planilla", "criterio_reajuste", "consultar_partida",
            ),
        )],
        texto=(
            "Registra información contractual documentada. El complemento "
            "no determina por sí solo responsabilidades ni selecciona índices "
            "de reajuste; las decisiones requieren revisión y soporte."
        ),
    )
    if op is None:
        return
    accion = op["operacion"]
    por_partida = {
        f'{x["id"]} — {x.get("item") or ""} — {x.get("descripcion") or ""}': x["id"]
        for x in partidas
    }
    por_planilla = {
        f'{x["id"]} — {x.get("periodo_hasta") or "sin período"} — {x.get("estado") or ""}': x["id"]
        for x in planillas
    }
    if accion == "cronograma":
        r = ctx.pedir_datos("Cronograma contractual aprobado", [
            api.Dato("fecha_inicio", "Inicio contractual (AAAA-MM-DD)", "texto"),
            api.Dato("fecha_fin", "Fin contractual (AAAA-MM-DD)", "texto"),
            api.Dato("documento", "Documento contractual / cronograma", "texto"),
            api.Dato("version", "Versión o revisión", "texto", valor="1"),
            api.Dato("aprobado_en", "Fecha de aprobación (AAAA-MM-DD)", "texto"),
            api.Dato("aprobado_por", "Aprobado por", "texto"),
            api.Dato("observaciones", "Observaciones", "parrafo"),
        ])
        if r is None:
            return
        ctx.expediente_contractual_ecuador("cronograma", r)
    elif accion == "fechas_partida":
        r = ctx.pedir_datos("Fechas y desfase de una partida", [
            api.Dato("partida", "Partida", "opcion", valor=next(iter(por_partida)), opciones=tuple(por_partida)),
            api.Dato("inicio_contractual", "Inicio contractual (AAAA-MM-DD)", "texto"),
            api.Dato("fin_contractual", "Fin contractual (AAAA-MM-DD)", "texto"),
            api.Dato("inicio_real", "Inicio real (AAAA-MM-DD)", "texto"),
            api.Dato("fin_real", "Fin real (AAAA-MM-DD)", "texto"),
            api.Dato("causa_desfase", "Causa / estado de revisión", "opcion", valor="pendiente_revision",
                     opciones=("sin_desfase", "contratista", "entidad_contratante", "fuerza_mayor", "concurrente", "pendiente_revision", "otra")),
            api.Dato("soporte", "Bitácora, informe u otro soporte", "texto"),
            api.Dato("observaciones", "Observaciones", "parrafo"),
        ])
        if r is None:
            return
        pid = por_partida.get(r.pop("partida"))
        if pid is None:
            raise api.ErrorComplemento("La partida seleccionada no está disponible.")
        r["partida_id"] = pid
        ctx.expediente_contractual_ecuador("fechas_partida", r)
    elif accion == "reprogramacion":
        r = ctx.pedir_datos("Registrar reprogramación de partida", [
            api.Dato("partida", "Partida", "opcion", valor=next(iter(por_partida)), opciones=tuple(por_partida)),
            api.Dato("revision", "Número de revisión", "entero", valor=1, minimo=1, maximo=9999),
            api.Dato("inicio", "Inicio reprogramado (AAAA-MM-DD)", "texto"),
            api.Dato("fin", "Fin reprogramado (AAAA-MM-DD)", "texto"),
            api.Dato("estado", "Estado", "opcion", valor="pendiente", opciones=("pendiente", "aprobada", "rechazada")),
            api.Dato("fecha_aprobacion", "Fecha de aprobación (si aplica)", "texto"),
            api.Dato("documento", "Documento de aprobación", "texto"),
            api.Dato("causa", "Causa", "opcion", valor="otra",
                     opciones=("sin_desfase", "contratista", "entidad_contratante", "fuerza_mayor", "concurrente", "pendiente_revision", "otra")),
            api.Dato("observaciones", "Observaciones", "parrafo"),
        ])
        if r is None:
            return
        pid = por_partida.get(r.pop("partida"))
        if pid is None:
            raise api.ErrorComplemento("La partida seleccionada no está disponible.")
        r["partida_id"] = pid
        ctx.expediente_contractual_ecuador("reprogramacion", r)
    elif accion == "eventos_planilla":
        if not planillas:
            ctx.avisar("No existen planillas registradas en el proyecto.")
            return
        r = ctx.pedir_datos("Presentación y pago de planilla", [
            api.Dato("planilla", "Planilla", "opcion", valor=next(iter(por_planilla)), opciones=tuple(por_planilla)),
            api.Dato("presentada_en", "Fecha de presentación (AAAA-MM-DD)", "texto"),
            api.Dato("pagada_en", "Fecha de pago (AAAA-MM-DD)", "texto"),
            api.Dato("soporte_presentacion", "Oficio / constancia de presentación", "texto"),
            api.Dato("soporte_pago", "Comprobante de pago", "texto"),
            api.Dato("observaciones", "Observaciones", "parrafo"),
        ])
        if r is None:
            return
        vid = por_planilla.get(r.pop("planilla"))
        if vid is None:
            raise api.ErrorComplemento("La planilla seleccionada no está disponible.")
        r["valorizacion_id"] = vid
        ctx.expediente_contractual_ecuador("eventos_planilla", r)
    elif accion == "criterio_reajuste":
        if not planillas:
            ctx.avisar("No existen planillas registradas en el proyecto.")
            return
        r = ctx.pedir_datos("Criterio revisado de reajuste por partida", [
            api.Dato("planilla", "Planilla", "opcion", valor=next(iter(por_planilla)), opciones=tuple(por_planilla)),
            api.Dato("partida", "Partida", "opcion", valor=next(iter(por_partida)), opciones=tuple(por_partida)),
            api.Dato("periodo_programado", "Período programado (AAAA-MM)", "texto"),
            api.Dato("periodo_ejecucion", "Período de ejecución (AAAA-MM)", "texto"),
            api.Dato("causa_desfase", "Causa", "opcion", valor="pendiente_revision",
                     opciones=("sin_desfase", "contratista", "entidad_contratante", "fuerza_mayor", "concurrente", "pendiente_revision", "otra")),
            api.Dato("criterio_indice", "Criterio de índice", "opcion", valor="pendiente_revision",
                     opciones=("cronograma_vigente", "cronograma_original", "revision_manual", "pendiente_revision")),
            api.Dato("periodo_indice_aplicado", "Período de índice aplicado (AAAA-MM)", "texto"),
            api.Dato("soporte", "Soporte documental", "texto"),
            api.Dato("revisado_por", "Responsable de revisión", "texto"),
            api.Dato("revisado_en", "Fecha de revisión (AAAA-MM-DD)", "texto"),
            api.Dato("observaciones", "Observaciones", "parrafo"),
        ])
        if r is None:
            return
        vid = por_planilla.get(r.pop("planilla"))
        pid = por_partida.get(r.pop("partida"))
        if vid is None or pid is None:
            raise api.ErrorComplemento("La planilla o partida seleccionada no está disponible.")
        r.update({"valorizacion_id": vid, "partida_id": pid})
        ctx.expediente_contractual_ecuador("criterio_reajuste", r)
    else:
        r = ctx.pedir_datos("Consultar expediente de partida", [
            api.Dato("partida", "Partida", "opcion", valor=next(iter(por_partida)), opciones=tuple(por_partida)),
        ] + ([api.Dato("planilla", "Planilla (opcional)", "opcion", valor=next(iter(por_planilla)), opciones=tuple(por_planilla))]
             if planillas else []))
        if r is None:
            return
        pid = por_partida.get(r["partida"])
        vid = por_planilla.get(r["planilla"]) if r.get("planilla") else None
        expediente = ctx.expediente_contractual_ecuador(
            "partida", {"partida_id": pid, "valorizacion_id": vid} if vid else {"partida_id": pid})
        ctx.avisar(json.dumps(expediente, ensure_ascii=False, indent=2)[:12000])
        return
    ctx.avisar("El expediente contractual Ecuador se guardó en la base de datos del proyecto. No se ha inferido responsabilidad ni se ha cambiado automáticamente el cálculo de reajuste.")

def registrar(app):
    app.accion(
        "gestionar-expediente-contractual-ecuador",
        "Gestionar expediente contractual, cronograma y planillas Ecuador…",
        gestionar_expediente_contractual_ecuador,
        ayuda="Registra cronograma contractual, fechas por partida, reprogramaciones, hitos de presentación/pago y criterios revisados de reajuste; conserva soportes y no infiere responsabilidades.",
    )
    app.accion(
        "configurar-formula-contractual-ecuador",
        "Configurar fórmula contractual y anticipo Ecuador…",
        configurar_formula_contractual_ecuador,
        ayuda="Carga y valida el snapshot de fórmula, coeficientes, fecha base, anticipo y cuadrilla contractual para Control de Obra.",
    )
    app.accion(
        "gestionar-reajuste-precios-ecuador",
        "Importar índices IPCO/IPC para reajuste de precios Ecuador…",
        gestionar_reajuste_precios_ecuador,
        ayuda="Importa índices mensuales del INEC por código, período y ámbito, con fuente y clasificación.",
    )
    app.accion(
        "gestionar-catalogo-mano-obra-ecuador",
        "Importar / consultar salarios sectoriales y categorías laborales Ecuador…",
        gestionar_catalogo_mano_obra,
        ayuda="Importa CSV de categorías ocupacionales con remuneración mensual, clasificación, fuente y vigencia.",
    )
    app.accion(
        "incorporar-mano-obra-apu-ecuador",
        "Incorporar mano de obra al APU Ecuador…",
        incorporar_mano_obra_apu_ecuador,
        ayuda="Aplica costos horarios de categorías vigentes a las líneas MO del APU; conserva los demás recursos y guarda snapshot.",
    )
    app.accion(
        "calcular-costo-mano-obra-ecuador",
        "Calcular costo horario de mano de obra Ecuador…",
        calcular_mano_obra_ecuador,
        ayuda="Calcula remuneración, décimos, vacaciones, aporte patronal IESS y fondo de reserva cuando corresponde; guarda snapshot.",
    )
    app.accion(
        "gestionar-biblioteca-rubros-ecuador",
        "Importar / consultar biblioteca de rubros APU Ecuador…",
        gestionar_biblioteca_rubros,
        ayuda="Importa archivos JSON de rubros compuestos y conserva la biblioteca en el almacenamiento privado del complemento.",
    )
    app.accion(
        "aplicar-rubro-biblioteca-ecuador",
        "Aplicar rubro completo de la biblioteca al APU…",
        aplicar_rubro_biblioteca,
        ayuda="Selecciona un rubro y una partida; reemplaza el APU tras mostrar todos los componentes y conservar un snapshot.",
    )
    app.accion(
        "gestionar-base-ecuador",
        "Consultar / importar base de datos Ecuador…",
        gestionar_base_ecuador,
        ayuda="Consulta los catálogos instalados e importa registros propios desde CSV con fuente y vigencia.",
    )
    app.accion(
        "aplicar-catalogo-apu-ecuador",
        "Aplicar precios del catálogo al APU del proyecto…",
        aplicar_catalogo_apu,
        ayuda="Busca coincidencias exactas por código, tipo y unidad; muestra una vista previa y pide confirmación antes de cambiar precios del proyecto.",
    )
    app.accion(
        "armar-apu-ecuador",
        "Armar / reemplazar APU desde el catálogo Ecuador…",
        armar_apu_ecuador,
        ayuda="Incorpora materiales y equipos documentados, conserva la mano de obra y otros recursos existentes, y guarda fuente y vigencia del catálogo.",
    )
    app.accion(
        "aplicar-comercial-al-pie-ecuador",
        "Aplicar indirectos y utilidad al Pie del presupuesto…",
        aplicar_comercial_al_pie,
        ayuda="Traslada porcentajes generales de oferta al Pie real, sustituyendo las líneas actuales tras confirmación; no modifica los APU.",
    )
    app.accion(
        "configurar-comercial",
        "Configurar indirectos y utilidad de oferta Ecuador…",
        configurar_comercial,
        ayuda="Define dónde se presenta la utilidad y el porcentaje general o por rubro; no duplica el pie del núcleo.",
    )
    app.reporte(
        "simulacion-oferta-ecuador",
        "Simulación de utilidad y oferta — Ecuador",
        reporte_oferta,
        ayuda="Compara precios base y precios simulados; no modifica el presupuesto original.",
    )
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


# ── Costos indirectos y utilidad comercial ────────────────────────────────────
# El núcleo mantiene el cálculo oficial del Pie. Esta herramienta prepara una
# simulación paralela por partida, sin escribir precios ni alterar el total.
_CATEGORIAS_INDIRECTOS = (
    ("ind_admin_pct", "Administración y oficina"),
    ("ind_tecnico_pct", "Personal técnico y administrativo"),
    ("ind_seguro_pct", "Seguros y garantías"),
    ("ind_financiero_pct", "Costos financieros"),
    ("ind_logistica_pct", "Movilización y logística"),
    ("ind_otros_pct", "Otros indirectos"),
)


def _filas_personalizadas(ajustes):
    crudo = ajustes.get("ajustes_partidas_json", "[]")
    try:
        datos = json.loads(crudo) if isinstance(crudo, str) else []
    except (ValueError, TypeError, RecursionError):
        datos = []
    salida = {}
    if not isinstance(datos, list):
        return salida
    for fila in datos[:2000]:
        if not isinstance(fila, dict):
            continue
        pid = _texto(fila.get("partida_id"), 30)
        if not pid.isdigit():
            continue
        salida[pid] = {
            "utilidad_pct": _numero(fila.get("utilidad_pct"), 0.0, 0.0, 100.0),
            "indirectos_pct": _numero(fila.get("indirectos_pct"), 0.0, 0.0, 100.0),
        }
    return salida


def _politica_comercial(ajustes):
    modo = ajustes.get("utilidad_modo", "oferta")
    if modo not in ("apu", "oferta"):
        modo = "oferta"
    categorias = {
        clave: _numero(ajustes.get(clave), 0.0, 0.0, 100.0)
        for clave, _ in _CATEGORIAS_INDIRECTOS
    }
    return {
        "modo": modo,
        "utilidad_general_pct": _numero(ajustes.get("utilidad_general_pct"), 0.0, 0.0, 100.0),
        "indirectos_general_pct": _numero(ajustes.get("indirectos_general_pct"), 0.0, 0.0, 100.0),
        "categorias": categorias,
        "partidas": _filas_personalizadas(ajustes),
    }


def configurar_comercial(ctx):
    p = ctx.presupuesto
    v = _politica_comercial(ctx.ajustes)
    partidas = p.hojas()
    if not partidas:
        raise api.ErrorComplemento("El presupuesto no contiene partidas.")
    filas_actuales = []
    for x in partidas:
        pid = str(x.id)
        actual = v["partidas"].get(pid, {})
        filas_actuales.append({
            "partida_id": pid,
            "utilidad_pct": actual.get("utilidad_pct", v["utilidad_general_pct"]),
            "indirectos_pct": actual.get("indirectos_pct", v["indirectos_general_pct"]),
        })
    columnas = (
        api.Dato("partida_id", "ID de partida", "texto"),
        api.Dato("utilidad_pct", "Utilidad %", "numero", minimo=0, maximo=100, decimales=2),
        api.Dato("indirectos_pct", "Indirectos %", "numero", minimo=0, maximo=100, decimales=2),
    )
    campos = [
        api.Dato("utilidad_modo", "Presentación de la utilidad", "opcion",
                 valor=v["modo"], opciones=("apu", "oferta"),
                 ayuda="APU: indirectos y utilidad se muestran dentro del PU simulado. Oferta: se muestran como componentes separados."),
        api.Dato("indirectos_general_pct", "Indirectos generales por partida",
                 "numero", valor=v["indirectos_general_pct"], minimo=0, maximo=100,
                 decimales=2, sufijo="%"),
        api.Dato("utilidad_general_pct", "Utilidad general por partida",
                 "numero", valor=v["utilidad_general_pct"], minimo=0, maximo=100,
                 decimales=2, sufijo="%"),
    ]
    for clave, titulo in _CATEGORIAS_INDIRECTOS:
        campos.append(api.Dato(clave, titulo + " (% del costo directo)",
                               "numero", valor=v["categorias"][clave],
                               minimo=0, maximo=100, decimales=2, sufijo="%"))
    campos.append(api.Dato(
        "ajustes_partidas", "Porcentajes particulares por rubro", "tabla",
        valor=filas_actuales, columnas=columnas,
        ayuda="Cada fila identifica una partida y permite sustituir sus porcentajes generales. No se cambian los APU originales."
    ))
    r = ctx.pedir_datos(
        "Costos indirectos y utilidad — Ecuador",
        campos,
        texto=(
            "Los porcentajes de indirectos desglosados se suman y se aplican "
            "sobre el costo directo de cada partida. La utilidad se calcula "
            "sobre costo directo más indirectos. Los porcentajes particulares "
            "de la tabla sustituyen los generales para esa partida. "
            "Esta es una simulación: no modifica el Pie oficial, precios, APU "
            "ni totales. Si el Pie ya contiene gastos generales o utilidad, "
            "no sumes esta simulación sin revisar la duplicación."
        ),
    )
    if r is None:
        return
    modo = r.get("utilidad_modo", "oferta")
    if modo not in ("apu", "oferta"):
        modo = "oferta"
    # Solo se aceptan IDs de partidas que existen en este presupuesto.
    ids_validos = {str(x.id) for x in partidas}
    personalizadas = []
    filas = r.get("ajustes_partidas", [])
    if isinstance(filas, list):
        for fila in filas[:2000]:
            if not isinstance(fila, dict):
                continue
            pid = _texto(fila.get("partida_id"), 30)
            if pid in ids_validos:
                personalizadas.append({
                    "partida_id": pid,
                    "utilidad_pct": _numero(fila.get("utilidad_pct"), 0.0, 0.0, 100.0),
                    "indirectos_pct": _numero(fila.get("indirectos_pct"), 0.0, 0.0, 100.0),
                })
    nuevos = dict(ctx.ajustes)
    nuevos.update({
        "utilidad_modo": modo,
        "utilidad_general_pct": _numero(r.get("utilidad_general_pct"), 0.0, 0.0, 100.0),
        "indirectos_general_pct": _numero(r.get("indirectos_general_pct"), 0.0, 0.0, 100.0),
        "ajustes_partidas_json": json.dumps(personalizadas, ensure_ascii=False, separators=(",", ":")),
    })
    for clave, _ in _CATEGORIAS_INDIRECTOS:
        nuevos[clave] = _numero(r.get(clave), 0.0, 0.0, 100.0)
    ctx.guardar_ajustes(nuevos)
    ctx.avisar(
        "Se guardó la estructura de indirectos y utilidad por proyecto. "
        "El reporte resultante es una simulación independiente; el presupuesto original no cambió."
    )


def _tiene_indirectos_en_pie(p):
    for linea in p.pie:
        if linea.es_impuesto or linea.tipo == "subtotal":
            continue
        codigo = (linea.codigo or "").upper()
        nombre = (linea.nombre or "").upper()
        if codigo == "UTIL" or codigo in {"GG", "GASTOS_GENERALES", "IND"}:
            return True
        if any(t in nombre for t in ("UTILIDAD", "GASTOS GENERALES", "INDIRECT")):
            return True
    return False


def reporte_oferta(p):
    meta = _politica_comercial(p.ajustes)
    partidas = p.hojas()
    if not partidas:
        raise api.ErrorComplemento("El presupuesto no contiene partidas.")
    en_apu = meta["modo"] == "apu"
    pct_ind_global = meta["indirectos_general_pct"]
    pct_ind_detalle = sum(meta["categorias"].values())
    # Si el usuario desglosa categorías, ese desglose manda; de lo contrario
    # se usa el porcentaje general para evitar sumar dos veces la misma base.
    pct_indirectos = pct_ind_detalle if pct_ind_detalle > 0 else pct_ind_global
    columnas = [
        api.Columna("Ítem", 7), api.Columna("Descripción", 24),
        api.Columna("Unidad", 6),
        api.Columna("Metrado", 8, "derecha", p.decimales_metrado),
        api.Columna("CD parcial", 10, "derecha", p.decimales),
        api.Columna("Indirectos %", 9, "derecha", 2),
        api.Columna("Indirectos", 10, "derecha", p.decimales),
        api.Columna("Utilidad %", 8, "derecha", 2),
        api.Columna("Utilidad", 10, "derecha", p.decimales),
        api.Columna("PU mostrado", 11, "derecha", p.decimales),
        api.Columna("Total mostrado", 12, "derecha", p.decimales),
    ]
    filas = []
    total_cd = total_indirectos = total_utilidad = total_mostrado = 0.0
    for x in partidas:
        override = meta["partidas"].get(str(x.id), {})
        pct_ind = override.get("indirectos_pct", pct_indirectos)
        pct_util = override.get("utilidad_pct", meta["utilidad_general_pct"])
        cd = p.importe(x, x.precio_unitario)
        indirectos = api.redondear(cd * pct_ind / 100, p.decimales)
        base_utilidad = cd + indirectos
        utilidad = api.redondear(base_utilidad * pct_util / 100, p.decimales)
        total_partida = cd + indirectos + utilidad
        if en_apu:
            pu_mostrado = api.redondear(
                x.precio_unitario * (1 + pct_ind / 100) * (1 + pct_util / 100),
                p.decimales)
            total_fila = p.importe(x, pu_mostrado)
        else:
            pu_mostrado = x.precio_unitario
            total_fila = cd
        total_cd += cd
        total_indirectos += indirectos
        total_utilidad += utilidad
        total_mostrado += total_fila
        filas.append([
            x.item, x.descripcion, x.unidad, x.metrado, cd, pct_ind,
            indirectos, pct_util, utilidad, pu_mostrado, total_fila,
        ])
    total_cd = api.redondear(total_cd, p.decimales)
    total_indirectos = api.redondear(total_indirectos, p.decimales)
    total_utilidad = api.redondear(total_utilidad, p.decimales)
    total_con_componentes = api.redondear(total_cd + total_indirectos + total_utilidad, p.decimales)
    if not en_apu:
        filas.append(["", "TOTAL COSTO DIRECTO", "", "", total_cd, "", "", "", "", "", total_cd])
        filas.append(["", "TOTAL INDIRECTOS", "", "", "", "", total_indirectos, "", "", "", total_indirectos])
        filas.append(["", "TOTAL UTILIDAD", "", "", "", "", "", "", total_utilidad, "", total_utilidad])
        total_mostrado = total_con_componentes
    bloques = [
        api.Parrafo(
            "Simulación independiente. Los indirectos se calculan sobre el costo "
            "directo de cada partida; la utilidad se calcula sobre costo directo "
            "más indirectos. No modifica el APU, el Pie ni el total oficial."
        ),
        api.Campos([
            ("Presentación", "Dentro del PU (simulado)" if en_apu else "Componentes separados en la oferta"),
            ("Indirectos por categorías", f"{pct_ind_detalle:.2f} %" if pct_ind_detalle else "No desglosados"),
            ("Indirectos generales", f"{pct_ind_global:.2f} %"),
            ("Base de utilidad", "Costo directo + indirectos"),
            ("Costo directo", _fmt(p, total_cd, p.decimales)),
            ("Total de indirectos simulados", _fmt(p, total_indirectos, p.decimales)),
            ("Total de utilidad simulada", _fmt(p, total_utilidad, p.decimales)),
            ("Subtotal simulado sin impuestos", _fmt(p, total_con_componentes, p.decimales)),
            ("Total oficial actual del proyecto", _fmt(p, p.total, p.decimales)),
        ]),
        api.Tabla(columnas, filas),
    ]
    if _tiene_indirectos_en_pie(p):
        bloques.insert(1, api.Parrafo(
            "ADVERTENCIA DE DOBLE CONTEO: el Pie del presupuesto ya contiene "
            "utilidad o gastos generales. La simulación vuelve a calcular esos "
            "componentes por separado. No sumes el subtotal simulado al total "
            "oficial hasta revisar y retirar una de las aplicaciones.",
            negrita=True))
    if not en_apu:
        bloques.append(api.Parrafo(
            "En modalidad oferta, los precios unitarios permanecen iguales; "
            "indirectos y utilidad aparecen como componentes separados."))
    return api.Documento("Simulación de utilidad y oferta — Ecuador", bloques)


# ── Base de datos persistente del complemento Ecuador ────────────────────────
# La plantilla va dentro del ZIP; los datos que el usuario importa viven en
# USER_DATA_DIR/complementos/datos/pais-ecuador/base y sobreviven a actualizar
# o desinstalar el código del complemento.
_ARCHIVO_BASE = "catalogo_ecuador.json"
_CATEGORIAS_BASE = ("salarios", "materiales", "equipos", "rendimientos",
                    "rubros", "indices")
_CLASIFICACIONES = ("oficial", "referencial", "personalizada")


def _base_ecuador(ctx):
    """Abre la base persistente y agrega semillas nuevas sin borrar datos del usuario."""
    plantilla_cruda = ctx.recurso("datos/base_ecuador.json")
    if isinstance(plantilla_cruda, bytes):
        plantilla_cruda = plantilla_cruda.decode("utf-8")
    try:
        plantilla = json.loads(plantilla_cruda)
    except (ValueError, TypeError, RecursionError):
        raise api.ErrorComplemento("La plantilla incluida de la base Ecuador no es válida.") from None

    crudo = ctx.leer_datos(_ARCHIVO_BASE)
    if crudo is None:
        base = plantilla
        ctx.guardar_datos(
            _ARCHIVO_BASE,
            json.dumps(base, ensure_ascii=False, indent=2, allow_nan=False),
        )
        return base
    try:
        base = json.loads(crudo)
    except (ValueError, TypeError, RecursionError):
        raise api.ErrorComplemento(
            "La base de datos Ecuador está dañada; conserva una copia antes de reemplazarla."
        ) from None
    if (not isinstance(base, dict) or base.get("pais_iso") != "EC"
            or not isinstance(base.get("datos"), dict)):
        raise api.ErrorComplemento("La estructura de la base de datos Ecuador no es compatible.")

    cambio = False
    for categoria in _CATEGORIAS_BASE:
        if not isinstance(base["datos"].get(categoria), list):
            base["datos"][categoria] = []
            cambio = True
        if categoria == "indices":
            existentes = {
                (
                    str(f.get("codigo", "")).strip().casefold(),
                    str(f.get("periodo", f.get("vigencia", ""))).strip(),
                    str(f.get("ambito", "")).strip().casefold(),
                )
                for f in base["datos"][categoria] if isinstance(f, dict) and f.get("codigo")
            }
            for fila in plantilla["datos"].get(categoria, []):
                clave = (
                    str(fila.get("codigo", "")).strip().casefold(),
                    str(fila.get("periodo", fila.get("vigencia", ""))).strip(),
                    str(fila.get("ambito", "")).strip().casefold(),
                )
                if clave[0] and clave not in existentes:
                    base["datos"][categoria].append(fila)
                    existentes.add(clave)
                    cambio = True
        else:
            existentes = {
                str(f.get("codigo", "")).strip().casefold()
                for f in base["datos"][categoria] if isinstance(f, dict) and f.get("codigo")
            }
            for fila in plantilla["datos"].get(categoria, []):
                codigo = str(fila.get("codigo", "")).strip().casefold()
                if codigo and codigo not in existentes:
                    base["datos"][categoria].append(fila)
                    existentes.add(codigo)
                    cambio = True

    fuentes = base.setdefault("fuentes_consultadas", [])
    if not isinstance(fuentes, list):
        fuentes = []
        base["fuentes_consultadas"] = fuentes
        cambio = True
    urls = {str(f.get("url", "")) for f in fuentes if isinstance(f, dict)}
    for fuente in plantilla.get("fuentes_consultadas", []):
        if fuente.get("url") not in urls:
            fuentes.append(fuente)
            urls.add(fuente.get("url"))
            cambio = True
    if base.get("version_estructura") != plantilla.get("version_estructura"):
        base["version_estructura"] = plantilla.get("version_estructura")
        cambio = True
    if base.get("actualizado_en") is None and plantilla.get("actualizado_en"):
        base["actualizado_en"] = plantilla["actualizado_en"]
        cambio = True
    if cambio:
        ctx.guardar_datos(
            _ARCHIVO_BASE,
            json.dumps(base, ensure_ascii=False, indent=2, allow_nan=False),
        )
    return base


def _valor_csv(texto):
    s = str(texto or "").strip().replace(" ", "")
    if not s:
        return None
    # Acepta 1234.56 o 1234,56; no adivina formatos de miles ambiguos.
    if "," in s and "." in s:
        raise ValueError("valor numérico ambiguo")
    v = float(s.replace(",", "."))
    if not (v == v and abs(v) != float("inf")):
        raise ValueError("valor no finito")
    return v


def gestionar_base_ecuador(ctx):
    """Consulta e importa el catálogo local sin conexión a Internet."""
    base = _base_ecuador(ctx)
    opciones_categoria = ("todas",) + _CATEGORIAS_BASE
    campos = [
        api.Dato(
            "operacion", "¿Qué deseas hacer?", "opcion",
            valor="Consultar", opciones=("Consultar", "Importar CSV"),
        ),
        api.Dato(
            "categoria", "Categoría", "opcion",
            valor="todas", opciones=opciones_categoria,
        ),
        api.Dato(
            "buscar", "Texto para buscar (código o descripción)", "texto",
            valor="",
        ),
    ]
    r = ctx.pedir_datos(
        "Base de datos Ecuador — Catálogos",
        campos,
        texto=(
            "La base local funciona sin Internet. Los registros importados "
            "se conservan al actualizar o desinstalar el código del complemento. "
            "Cada dato debe conservar fuente, vigencia y clasificación."
        ),
    )
    if r is None:
        return
    operacion = r.get("operacion", "Consultar")
    categoria = r.get("categoria", "todas")
    if categoria not in opciones_categoria:
        categoria = "todas"
    consulta = _texto(r.get("buscar"), 120).casefold()

    if operacion == "Consultar":
        categorias = (_CATEGORIAS_BASE if categoria == "todas" else (categoria,))
        coincidencias = []
        for nombre in categorias:
            for fila in base["datos"][nombre]:
                texto = " ".join(str(fila.get(k, "")) for k in
                                 ("codigo", "descripcion", "unidad", "fuente"))
                if not consulta or consulta in texto.casefold():
                    coincidencias.append((nombre, fila))
        if not coincidencias:
            ctx.avisar(
                "No se encontraron registros con esos filtros. "
                "La base está preparada para importar datos documentados."
            )
            return
        lineas = []
        for nombre, fila in coincidencias[:30]:
            lineas.append(
                f"[{nombre.upper()}] {fila.get('codigo') or 'S/C'} — "
                f"{fila.get('descripcion', '')} | "
                f"{fila.get('valor', '')} {fila.get('unidad', '')} | "
                f"{fila.get('clasificacion', '')} | "
                f"Vigencia: {fila.get('vigencia', '')} | "
                f"Fuente: {fila.get('fuente', '')}"
            )
        restantes = len(coincidencias) - len(lineas)
        mensaje = (
            f"Registros encontrados: {len(coincidencias)}. "
            f"Se muestran {len(lineas)} como máximo.\n"
            + "\n".join(lineas)
        )
        if restantes:
            mensaje += f"\nHay {restantes} registros adicionales; afina la búsqueda."
        ctx.avisar(mensaje)
        return

    if operacion != "Importar CSV":
        ctx.avisar("Operación no reconocida; no se modificó la base de datos.")
        return
    ruta = ctx.pedir_archivo(("csv",))
    if not ruta:
        return
    try:
        from pathlib import Path
        archivo = Path(ruta)
        if archivo.stat().st_size > 2_000_000:
            raise api.ErrorComplemento("El CSV supera el límite de 2 MB.")
        with archivo.open("r", encoding="utf-8-sig", newline="") as fh:
            lector = csv.DictReader(fh)
            requeridas = {
                "categoria", "codigo", "descripcion", "unidad", "valor",
                "fuente", "vigencia", "clasificacion",
            }
            encabezados = {str(x).strip().lower() for x in (lector.fieldnames or ())}
            if not requeridas.issubset(encabezados):
                raise api.ErrorComplemento(
                    "El CSV no contiene todas las columnas obligatorias: "
                    + ", ".join(sorted(requeridas))
                )
            filas = []
            claves_csv = set()
            for n, original in enumerate(lector, 2):
                if n > 5002:
                    raise api.ErrorComplemento("El CSV supera 5000 registros.")
                fila = {
                    str(k).strip().lower(): (v or "").strip()
                    for k, v in original.items() if k is not None
                }
                categoria_fila = fila.get("categoria", "").lower()
                clasificacion = fila.get("clasificacion", "").lower()
                if categoria_fila not in _CATEGORIAS_BASE:
                    raise api.ErrorComplemento(
                        f"Línea {n}: categoría no válida ({categoria_fila})."
                    )
                if clasificacion not in _CLASIFICACIONES:
                    raise api.ErrorComplemento(
                        f"Línea {n}: clasificación debe ser oficial, referencial o personalizada."
                    )
                if not fila.get("descripcion") or not fila.get("fuente") or not fila.get("vigencia"):
                    raise api.ErrorComplemento(
                        f"Línea {n}: descripción, fuente y vigencia son obligatorias."
                    )
                codigo = fila.get("codigo", "")[:80]
                clave = (categoria_fila, codigo.casefold())
                if codigo and clave in claves_csv:
                    raise api.ErrorComplemento(
                        f"Línea {n}: el código {codigo} está repetido en el mismo CSV."
                    )
                if codigo:
                    claves_csv.add(clave)
                try:
                    valor = _valor_csv(fila.get("valor"))
                except (ValueError, OverflowError):
                    raise api.ErrorComplemento(
                        f"Línea {n}: valor numérico no válido."
                    ) from None
                if valor is None or valor < 0:
                    raise api.ErrorComplemento(
                        f"Línea {n}: valor debe ser un número igual o mayor que cero."
                    )
                filas.append({
                    "codigo": codigo,
                    "descripcion": fila["descripcion"][:300],
                    "unidad": fila.get("unidad", "")[:40],
                    "valor": valor,
                    "fuente": fila["fuente"][:500],
                    "vigencia": fila["vigencia"][:40],
                    "clasificacion": clasificacion,
                    "categoria": categoria_fila,
                })
    except UnicodeDecodeError:
        raise api.ErrorComplemento("El CSV debe estar guardado en UTF-8.") from None
    except csv.Error as e:
        raise api.ErrorComplemento(f"El CSV no tiene una estructura válida: {e}") from None
    except OSError as e:
        raise api.ErrorComplemento(f"No se pudo leer el CSV: {e}") from None

    if not filas:
        ctx.avisar("El CSV no contiene registros para importar.")
        return

    # Primero se valida el archivo completo; solo después se modifica la base.
    # Un código existente se actualiza dentro de su categoría, sin borrar otros.
    for fila in filas:
        lista = base["datos"][fila["categoria"]]
        codigo = fila["codigo"]
        if codigo:
            lista[:] = [x for x in lista if x.get("codigo", "").casefold() != codigo.casefold()]
        lista.append({k: v for k, v in fila.items() if k != "categoria"})

    from datetime import datetime, timezone
    base["actualizado_en"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    ctx.guardar_datos(
        _ARCHIVO_BASE,
        json.dumps(base, ensure_ascii=False, indent=2, allow_nan=False),
    )
    ctx.avisar(
        f"Importación completada: {len(filas)} registros. "
        "Se conservaron la fuente, la clasificación y la vigencia de cada dato. "
        "Los registros clasificados como oficiales requieren verificación "
        "documental antes de utilizarlos en cálculos o presentar ofertas."
    )


# ── Integración controlada del catálogo con los APU del proyecto ──────────────
_TIPOS_POR_CATEGORIA = {
    "materiales": "MAT",
    "equipos": "EQ",
}


def _clave_recurso(valor):
    return " ".join(str(valor or "").strip().casefold().split())


def aplicar_catalogo_apu(ctx):
    """Actualiza precios de recursos existentes tras coincidencia exacta y confirmación."""
    p = ctx.presupuesto
    base = _base_ecuador(ctx)
    categorias = tuple(_TIPOS_POR_CATEGORIA)
    r = ctx.pedir_datos(
        "Aplicar catálogo Ecuador al APU",
        [
            api.Dato(
                "categoria", "Tipo de recurso", "opcion",
                valor="materiales",
                opciones=categorias,
            ),
        ],
        texto=(
            "Solo se consideran recursos que ya existen en los APU del proyecto. "
            "La coincidencia exige código, tipo y unidad iguales. Se excluyen "
            "subpartidas, porcentajes, unidades distintas y códigos ambiguos. "
            "Se mostrará una vista previa antes de guardar."
        ),
    )
    if r is None:
        return
    categoria = r.get("categoria", "materiales")
    if categoria not in _TIPOS_POR_CATEGORIA:
        raise api.ErrorComplemento("La categoría seleccionada no es válida.")
    tipo = _TIPOS_POR_CATEGORIA[categoria]

    catalogo = {}
    for fila in base["datos"].get(categoria, []):
        if not isinstance(fila, dict):
            continue
        codigo = _clave_recurso(fila.get("codigo"))
        unidad = _clave_recurso(fila.get("unidad"))
        if not codigo or not unidad:
            continue
        clave = (codigo, unidad)
        catalogo.setdefault(clave, []).append(fila)

    recursos = {}
    ids_ambiguos = set()
    ambiguos = 0
    for partida in p.hojas():
        for insumo in partida.acu:
            if insumo.tipo != tipo or insumo.es_subpartida or insumo.es_porcentaje:
                continue
            codigo = _clave_recurso(insumo.codigo)
            unidad = _clave_recurso(insumo.unidad)
            coincidencias = catalogo.get((codigo, unidad), [])
            if len(coincidencias) != 1:
                if len(coincidencias) > 1:
                    ambiguos += 1
                continue
            fila = coincidencias[0]
            if (_texto(fila.get("fuente"), 500) == ""
                    or _texto(fila.get("vigencia"), 40) == ""
                    or fila.get("clasificacion") not in _CLASIFICACIONES):
                continue
            valor = _numero(fila.get("valor"), -1.0, 0.0, 1_000_000_000.0)
            if valor <= 0:
                continue
            rid = insumo.recurso_id
            if rid in ids_ambiguos:
                continue
            if rid in recursos and recursos[rid]["valor"] != valor:
                recursos.pop(rid, None)
                ids_ambiguos.add(rid)
                ambiguos += 1
                continue
            recursos[rid] = {
                "valor": valor,
                "codigo": insumo.codigo,
                "descripcion": insumo.descripcion,
                "unidad": insumo.unidad,
                "anterior": insumo.precio,
                "fuente": _texto(fila.get("fuente"), 500),
                "vigencia": _texto(fila.get("vigencia"), 40),
                "clasificacion": _texto(fila.get("clasificacion"), 30),
            }

    if not recursos:
        ctx.avisar(
            "No hay coincidencias exactas para aplicar. Verifica que el catálogo "
            "y los APU tengan el mismo código y unidad. No se modificó ningún precio."
        )
        return

    lineas = []
    cambios = {}
    for rid, fila in list(recursos.items())[:30]:
        cambios[rid] = fila["valor"]
        lineas.append(
            f'{fila["codigo"]} — {fila["descripcion"]} ({fila["unidad"]}): '
            f'{fila["anterior"]:.4f} → {fila["valor"]:.4f} | '
            f'{fila["clasificacion"]} | {fila["vigencia"]} | {fila["fuente"]}'
        )
    for rid, fila in list(recursos.items())[30:]:
        cambios[rid] = fila["valor"]
    resumen = (
        f"Se encontraron {len(recursos)} recursos coincidentes en {categoria}. "
        f"Ambiguos omitidos: {ambiguos}.\n\n"
        + "\n".join(lineas)
    )
    if len(recursos) > 30:
        resumen += f"\n… y {len(recursos) - 30} coincidencias adicionales."
    resumen += (
        "\n\nLos precios se guardarán en este proyecto y el motor recalculará "
        "sus APU y totales. La base de datos no se modifica."
    )
    if not ctx.preguntar(resumen + "\n\n¿Aplicar estos precios ahora?"):
        ctx.avisar("No se modificaron los precios del proyecto.")
        return
    ctx.editar.fijar_precios(cambios)
    ctx.avisar(
        f"Se actualizaron {len(cambios)} precios de recursos en el proyecto. "
        "El catálogo permanece intacto; revisa el APU y los totales recalculados."
    )


# ── Construcción de un APU de proyecto desde el catálogo ecuatoriano ────────
def armar_apu_ecuador(ctx):
    """Crea o reemplaza el APU de una partida usando recursos trazables.

    La mano de obra se excluye hasta disponer de costos horarios completos y
    verificables del régimen ecuatoriano; no se confunde salario base con costo.
    """
    p = ctx.presupuesto
    if p.moneda.nombre != "Dólares":
        ctx.avisar("Este catálogo está expresado en USD. Cambia primero la moneda del proyecto a Dólares y vuelve a ejecutar la acción; no se aplicó ninguna conversión automática.")
        return
    base = _base_ecuador(ctx)
    partidas = p.hojas()
    if not partidas:
        ctx.avisar("El proyecto no tiene partidas donde incorporar un APU.")
        return

    recursos_catalogo = {}
    codigos_ambiguos = set()
    for categoria, tipo in (("materiales", "MAT"), ("equipos", "EQ")):
        for fila in base["datos"].get(categoria, []):
            if not isinstance(fila, dict):
                continue
            codigo = _texto(fila.get("codigo"), 80)
            descripcion = _texto(fila.get("descripcion"), 300)
            unidad = _texto(fila.get("unidad"), 20)
            fuente = _texto(fila.get("fuente"), 500)
            vigencia = _texto(fila.get("vigencia"), 40)
            clasificacion = fila.get("clasificacion")
            valor = _numero(fila.get("valor"), -1.0, 0.0, 1_000_000_000.0)
            if (not codigo or not descripcion or not unidad or not fuente or
                    not vigencia or clasificacion not in _CLASIFICACIONES or valor <= 0):
                continue
            clave = f"{tipo}::{codigo}"
            if clave in recursos_catalogo:
                codigos_ambiguos.add(clave)
            recursos_catalogo[clave] = {
                "codigo": codigo, "descripcion": descripcion, "tipo": tipo,
                "unidad": unidad, "precio": valor, "fuente": fuente,
                "vigencia": vigencia, "clasificacion": clasificacion,
            }
    for clave in codigos_ambiguos:
        recursos_catalogo.pop(clave, None)
    if not recursos_catalogo:
        ctx.avisar("No hay materiales o equipos con código, unidad, precio, fuente y vigencia completos. Importa primero registros documentados.")
        return
    opciones_recursos = tuple(sorted(recursos_catalogo))[:500]
    opciones_partidas = tuple(
        f"{x.id} — {x.item} — {x.descripcion}" for x in partidas)
    por_opcion = {f"{x.id} — {x.item} — {x.descripcion}": x for x in partidas}
    actual = partidas[0]
    respuesta = ctx.pedir_datos(
        "Construir APU Ecuador desde catálogo",
        [
            api.Dato("partida", "Partida del presupuesto", "opcion",
                     valor=opciones_partidas[0], opciones=opciones_partidas),
            api.Dato("rendimiento", "Rendimiento de la partida (unidades por jornada)",
                     "numero", valor=max(actual.rendimiento, 0.0001),
                     minimo=0.0001, maximo=1_000_000, decimales=4),
            api.Dato("recursos", "Materiales y equipos del APU", "tabla", valor=[],
                     columnas=[
                         api.Dato("recurso", "Recurso del catálogo", "opcion",
                                  opciones=opciones_recursos),
                         api.Dato("cantidad", "Consumo por unidad", "numero",
                                  valor=1.0, minimo=0, maximo=1_000_000_000, decimales=6),
                         api.Dato("cuadrilla", "Cuadrilla (si aplica)", "numero",
                                  valor=0.0, minimo=0, maximo=1_000_000, decimales=4),
                     ]),
        ],
        texto=(
            "Selecciona una partida y añade filas de materiales/equipos. "
            "La operación REEMPLAZA el APU completo de esa partida, no agrega "
            "filas al análisis anterior. Solo aparecen registros con fuente y "
            "vigencia. La mano de obra no se incorpora todavía: está pendiente "
            "el cálculo verificable de salarios sectoriales, IESS y beneficios "
            "ecuatorianos. Si ya existe mano de obra u otros recursos en la partida, "
            "se conservan, pero quedan identificados como datos no verificados."
        ),
    )
    if respuesta is None:
        return
    partida = por_opcion.get(respuesta.get("partida"))
    if partida is None:
        raise api.ErrorComplemento("La partida seleccionada ya no está disponible.")
    rendimiento = _numero(respuesta.get("rendimiento"), -1, 0.0001, 1_000_000)
    filas = respuesta.get("recursos")
    if not isinstance(filas, list) or not 1 <= len(filas) <= 500:
        raise api.ErrorComplemento("Añade entre 1 y 500 recursos al APU.")
    nuevos = []
    snapshots = []
    usados = set()
    for n, fila in enumerate(filas, 1):
        if not isinstance(fila, dict):
            raise api.ErrorComplemento(f"La fila {n} del APU no es válida.")
        clave = fila.get("recurso")
        dato = recursos_catalogo.get(clave)
        if dato is None:
            raise api.ErrorComplemento(f"La fila {n}: selecciona un recurso disponible.")
        if clave in usados:
            raise api.ErrorComplemento(f"El recurso {dato['codigo']} está repetido.")
        usados.add(clave)
        cantidad = _numero(fila.get("cantidad"), -1, 0, 1_000_000_000)
        cuadrilla = _numero(fila.get("cuadrilla"), -1, 0, 1_000_000)
        if cantidad < 0 or cuadrilla < 0:
            raise api.ErrorComplemento(f"La cantidad o cuadrilla de {dato['codigo']} no es válida.")
        nuevos.append(api.RecursoAPU(
            codigo=dato["codigo"], descripcion=dato["descripcion"],
            tipo=dato["tipo"], unidad=dato["unidad"],
            precio=dato["precio"], cantidad=cantidad, cuadrilla=cuadrilla,
        ))
        snapshots.append({**dato, "cantidad": cantidad, "cuadrilla": cuadrilla})
    if any(i.es_subpartida or i.es_porcentaje for i in partida.acu):
        raise api.ErrorComplemento(
            "Esta partida contiene subpartidas o recursos porcentuales. "
            "No se reemplazará porque el constructor todavía no puede conservar "
            "esos componentes; primero resuélvelos en el APU original."
        )
    mano_obra_existente = [i for i in partida.acu if i.tipo == "MO"]
    otros_existentes = [i for i in partida.acu if i.tipo == "SC"]
    for insumo in mano_obra_existente + otros_existentes:
        if not insumo.codigo or not insumo.descripcion or not insumo.unidad:
            raise api.ErrorComplemento(
                "Hay recursos existentes sin código, descripción o unidad. "
                "Corrige esos datos antes de reconstruir el APU."
            )
        nuevos.append(api.RecursoAPU(
            codigo=insumo.codigo, descripcion=insumo.descripcion,
            tipo=insumo.tipo, unidad=insumo.unidad,
            precio=insumo.precio, cantidad=insumo.cantidad,
            cuadrilla=insumo.cuadrilla,
        ))
        snapshots.append({
            "codigo": insumo.codigo, "descripcion": insumo.descripcion,
            "tipo": insumo.tipo, "unidad": insumo.unidad,
            "precio": insumo.precio, "cantidad": insumo.cantidad,
            "cuadrilla": insumo.cuadrilla,
            "fuente": "APU existente del proyecto; no verificado para Ecuador",
            "vigencia": p.fecha_costos or "No indicada",
            "clasificacion": "personalizada",
        })
    resumen = [
        f"Partida: {partida.item} — {partida.descripcion}",
        f"Rendimiento: {rendimiento:g} unidades por jornada",
        f"Recursos: {len(nuevos)}",
        "",
    ]
    for dato in snapshots[:40]:
        resumen.append(
            f"{dato['tipo']} | {dato['codigo']} — {dato['descripcion']} | "
            f"{dato['cantidad']:g} {dato['unidad']} | {dato['precio']:.4f} USD | "
            f"{dato['clasificacion']} | {dato['vigencia']} | {dato['fuente']}"
        )
    if len(snapshots) > 40:
        resumen.append(f"… y {len(snapshots) - 40} recursos adicionales.")
    resumen.append("")
    resumen.append("Se reemplazará el APU actual. La operación es deshacible.")
    resumen.append("Los recursos nuevos se incorporarán al catálogo general del programa.")
    resumen.append(
        f"Mano de obra conservada del APU anterior: {len(mano_obra_existente)} "
        "(no validada con obligaciones laborales Ecuador)."
    )
    resumen.append(
        f"Otros recursos conservados del APU anterior: {len(otros_existentes)}."
    )
    if not ctx.preguntar("\n".join(resumen) + "\n\n¿Confirmas el reemplazo del APU?"):
        ctx.avisar("No se modificó el APU.")
        return
    ajustes = dict(ctx.ajustes)
    try:
        historico = json.loads(ajustes.get("snapshots_apu_json", "{}"))
    except (ValueError, TypeError, RecursionError):
        historico = {}
    if not isinstance(historico, dict):
        historico = {}
    historico[str(partida.id)] = {
        "perfil": VERSION_PERFIL,
        "fecha_base": _ajustes(ctx.ajustes, p).get("fecha_referencia") or p.fecha_costos,
        "rendimiento": rendimiento,
        "recursos": snapshots,
    }
    ajustes["snapshots_apu_json"] = json.dumps(historico, ensure_ascii=False, separators=(",", ":"))
    if len(ajustes["snapshots_apu_json"].encode("utf-8")) > 50_000:
        raise api.ErrorComplemento("El historial de fuentes del proyecto supera 50 KB; exporta una copia antes de continuar.")
    ctx.editar.reemplazar_apu(partida.id, rendimiento, nuevos, ajustes=ajustes)
    ctx.avisar(f"APU reemplazado para {partida.item}. Se incorporaron {len(nuevos)} materiales/equipos; revisa el precio unitario y completa la mano de obra cuando estén verificados los costos laborales.")
