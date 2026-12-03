# SPDX-License-Identifier: GPL-3.0-or-later
"""Pruebas del motor laboral Ecuador."""
import importlib.util
from pathlib import Path
import pytest

RAIZ = Path(__file__).parents[1]
RUTA = RAIZ / "complementos" / "pais-ecuador" / "mano_obra_ecuador.py"
spec = importlib.util.spec_from_file_location("mano_obra_ecuador", RUTA)
laboral = importlib.util.module_from_spec(spec)
spec.loader.exec_module(laboral)


def fila(codigo="MO-001"):
    return {"codigo": codigo, "categoria": "E2", "ocupacion": "Peón",
            "remuneracion_mensual": "494.53", "clasificacion": "referencial",
            "fuente": "Tabla CAMICON 2026", "vigencia_desde": "2026-01-01"}


def test_costo_horario_coincide_con_tabla_camicon_2026_con_fondo_reserva():
    r = laboral.calcular(494.53, sbu=482, fondo_reserva=True)
    assert r["decimo_tercero_mensual"] == pytest.approx(494.53 / 12)
    assert r["decimo_cuarto_mensual"] == pytest.approx(482 / 12)
    assert r["fondo_reserva_mensual"] == pytest.approx(494.53 * .0833)
    assert r["contribuciones_adicionales_mensual"] == pytest.approx(494.53 * .01)
    assert r["costo_hora_normal"] == pytest.approx(4.34, abs=0.01)
    assert r["horas_productivas_anuales"] == 1872


def test_incluye_fondo_reserva_solo_si_corresponde():
    sin = laboral.calcular(494.53, fondo_reserva=False)
    con = laboral.calcular(494.53, fondo_reserva=True)
    assert con["fondo_reserva_mensual"] == pytest.approx(494.53 * .0833)
    assert con["costo_laboral_mensual"] > sin["costo_laboral_mensual"]


def test_csv_importa_fuente_y_vigencia_y_combina_por_codigo():
    csv = "codigo,categoria,ocupacion,remuneracion_mensual,clasificacion,fuente,vigencia_desde\nMO-001,E2,Peón,494.53,referencial,CAMICON,2026-01-01\n"
    a = laboral.leer_csv(csv)
    assert a["trabajadores"][0]["fuente"] == "CAMICON"
    b = laboral.combinar({"pais_iso": "EC", "trabajadores": [fila("MO-002")]}, a)
    assert len(b["trabajadores"]) == 2


def test_rechaza_sueldo_cero_y_clasificacion_desconocida():
    d = fila()
    d["remuneracion_mensual"] = 0
    with pytest.raises(Exception, match="remuneración"):
        laboral.validar_trabajador(d)
    d = fila()
    d["clasificacion"] = "inventada"
    with pytest.raises(Exception, match="Clasificación"):
        laboral.validar_trabajador(d)



def test_categoria_se_filtra_por_vigencia_del_proyecto():
    t = laboral.validar_trabajador(fila())
    assert laboral.vigente_en_fecha(t, "2026-06-30")
    assert laboral.vigente_en_fecha(t, "30/06/2026")
    assert not laboral.vigente_en_fecha(t, "2025-12-31")
    t["vigencia_hasta"] = "2026-06-30"
    assert laboral.vigente_en_fecha(t, "2026-06-30")
    assert not laboral.vigente_en_fecha(t, "2026-07-01")


def test_fecha_de_vigencia_debe_ser_iso():
    t = laboral.validar_trabajador(fila())
    with pytest.raises(Exception, match="YYYY-MM-DD"):
        laboral.vigente_en_fecha(t, "30/06/26")


def test_recurso_mo_apu_es_hora_hh_con_cuadrilla_y_costo_horario():
    t = laboral.validar_trabajador(fila())
    calculo = laboral.calcular(494.53, sbu=482, fondo_reserva=True)
    recurso = laboral.recurso_apu(t, calculo, 2)
    assert recurso.tipo == "MO"
    assert recurso.unidad == "hh"
    assert recurso.cuadrilla == 2
    assert recurso.cantidad == 0
    assert recurso.precio == pytest.approx(calculo["costo_hora_normal"])
    assert recurso.codigo.startswith("EC-MO-")



def test_cuadrilla_mo_hh_se_convierte_a_horas_por_unidad_con_jornada_del_proyecto():
    from core.partidas_ops import cuadrilla_y_cantidad
    cuadrilla, cantidad = cuadrilla_y_cantidad(
        "MO", "hh", cuad=2, cant=0, rend=10, jornada=8, es_global=False
    )
    assert cuadrilla == 2
    assert cantidad == pytest.approx(1.6)


def test_partida_global_no_deriva_cantidad_por_cuadrilla():
    from core.partidas_ops import cuadrilla_y_cantidad
    cuadrilla, cantidad = cuadrilla_y_cantidad(
        "MO", "hh", cuad=2, cant=0, rend=10, jornada=8, es_global=True
    )
    assert cuadrilla == 0
    assert cantidad == 0
