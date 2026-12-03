# SPDX-License-Identifier: GPL-3.0-or-later
"""Comprueba el desglose contractual Ecuador en HTML PDF y libro Excel."""
import sqlite3

import openpyxl

from core import exporter, pdf_reports, database


def _datos():
    val = {
        "id": 50, "proyecto_id": 7, "numero": 3,
        "periodo_desde": "2026-02-01", "periodo_hasta": "2026-02-28",
    }
    proy = {
        "id": 7, "nombre": "Obra Ecuador", "cliente": "Entidad contratante",
        "ubicacion": "Guayas", "moneda": "Dólares",
    }
    filas = [{
        "id": 11, "item": "01.01", "descripcion": "Excavación manual",
        "unidad": "m3", "nivel": 2, "es_titulo": 0,
        "base_metr": 100.0, "precio_unitario": 20.0, "base_val": 2000.0,
        "ant_metr": 0.0, "ant_val": 0.0,
        "act_metr": 10.0, "act_val": 200.0,
        "acu_metr": 10.0, "acu_val": 200.0,
        "sal_metr": 90.0, "sal_val": 1800.0, "pct": 10.0,
    }]
    detalle = [{
        "partida_id": 11,
        "criterio": {
            "periodo_indice_aplicado": "2026-03",
            "criterio_indice": "revision_manual",
            "causa_desfase": "entidad_contratante",
            "revisado_por": "Fiscalizador",
            "revisado_en": "2026-04-01",
        },
        "resultado": {"po": 200.0, "pr": 220.0, "reajuste": 20.0},
    }]
    resumen = {
        "base_val": 2000.0, "ant_val": 0.0, "act_val": 200.0,
        "acu_val": 200.0, "sal_val": 1800.0, "pct_fisico": 10.0,
        "reajuste": {
            "normativa": "RGLOSNCP Ecuador",
            "aplica": True, "estado": "provisional",
            "periodo": "2026-03", "po": 200.0, "pr": 220.0,
            "reajuste": 20.0, "k": 1.1,
            "detalle": [],
            "detalle_partidas": detalle,
        },
    }
    return val, proy, filas, resumen


def test_html_pdf_muestra_identificacion_y_soporte_del_reajuste_por_partida(monkeypatch):
    val, proy, filas, resumen = _datos()
    monkeypatch.setattr(pdf_reports, "get_decimales_metrado", lambda: 2)
    monkeypatch.setattr(pdf_reports, "get_decimales_ppto", lambda: 2)
    monkeypatch.setattr(pdf_reports, "_moneda_simbolo", lambda _m: "$")
    monkeypatch.setattr(pdf_reports, "_brand_colors", lambda *a: ("#000000", "#111111", "#222222"))
    monkeypatch.setattr(pdf_reports, "colores_titulos", lambda: {i: "#222222" for i in range(1, 10)})

    html = pdf_reports._html_valorizacion(val, proy, filas, resumen)

    for esperado in (
        "Desglose de reajuste por partida", "01.01", "Excavación manual",
        "2026-03", "revision_manual", "entidad_contratante",
        "Fiscalizador", "2026-04-01", "200.0", "220.0", "20.0",
    ):
        assert esperado in html


def test_excel_valorizacion_genera_hoja_y_desglose_por_partida(monkeypatch):
    val, proy, filas, resumen = _datos()
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE proyectos (id INTEGER, nombre TEXT, cliente TEXT, ubicacion TEXT, moneda TEXT)"
    )
    conn.execute(
        "INSERT INTO proyectos VALUES (?,?,?,?,?)",
        (7, proy["nombre"], proy["cliente"], proy["ubicacion"], proy["moneda"]),
    )
    monkeypatch.setattr(exporter, "get_db", lambda: conn)
    monkeypatch.setattr(exporter, "_xlsx_header_pdf_style", lambda *a, **k: 1)
    monkeypatch.setattr(exporter, "_setup_impresion", lambda *a, **k: None)
    monkeypatch.setattr(exporter, "_filas_hdr", lambda *a, **k: 1)
    monkeypatch.setattr(exporter, "get_decimales_metrado", lambda: 2)
    monkeypatch.setattr(pdf_reports, "colores_titulos", lambda: {i: "#222222" for i in range(1, 10)})
    monkeypatch.setattr(database, "get_decimales_ppto", lambda: 2)

    import core.valorizacion as valorizacion
    monkeypatch.setattr(valorizacion, "get_valorizacion", lambda _id: val)
    monkeypatch.setattr(valorizacion, "get_valorizacion_detalle", lambda _id: (filas, resumen))

    buffer = exporter.exportar_valorizacion(50)
    libro = openpyxl.load_workbook(buffer, data_only=True)
    assert "Reajuste Ecuador" in libro.sheetnames
    hoja = libro["Reajuste Ecuador"]
    celdas = [c.value for row in hoja.iter_rows() for c in row]
    for esperado in (
        "DESGLOSE POR PARTIDA", "Ítem", "Partida", "ID",
        "01.01", "Excavación manual", 11, "2026-03",
        "revision_manual", "entidad_contratante", "Fiscalizador",
        "2026-04-01", 200.0, 220.0, 20.0,
    ):
        assert esperado in celdas



def test_pdf_valorizacion_renderiza_archivo_pdf_real(tmp_path, monkeypatch):
    """Ejecuta QTextDocument/QPdfWriter; no se limita a comprobar la plantilla HTML."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    val, proy, filas, resumen = _datos()
    monkeypatch.setattr(pdf_reports, "get_decimales_metrado", lambda: 2)
    monkeypatch.setattr(pdf_reports, "get_decimales_ppto", lambda: 2)
    monkeypatch.setattr(pdf_reports, "_moneda_simbolo", lambda _m: "$")
    monkeypatch.setattr(pdf_reports, "_brand_colors", lambda *a: ("#000000", "#111111", "#222222"))
    monkeypatch.setattr(pdf_reports, "colores_titulos", lambda *a, **k: {i: "#222222" for i in range(10)})
    monkeypatch.setattr(pdf_reports, "get_formato", lambda _pid=None: dict(pdf_reports.FORMATO_CLAVES))

    html = pdf_reports._html_valorizacion(val, proy, filas, resumen)
    salida = tmp_path / "valorizacion-ecuador.pdf"
    renderer = pdf_reports._PdfRenderer(
        proy, "Valorización Ecuador", with_cover=False, paper="A4", orient="landscape"
    )
    renderer.render_to_file(html, str(salida))

    datos = salida.read_bytes()
    assert datos.startswith(b"%PDF-")
    assert len(datos) > 1000
    assert b"%%EOF" in datos[-1024:]
    assert app is not None
