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
    assert r["fondo_reserva_mensual"] == pytest.approx(494.53 * .0833 / 12)
    assert r["contribuciones_adicionales_mensual"] == pytest.approx(494.53 * .01)\n    assert r["costo_hora_normal"] == pytest.approx(4.34, abs=0.01)
    assert r["horas_productivas_anuales"] == 1872


def test_incluye_fondo_reserva_solo_si_corresponde():
    sin = laboral.calcular(494.53, fondo_reserva=False)
    con = laboral.calcular(494.53, fondo_reserva=True)
    assert con["fondo_reserva_mensual"] == pytest.approx(494.53 * .0833 / 12)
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
