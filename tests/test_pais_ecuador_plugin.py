# SPDX-License-Identifier: GPL-3.0-or-later
"""Pruebas de integridad y registro del complemento APU Ecuador."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

from core.complementos import esquema
from ingepresupuestos import api


RAIZ = Path(__file__).parents[1]
RUTA_COMPLEMENTO = RAIZ / "complementos" / "pais-ecuador" / "complemento.py"
spec = importlib.util.spec_from_file_location("complemento_pais_ecuador", RUTA_COMPLEMENTO)
complemento = importlib.util.module_from_spec(spec)
spec.loader.exec_module(complemento)


def test_manifiesto_ecuador_es_valido_y_no_duplica_el_perfil_del_nucleo():
    ruta = RAIZ / "complementos" / "pais-ecuador" / "complemento.json"
    manifiesto = esquema.validar(json.loads(ruta.read_text(encoding="utf-8")))
    assert manifiesto["id"] == "pais-ecuador"
    assert manifiesto["paises"] == []
    assert manifiesto["indices"][0]["clave"] == "IPCO"
    assert manifiesto["indices"][0]["valores"] == []


def test_registra_accion_reporte_y_validador_apu():
    app = api.Aplicacion("pais-ecuador")
    complemento.registrar(app)
    registros = {(r.clase, r.clave) for r in app._registros}
    assert registros == {
        ("accion", "gestionar-expediente-contractual-ecuador"),
        ("accion", "configurar-apu"),
        ("accion", "configurar-comercial"),
        ("accion", "configurar-formula-contractual-ecuador"),
        ("accion", "gestionar-reajuste-precios-ecuador"),
        ("accion", "aplicar-comercial-al-pie-ecuador"),
        ("accion", "gestionar-base-ecuador"),
        ("accion", "aplicar-catalogo-apu-ecuador"),
        ("accion", "armar-apu-ecuador"),
        ("accion", "gestionar-biblioteca-rubros-ecuador"),
        ("accion", "aplicar-rubro-biblioteca-ecuador"),
        ("accion", "gestionar-catalogo-mano-obra-ecuador"),
        ("accion", "calcular-costo-mano-obra-ecuador"),
        ("accion", "incorporar-mano-obra-apu-ecuador"),
        ("reporte", "apu-ecuador"),
        ("reporte", "simulacion-oferta-ecuador"),
        ("validador", "revision-apu-ecuador"),
    }


def test_ficha_proyecto_normaliza_datos_y_rechaza_valores_fuera_de_rango():
    p = SimpleNamespace(
        jornada=9.0,
        moneda=SimpleNamespace(nombre="Dólares"),
        pie=(SimpleNamespace(es_impuesto=True, pct=15.0),),
    )
    ficha = complemento._ajustes({
        "pais_iso": "PE",
        "tipo_obra": "otra",
        "jornada_horas": 80,
        "iva_pct": -1,
        "provincia": "  Guayas  ",
        "fuente_parametros": "  Fuente oficial  ",
    }, p)
    assert ficha["perfil_version"] == complemento.VERSION_PERFIL
    assert ficha["pais_iso"] == "EC"
    assert ficha["tipo_obra"] == "privada"
    assert ficha["jornada_horas"] == 9.0
    assert ficha["iva_pct"] == 15.0
    assert ficha["provincia"] == "Guayas"
    assert ficha["moneda"] == "Dólares"
    assert ficha["fuente_parametros"] == "Fuente oficial"


def test_ficha_no_inventa_iva_si_el_presupuesto_no_tiene_linea_de_impuesto():
    p = SimpleNamespace(
        jornada=8.0,
        moneda=SimpleNamespace(nombre="Dólares"),
        pie=(),
    )
    ficha = complemento._ajustes({}, p)
    assert ficha["iva_pct"] == 0.0


def test_politica_comercial_normaliza_modo_categorias_y_porcentajes_por_partida():
    politica = complemento._politica_comercial({
        "utilidad_modo": "desconocido",
        "utilidad_general_pct": 12.5,
        "indirectos_general_pct": 8,
        "ind_admin_pct": 2,
        "ind_tecnico_pct": 3,
        "ajustes_partidas_json": '[{"partida_id":"42","utilidad_pct":18,"indirectos_pct":11}]',
    })
    assert politica["modo"] == "oferta"
    assert politica["utilidad_general_pct"] == 12.5
    assert politica["indirectos_general_pct"] == 8
    assert politica["categorias"]["ind_admin_pct"] == 2
    assert politica["categorias"]["ind_tecnico_pct"] == 3
    assert politica["partidas"]["42"] == {
        "utilidad_pct": 18.0, "indirectos_pct": 11.0,
    }


def test_reporte_oferta_aplica_excepcion_por_partida_sin_alterar_total_base():
    partida_a = SimpleNamespace(
        id=1, item="01", descripcion="Hormigón", unidad="m3",
        metrado=2.0, precio_unitario=100.0,
    )
    partida_b = SimpleNamespace(
        id=2, item="02", descripcion="Acero", unidad="kg",
        metrado=10.0, precio_unitario=5.0,
    )

    class PresupuestoPrueba:
        ajustes = {
            "utilidad_modo": "apu",
            "utilidad_general_pct": 10,
            "ajustes_partidas_json": '[{"partida_id":"2","utilidad_pct":20,"indirectos_pct":0}]',
        }
        decimales = 2
        decimales_metrado = 2
        total = 280.0
        pie = ()

        @staticmethod
        def hojas():
            return [partida_a, partida_b]

        @staticmethod
        def importe(partida, precio):
            return round(partida.metrado * precio, 2)

        class moneda:
            @staticmethod
            def numero(valor, decimales=2):
                return f"{valor:.{decimales}f}"

    documento = complemento.reporte_oferta(PresupuestoPrueba())
    assert documento.titulo == "Simulación de utilidad y oferta — Ecuador"
    tabla = next(x for x in documento.bloques if isinstance(x, api.Tabla))
    assert tabla.filas[0][7] == 10.0
    assert tabla.filas[0][9] == 110.0
    assert tabla.filas[1][7] == 20.0
    assert tabla.filas[1][9] == 6.0
    # El reporte es una simulación: el total original sigue siendo 280.
    assert PresupuestoPrueba.total == 280.0


def test_reporte_oferta_desglosa_indirectos_y_utilidad_por_rubro():
    partida_a = SimpleNamespace(
        id=1, item="01", descripcion="Hormigón", unidad="m3",
        metrado=2.0, precio_unitario=100.0,
    )
    partida_b = SimpleNamespace(
        id=2, item="02", descripcion="Acero", unidad="kg",
        metrado=10.0, precio_unitario=5.0,
    )

    class PresupuestoPrueba:
        ajustes = {
            "utilidad_modo": "apu",
            "utilidad_general_pct": 10,
            "indirectos_general_pct": 5,
            "ajustes_partidas_json": '[{"partida_id":"2","utilidad_pct":20,"indirectos_pct":8}]',
        }
        decimales = 2
        decimales_metrado = 2
        total = 280.0
        pie = ()

        @staticmethod
        def hojas():
            return [partida_a, partida_b]

        @staticmethod
        def importe(partida, precio):
            return round(partida.metrado * precio, 2)

        class moneda:
            @staticmethod
            def numero(valor, decimales=2):
                return f"{valor:.{decimales}f}"

    documento = complemento.reporte_oferta(PresupuestoPrueba())
    campos = next(x for x in documento.bloques if isinstance(x, api.Campos))
    valores = dict(campos.pares)
    assert valores["Costo directo"] == "250.00"
    assert valores["Total de indirectos simulados"] == "14.00"
    assert valores["Total de utilidad simulada"] == "31.80"
    assert valores["Subtotal simulado sin impuestos"] == "295.80"
    tabla = next(x for x in documento.bloques if isinstance(x, api.Tabla))
    assert tabla.filas[0][5] == 5.0
    assert tabla.filas[0][6] == 10.0
    assert tabla.filas[0][7] == 10.0
    assert tabla.filas[0][8] == 21.0
    assert tabla.filas[1][5] == 8.0
    assert tabla.filas[1][6] == 4.0
    assert tabla.filas[1][7] == 20.0
    assert tabla.filas[1][8] == 10.8
    # La simulación no escribe sobre el presupuesto original.
    assert PresupuestoPrueba.total == 280.0


def test_modalidad_oferta_no_modifica_precio_unitario_y_separa_utilidad():
    partida = SimpleNamespace(
        id=7, item="07", descripcion="Excavación", unidad="m3",
        metrado=3.0, precio_unitario=20.0,
    )

    class PresupuestoOferta:
        ajustes = {"utilidad_modo": "oferta", "utilidad_general_pct": 15}
        decimales = 2
        decimales_metrado = 2
        total = 69.0
        pie = ()

        @staticmethod
        def hojas():
            return [partida]

        @staticmethod
        def importe(partida, precio):
            return round(partida.metrado * precio, 2)

        class moneda:
            @staticmethod
            def numero(valor, decimales=2):
                return f"{valor:.{decimales}f}"

    documento = complemento.reporte_oferta(PresupuestoOferta())
    campos = next(x for x in documento.bloques if isinstance(x, api.Campos))
    valores = dict(campos.pares)
    assert valores["Costo directo"] == "60.00"
    assert valores["Total de utilidad simulada"] == "9.00"
    assert valores["Subtotal simulado sin impuestos"] == "69.00"
    tabla = next(x for x in documento.bloques if isinstance(x, api.Tabla))
    assert tabla.filas[0][5] == 0.0
    assert tabla.filas[0][6] == 0.0
    assert tabla.filas[0][9] == 20.0


def test_base_ecuador_carga_salarios_y_rubros_sin_inventar_precios():
    ruta = RAIZ / "complementos" / "pais-ecuador" / "datos" / "base_ecuador.json"
    base = json.loads(ruta.read_text(encoding="utf-8"))
    assert base["pais_iso"] == "EC"
    assert base["moneda"] == "USD"
    assert set(base["datos"]) == set(complemento._CATEGORIAS_BASE)
    assert len(base["datos"]["salarios"]) == 15
    assert len(base["datos"]["rubros"]) == 7
    assert len(base["datos"]["materiales"]) == 8
    assert len(base["datos"]["equipos"]) == 4
    assert len(base["datos"]["rendimientos"]) == 7
    assert len(base["datos"]["indices"]) == 154
    assert base["actualizado_en"] == "2026-12-02"


def test_valor_csv_acepta_decimal_coma_y_punto_y_rechaza_ambiguos():
    assert complemento._valor_csv("123.45") == 123.45
    assert complemento._valor_csv("123,45") == 123.45
    assert complemento._valor_csv("") is None
    import pytest
    with pytest.raises(ValueError):
        complemento._valor_csv("1.234,56")


def test_manifiesto_declara_api6_y_version_actual_del_complemento():
    ruta = RAIZ / "complementos" / "pais-ecuador" / "complemento.json"
    manifiesto = json.loads(ruta.read_text(encoding="utf-8"))
    assert manifiesto["api_version"] == 6
    assert manifiesto["version"] == "2.1.0"


def test_gestion_base_consulta_catalogo_local_y_filtros():
    class Contexto:
        ajustes = {}

        def __init__(self):
            self.mensajes = []

        def leer_datos(self, nombre):
            return None

        def recurso(self, ruta):
            return (RAIZ / "complementos" / "pais-ecuador" / ruta).read_bytes()

        def guardar_datos(self, nombre, contenido):
            # La primera consulta instala la plantilla local una sola vez.
            assert nombre == complemento._ARCHIVO_BASE
            assert len(json.loads(contenido)["datos"]["materiales"]) == 8

        def pedir_datos(self, titulo, campos, *, texto=""):
            return {"operacion": "Consultar", "categoria": "todas", "buscar": "hormigón"}

        def avisar(self, texto):
            self.mensajes.append(texto)

    ctx = Contexto()
    complemento.gestionar_base_ecuador(ctx)
    assert len(ctx.mensajes) == 1
    assert "Registros encontrados:" in ctx.mensajes[0]
    assert "EC-HOR-001" in ctx.mensajes[0]
    assert "Plantilla APU" in ctx.mensajes[0]


def test_gestion_base_importa_csv_y_persiste_trazabilidad(tmp_path):
    csv_path = tmp_path / "materiales.csv"
    csv_path.write_text(
        "categoria,codigo,descripcion,unidad,valor,fuente,vigencia,clasificacion\n"
        "materiales,CEM-001,Cemento Portland,saco,8.75,Proveedor local,2026-11,referencial\n",
        encoding="utf-8",
    )

    class Contexto:
        ajustes = {}

        def __init__(self):
            self.guardado = None
            self.mensajes = []

        def leer_datos(self, nombre):
            return None

        def recurso(self, ruta):
            return (RAIZ / "complementos" / "pais-ecuador" / ruta).read_bytes()

        def guardar_datos(self, nombre, contenido):
            self.guardado = (nombre, json.loads(contenido))

        def pedir_datos(self, titulo, campos, *, texto=""):
            return {"operacion": "Importar CSV", "categoria": "todas", "buscar": ""}

        def pedir_archivo(self, extensiones):
            assert extensiones == ("csv",)
            return str(csv_path)

        def avisar(self, texto):
            self.mensajes.append(texto)

    ctx = Contexto()
    complemento.gestionar_base_ecuador(ctx)
    nombre, base = ctx.guardado
    assert nombre == complemento._ARCHIVO_BASE
    assert len(base["datos"]["materiales"]) == 1
    registro = base["datos"]["materiales"][0]
    assert registro["codigo"] == "CEM-001"
    assert registro["valor"] == 8.75
    assert registro["fuente"] == "Proveedor local"
    assert registro["vigencia"] == "2026-11"
    assert registro["clasificacion"] == "referencial"
    assert base["actualizado_en"]
    assert "Importación completada: 1 registros" in ctx.mensajes[-1]


def test_gestion_base_archivo_invalido_no_guarda_parcialmente(tmp_path):
    csv_path = tmp_path / "invalido.csv"
    csv_path.write_text(
        "categoria,codigo,descripcion,unidad,valor,fuente,vigencia,clasificacion\n"
        "materiales,A,Material A,kg,2.5,Fuente,2026,referencial\n"
        "desconocida,B,Material B,kg,3,Fuente,2026,referencial\n",
        encoding="utf-8",
    )

    class Contexto:
        ajustes = {}

        def leer_datos(self, nombre):
            return None

        def recurso(self, ruta):
            return (RAIZ / "complementos" / "pais-ecuador" / ruta).read_bytes()

        def pedir_datos(self, titulo, campos, *, texto=""):
            return {"operacion": "Importar CSV", "categoria": "todas", "buscar": ""}

        def pedir_archivo(self, extensiones):
            return str(csv_path)

        def guardar_datos(self, nombre, contenido):
            # Solo se permite inicializar la plantilla; el CSV inválido no debe alterar el catálogo.
            assert nombre == complemento._ARCHIVO_BASE
            assert json.loads(contenido)["datos"]["materiales"] == []

        def avisar(self, texto):
            pass

    import pytest
    with pytest.raises(api.ErrorComplemento, match="categoría no válida"):
        complemento.gestionar_base_ecuador(Contexto())


def _contexto_aplicar_catalogo(aceptar=True):
    insumos = [
        SimpleNamespace(
            recurso_id=101, codigo="MAT-001", descripcion="Cemento",
            tipo="MAT", unidad="saco", precio=9.5, es_subpartida=False,
            es_porcentaje=False,
        ),
        SimpleNamespace(
            recurso_id=102, codigo="MAT-002", descripcion="Arena",
            tipo="MAT", unidad="m3", precio=12.0, es_subpartida=False,
            es_porcentaje=False,
        ),
        SimpleNamespace(
            recurso_id=103, codigo="MO-001", descripcion="Albañil",
            tipo="MO", unidad="h", precio=4.0, es_subpartida=False,
            es_porcentaje=False,
        ),
        SimpleNamespace(
            recurso_id=104, codigo="MAT-003", descripcion="Herramienta %",
            tipo="MAT", unidad="%CD", precio=3.0, es_subpartida=False,
            es_porcentaje=True,
        ),
    ]
    partida = SimpleNamespace(acu=tuple(insumos))
    base = {
        "pais_iso": "EC",
        "moneda": "USD",
        "datos": {
            "salarios": [],
            "materiales": [
                {"codigo": "MAT-001", "descripcion": "Cemento",
                 "unidad": "saco", "valor": 8.75, "fuente": "Lista proveedor",
                 "vigencia": "2026-11", "clasificacion": "referencial"},
                {"codigo": "MAT-002", "descripcion": "Arena",
                 "unidad": "kg", "valor": 0.25, "fuente": "Lista proveedor",
                 "vigencia": "2026-11", "clasificacion": "referencial"},
                {"codigo": "MAT-003", "descripcion": "Herramienta",
                 "unidad": "%CD", "valor": 2.0, "fuente": "Prueba",
                 "vigencia": "2026-11", "clasificacion": "personalizada"},
            ],
            "equipos": [], "rendimientos": [], "rubros": [], "indices": [],
        },
        "actualizado_en": None,
    }

    class Editor:
        def __init__(self):
            self.precios = None

        def fijar_precios(self, precios):
            self.precios = dict(precios)

    class Contexto:
        def __init__(self):
            self.presupuesto = SimpleNamespace(hojas=lambda: [partida])
            self.editar = Editor()
            self.mensajes = []
            self.confirmacion = aceptar

        def leer_datos(self, nombre):
            return None

        def recurso(self, ruta):
            return json.dumps(base).encode("utf-8")

        def guardar_datos(self, nombre, contenido):
            pass

        def pedir_datos(self, titulo, campos, *, texto=""):
            self.opciones_categoria = campos[0].opciones
            return {"categoria": "materiales"}

        def preguntar(self, texto):
            self.confirmacion_texto = texto
            return self.confirmacion

        def avisar(self, texto):
            self.mensajes.append(texto)

    return Contexto()


def test_aplicar_catalogo_apu_solo_actualiza_coincidencia_exacta_y_confirmada():
    ctx = _contexto_aplicar_catalogo(aceptar=True)
    complemento.aplicar_catalogo_apu(ctx)
    assert ctx.editar.precios == {101: 8.75}
    assert ctx.opciones_categoria == ("materiales", "equipos")
    assert "MAT-001" in ctx.confirmacion_texto
    assert "MAT-002" not in ctx.confirmacion_texto
    assert "Se actualizaron 1 precios" in ctx.mensajes[-1]


def test_aplicar_catalogo_apu_cancelado_no_modifica_precios():
    ctx = _contexto_aplicar_catalogo(aceptar=False)
    complemento.aplicar_catalogo_apu(ctx)
    assert ctx.editar.precios is None
    assert "No se modificaron" in ctx.mensajes[-1]


def test_api6_conserva_operaciones_transaccionales_de_apu_pie_y_expediente():
    assert api.API_VERSION == 6
    assert hasattr(api.Editor, "reemplazar_apu")
    assert hasattr(api.Editor, "reemplazar_pie")
    assert hasattr(api.Contexto, "expediente_contractual_ecuador")
    assert api.RubroPie("GG", "Gastos generales", "pct_cd", 8).pct == 8
    recurso = api.RecursoAPU(
        codigo="EC-MAT-TEST", descripcion="Cemento", tipo="MAT",
        unidad="saco", precio=8.5, cantidad=2.0, cuadrilla=0.0,
    )
    assert recurso.codigo == "EC-MAT-TEST"
    assert recurso.precio == 8.5

def test_editor_api4_reemplaza_apu_y_guarda_ajustes_en_una_transaccion(monkeypatch):
    import sqlite3
    from core import partidas_ops
    from core.complementos import contexto as contexto_core

    class OperacionesFalsas:
        _complemento = "pais-ecuador"

        def _pid_de(self, partida_id):
            return 1

        def _escribir(self, herramienta, pid, nivel, cambio):
            self.conn = sqlite3.connect(":memory:")
            self.conn.row_factory = sqlite3.Row
            self.conn.executescript(
                "CREATE TABLE proyectos (id INTEGER PRIMARY KEY, jornada_laboral REAL, complementos_ajustes TEXT);"
                "CREATE TABLE partidas (id INTEGER PRIMARY KEY, proyecto_id INTEGER, es_titulo INTEGER, es_subanalisis INTEGER, unidad TEXT, rendimiento REAL);"
                "CREATE TABLE recursos (id INTEGER PRIMARY KEY AUTOINCREMENT, codigo TEXT, descripcion TEXT, tipo TEXT, unidad TEXT, precio REAL, indice_inei TEXT);"
                "CREATE TABLE acu_items (id INTEGER PRIMARY KEY AUTOINCREMENT, partida_id INTEGER, recurso_id INTEGER, cuadrilla REAL, cantidad REAL, precio REAL, sub_partida_id INTEGER);"
            )
            self.conn.execute("INSERT INTO proyectos VALUES (1, 8, '{}')")
            self.conn.execute("INSERT INTO partidas VALUES (10, 1, 0, 0, 'm2', 1)")
            try:
                resultado = cambio(self.conn, {})
                self.conn.commit()
                return resultado
            except Exception:
                self.conn.rollback()
                raise

    monkeypatch.setattr(partidas_ops, "_recalcular_pu", lambda conn, partida_id: None)
    ops = OperacionesFalsas()
    editor = contexto_core._Editor(ops, 1)
    editor.reemplazar_apu(
        10, 8.0,
        [api.RecursoAPU(
            codigo="EC-API4-01", descripcion="Cemento", tipo="MAT",
            unidad="saco", precio=8.5, cantidad=2.0,
        )],
        ajustes={"snapshot_prueba": "fuente y vigencia"},
    )
    fila = ops.conn.execute(
        "SELECT r.codigo, ai.cantidad, ai.precio FROM acu_items ai "
        "JOIN recursos r ON r.id=ai.recurso_id WHERE ai.partida_id=10"
    ).fetchone()
    assert tuple(fila) == ("EC-API4-01", 2.0, 8.5)
    ajustes = json.loads(ops.conn.execute(
        "SELECT complementos_ajustes FROM proyectos WHERE id=1"
    ).fetchone()[0])
    assert ajustes["pais-ecuador"]["snapshot_prueba"] == "fuente y vigencia"

def test_aplicar_comercial_al_pie_genera_lineas_reales_y_conserva_snapshot():
    class Editor:
        def __init__(self):
            self.llamadas = []
        def reemplazar_pie(self, lineas, *, ajustes=None):
            self.llamadas.append((lineas, dict(ajustes or {})))

    class Contexto:
        ajustes = {
            "utilidad_modo": "oferta",
            "indirectos_general_pct": 8,
            "utilidad_general_pct": 10,
            "ind_admin_pct": 5,
            "ind_tecnico_pct": 3,
        }
        presupuesto = SimpleNamespace(
            moneda=SimpleNamespace(nombre="Dólares"),
            pie=(SimpleNamespace(es_impuesto=True, pct=15),),
        )
        def __init__(self):
            self.editar = Editor()
            self.mensajes = []
        def preguntar(self, texto):
            self.confirmacion = texto
            return True
        def avisar(self, texto):
            self.mensajes.append(texto)

    ctx = Contexto()
    complemento.aplicar_comercial_al_pie(ctx)
    assert len(ctx.editar.llamadas) == 1
    lineas, ajustes = ctx.editar.llamadas[0]
    assert [(x.codigo, x.tipo, x.pct) for x in lineas] == [
        ("EC_IND_ADMIN_PCT", "pct_cd", 5.0),
        ("EC_IND_TECNICO_PCT", "pct_cd", 3.0),
        ("SUB_CD_IND", "subtotal", 0.0),
        ("UTIL", "pct_sub", 10.0),
        ("SUB", "subtotal", 0.0),
        ("IVA", "pct_sub", 15.0),
    ]
    assert ajustes["pie_ecuador_aplicado"] == "1"
    assert "reemplazarán las líneas actuales" in ctx.confirmacion
    assert "transacción deshacible" in ctx.mensajes[-1]


def test_aplicar_comercial_al_pie_rechaza_porcentajes_personalizados_por_partida():
    class Contexto:
        ajustes = {
            "utilidad_modo": "oferta",
            "ajustes_partidas_json": '[{"partida_id":"3","utilidad_pct":12,"indirectos_pct":8}]',
        }
        presupuesto = SimpleNamespace(moneda=SimpleNamespace(nombre="Dólares"), pie=())
    import pytest
    with pytest.raises(api.ErrorComplemento, match="porcentajes particulares"):
        complemento.aplicar_comercial_al_pie(Contexto())


def test_editor_api5_reemplaza_pie_y_guarda_snapshot_en_una_transaccion():
    import sqlite3
    from core.complementos import contexto as contexto_core

    class OperacionesFalsas:
        _complemento = "pais-ecuador"
        def _escribir(self, herramienta, pid, nivel, cambio):
            self.conn = sqlite3.connect(":memory:")
            self.conn.row_factory = sqlite3.Row
            self.conn.executescript(
                "CREATE TABLE proyectos (id INTEGER PRIMARY KEY, complementos_ajustes TEXT);"
                "CREATE TABLE pie_rubros (id INTEGER PRIMARY KEY AUTOINCREMENT, proyecto_id INTEGER,"
                "codigo TEXT,nombre TEXT,pct REAL,activo INTEGER,orden INTEGER,tipo TEXT,"
                "mostrar_pct INTEGER,destacado INTEGER);"
                "INSERT INTO proyectos VALUES (1, '{}');"
            )
            try:
                cambio(self.conn, {})
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    ops = OperacionesFalsas()
    editor = contexto_core._Editor(ops, 1)
    editor.reemplazar_pie(
        [
            api.RubroPie("GG", "Gastos generales", "pct_cd", 8.0),
            api.RubroPie("SUB", "Subtotal", "subtotal"),
            api.RubroPie("UTIL", "Utilidad", "pct_sub", 10.0),
        ],
        ajustes={"pie_ecuador_aplicado": "1", "snapshot": "EC-PIE-1"},
    )
    filas = ops.conn.execute(
        "SELECT codigo,tipo,pct,orden FROM pie_rubros WHERE proyecto_id=1 ORDER BY orden"
    ).fetchall()
    assert [tuple(x) for x in filas] == [
        ("GG", "pct_cd", 8.0, 0),
        ("SUB", "subtotal", 0.0, 1),
        ("UTIL", "pct_sub", 10.0, 2),
    ]
    guardados = json.loads(ops.conn.execute(
        "SELECT complementos_ajustes FROM proyectos WHERE id=1"
    ).fetchone()[0])
    assert guardados["pais-ecuador"] == {
        "pie_ecuador_aplicado": "1", "snapshot": "EC-PIE-1",
    }


def test_editor_api5_rechaza_codigos_de_pie_duplicados():
    from core.complementos import contexto as contexto_core
    class OperacionesFalsas:
        _complemento = "pais-ecuador"
    editor = contexto_core._Editor(OperacionesFalsas(), 1)
    import pytest
    with pytest.raises(api.ErrorComplemento, match="duplicado"):
        editor.reemplazar_pie([
            api.RubroPie("GG", "Gastos generales", "pct_cd", 8),
            api.RubroPie("gg", "Otro gasto", "pct_cd", 2),
        ])


def test_pie_nucleo_calcula_indirectos_utilidad_e_iva_en_orden_correcto(monkeypatch):
    import sqlite3
    import sys
    from types import ModuleType
    from core import pie

    db = ModuleType("core.database")
    db._rn = lambda valor, dec: round(valor, dec)
    db.get_decimales_ppto = lambda: 2
    monkeypatch.setitem(sys.modules, "core.database", db)

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        "CREATE TABLE pie_rubros (proyecto_id INTEGER,codigo TEXT,nombre TEXT,"
        "pct REAL,activo INTEGER,orden INTEGER,tipo TEXT,mostrar_pct INTEGER,destacado INTEGER);"
        "CREATE TABLE gastos_generales (proyecto_id INTEGER,rubro TEXT,tipo TEXT,"
        "precio REAL,cantidad REAL,pct_participacion REAL);"
    )
    filas = [
        ("EC_IND_ADMIN_PCT", "Administración", 5, "pct_cd"),
        ("EC_IND_TECNICO_PCT", "Personal técnico", 3, "pct_cd"),
        ("SUB_CD_IND", "Subtotal CD + indirectos", 0, "subtotal"),
        ("UTIL", "Utilidad", 10, "pct_sub"),
        ("SUB", "Subtotal", 0, "subtotal"),
        ("IVA", "IVA", 15, "pct_sub"),
    ]
    for orden, (codigo, nombre, pct, tipo) in enumerate(filas):
        conn.execute(
            "INSERT INTO pie_rubros VALUES (1,?,?,?,?,?,?,1,0)",
            (codigo, nombre, pct, 1, orden, tipo),
        )
    lineas, total = pie.calcular_pie(conn, 1, 1000.0)
    valores = {x["codigo"]: x["valor"] for x in lineas}
    assert valores == {
        "EC_IND_ADMIN_PCT": 50.0,
        "EC_IND_TECNICO_PCT": 30.0,
        "SUB_CD_IND": 1080.0,
        "UTIL": 108.0,
        "SUB": 1188.0,
        "IVA": 178.2,
    }
    assert total == 1366.2
    conn.close()


def test_reajuste_pol_inomico_ecuador_con_cuadrilla_y_componentes():
    import importlib.util, sys
    ruta = RAIZ / "complementos" / "pais-ecuador" / "reajuste_precios_ecuador.py"
    spec = importlib.util.spec_from_file_location("reajuste_ec", ruta)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    xs = [
        mod.Componente("B", "Mano de obra", .300, "mano_obra"),
        mod.Componente("C", "Cemento", .500, "principal", 100, 110, "INEC IPCO", "2026-01", "2026-02"),
        mod.Componente("X", "No principales", .200, "no_principal", 200, 210, "INEC IPCO tipología", "2026-01", "2026-02"),
    ]
    r = mod.calcular_reajuste(1000, xs, cuadrilla_base=500, cuadrilla_periodo=550)
    from decimal import Decimal
    assert r.factor == Decimal("1.090")
    assert r.pr == 1090
    assert r.reajuste == 90


def test_reajuste_ecuador_descuenta_anticipo_proporcional():
    import importlib.util
    ruta = RAIZ / "complementos" / "pais-ecuador" / "reajuste_precios_ecuador.py"
    spec = importlib.util.spec_from_file_location("reajuste_ec", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    r = mod.calcular_reajuste(1000, [mod.Componente("C","Cemento",1,"principal",100,120,"INEC","2026-01","2026-02")], anticipo_proporcional=200)
    assert r.po == 800 and r.pr == 960 and r.reajuste == 160


def test_reajuste_ecuador_valida_suma_coeficientes_y_limite_x():
    import pytest
    import importlib.util
    ruta = RAIZ / "complementos" / "pais-ecuador" / "reajuste_precios_ecuador.py"
    spec = importlib.util.spec_from_file_location("reajuste_ec", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with pytest.raises(mod.ErrorReajuste, match="1,000"):
        mod.validar_formula([mod.Componente("C","Cemento",.8,"principal",100,110,"INEC","2026-01","2026-02")])
    with pytest.raises(mod.ErrorReajuste, match="0,200"):
        mod.validar_formula([
            mod.Componente("C","Cemento",.799,"principal",100,110,"INEC","2026-01","2026-02"),
            mod.Componente("X","No principales",.201,"no_principal",100,110,"INEC","2026-01","2026-02")])


def test_reajuste_ecuador_registra_accion_de_importacion_de_indices():
    app = api.Aplicacion("pais-ecuador")
    complemento.registrar(app)
    assert ("accion", "gestionar-reajuste-precios-ecuador") in {(r.clase, r.clave) for r in app._registros}
    assert ("accion", "configurar-formula-contractual-ecuador") in {(r.clase, r.clave) for r in app._registros}


def test_accion_expediente_ejecuta_flujo_de_guardado_sin_errores():
    class ContextoPrueba:
        def __init__(self):
            self.guardado = None
            self.avisos = []
            self.formularios = 0

        def expediente_contractual_ecuador(self, accion, datos=None):
            if accion == "listar":
                return {
                    "partidas": [{"id": 10, "item": "01", "descripcion": "Excavación"}],
                    "planillas": [],
                }
            self.guardado = (accion, datos)
            return None

        def pedir_datos(self, titulo, campos, texto=""):
            self.formularios += 1
            if self.formularios == 1:
                return {"operacion": "cronograma"}
            return {
                "fecha_inicio": "2026-01-01",
                "fecha_fin": "2026-12-31",
                "documento": "Cronograma aprobado",
                "version": "1",
                "aprobado_en": "2025-12-20",
                "aprobado_por": "Fiscalizador",
                "observaciones": "",
            }

        def avisar(self, texto):
            self.avisos.append(texto)

    ctx = ContextoPrueba()
    complemento.gestionar_expediente_contractual_ecuador(ctx)

    assert ctx.guardado == (
        "cronograma",
        {
            "fecha_inicio": "2026-01-01",
            "fecha_fin": "2026-12-31",
            "documento": "Cronograma aprobado",
            "version": "1",
            "aprobado_en": "2025-12-20",
            "aprobado_por": "Fiscalizador",
            "observaciones": "",
        },
    )
    assert ctx.avisos



class ContextoExpedientePrueba:
    def __init__(self, respuestas):
        self.respuestas = list(respuestas)
        self.llamadas = []
        self.avisos = []

    def expediente_contractual_ecuador(self, accion, datos=None):
        self.llamadas.append((accion, datos))
        if accion == "listar":
            return {
                "partidas": [
                    {"id": 10, "item": "01.01", "descripcion": "Excavación"},
                    {"id": 11, "item": "01.02", "descripcion": "Hormigón"},
                ],
                "planillas": [
                    {"id": 20, "periodo_hasta": "2026-02-28", "estado": "abierta"},
                ],
            }
        if accion == "partida":
            return {"partida_id": datos["partida_id"], "valorizacion_id": datos.get("valorizacion_id")}
        return {"guardado": accion}

    def pedir_datos(self, titulo, campos, texto=""):
        return self.respuestas.pop(0)

    def avisar(self, mensaje):
        self.avisos.append(mensaje)


def test_accion_expediente_consulta_mapea_etiquetas_a_ids_reales():
    ctx = ContextoExpedientePrueba([
        {"operacion": "consultar_partida"},
        {
            "partida": "11 — 01.02 — Hormigón",
            "planilla": "20 — 2026-02-28 — abierta",
        },
    ])

    complemento.gestionar_expediente_contractual_ecuador(ctx)

    assert ctx.llamadas == [
        ("listar", None),
        ("partida", {"partida_id": 11, "valorizacion_id": 20}),
    ]
    assert '"partida_id": 11' in ctx.avisos[0]


def test_accion_expediente_guarda_criterio_con_ids_y_soporte_seleccionados():
    criterio = {
        "periodo_programado": "2026-02",
        "periodo_ejecucion": "2026-03",
        "causa_desfase": "entidad_contratante",
        "criterio_indice": "revision_manual",
        "periodo_indice_aplicado": "2026-03",
        "soporte": "Acta de fiscalización 014",
        "revisado_por": "Fiscalizador",
        "revisado_en": "2026-04-01",
        "observaciones": "Revisión documentada",
    }
    ctx = ContextoExpedientePrueba([
        {"operacion": "criterio_reajuste"},
        {
            "planilla": "20 — 2026-02-28 — abierta",
            "partida": "11 — 01.02 — Hormigón",
            **criterio,
        },
    ])

    complemento.gestionar_expediente_contractual_ecuador(ctx)

    accion, datos = ctx.llamadas[-1]
    assert accion == "criterio_reajuste"
    assert datos["valorizacion_id"] == 20
    assert datos["partida_id"] == 11
    assert datos["periodo_indice_aplicado"] == "2026-03"
    assert datos["soporte"] == "Acta de fiscalización 014"
    assert "se guardó" in ctx.avisos[-1]


def test_biblioteca_apu_inicial_se_siembra_automaticamente_y_es_consultable():
    class ContextoDatos:
        def __init__(self):
            self.datos = {}

        def leer_datos(self, nombre):
            return self.datos.get(nombre)

        def guardar_datos(self, nombre, contenido):
            self.datos[nombre] = contenido

        def recurso(self, nombre):
            return (RAIZ / "complementos" / "pais-ecuador" / nombre).read_bytes()

    ctx = ContextoDatos()
    modulo = complemento._modulo_biblioteca(ctx)
    biblioteca = complemento._biblioteca_actual(ctx, modulo)
    assert len(biblioteca["rubros"]) == 7
    assert {r["codigo"] for r in biblioteca["rubros"]} >= {
        "EC-HOR-001", "EC-MAM-001", "EC-ENL-001", "EC-ACE-001",
        "EC-EXC-001", "EC-EXC-002", "EC-REP-001",
    }
    assert ctx.leer_datos("biblioteca_rubros.json")
    assert all(c["precio"] == 0 for r in biblioteca["rubros"] for c in r["componentes"])
    assert all("Sin cotización" in c["fuente"] for r in biblioteca["rubros"] for c in r["componentes"])


def test_catalogo_laboral_inicial_carga_salarios_camicon_2026_documentados():
    class ContextoDatos:
        def __init__(self):
            self.datos = {}

        def leer_datos(self, nombre):
            return self.datos.get(nombre)

        def guardar_datos(self, nombre, contenido):
            self.datos[nombre] = contenido

        def recurso(self, nombre):
            return (RAIZ / "complementos" / "pais-ecuador" / nombre).read_bytes()

    ctx = ContextoDatos()
    modulo = complemento._modulo_mano_obra(ctx)
    catalogo = complemento._catalogo_laboral_actual(ctx, modulo)
    assert len(catalogo["trabajadores"]) == 15
    peon = next(t for t in catalogo["trabajadores"] if t["codigo"] == "MO-PEON")
    assert peon["ocupacion"] == "Peón"
    assert peon["remuneracion_mensual"] == 494.53
    assert peon["clasificacion"] == "oficial"
    assert "CAMICON" in peon["fuente"]
    assert ctx.leer_datos("mano_obra_ecuador.json")


def test_base_ecuador_incluye_salarios_fuentes_y_plantillas_apu():
    base = json.loads((RAIZ / "complementos" / "pais-ecuador" / "datos" / "base_ecuador.json").read_text(encoding="utf-8"))
    assert base["pais_iso"] == "EC"
    assert len(base["datos"]["salarios"]) == 15
    assert len(base["datos"]["rubros"]) == 7
    assert any(x["institucion"] == "INEC" for x in base["fuentes_consultadas"])


def test_biblioteca_apu_inicial_se_siembra_automaticamente_y_es_consultable():
    class ContextoDatos:
        def __init__(self):
            self.datos = {}

        def leer_datos(self, nombre):
            return self.datos.get(nombre)

        def guardar_datos(self, nombre, contenido):
            self.datos[nombre] = contenido

        def recurso(self, nombre):
            return (RAIZ / "complementos" / "pais-ecuador" / nombre).read_bytes()

    ctx = ContextoDatos()
    modulo = complemento._modulo_biblioteca(ctx)
    biblioteca = complemento._biblioteca_actual(ctx, modulo)
    assert len(biblioteca["rubros"]) == 7
    assert {r["codigo"] for r in biblioteca["rubros"]} >= {
        "EC-HOR-001", "EC-MAM-001", "EC-ENL-001", "EC-ACE-001",
        "EC-EXC-001", "EC-EXC-002", "EC-REP-001",
    }
    assert ctx.leer_datos("biblioteca_rubros.json")
    assert all(c["precio"] == 0 for r in biblioteca["rubros"] for c in r["componentes"])
    assert all("Sin cotización" in c["fuente"] for r in biblioteca["rubros"] for c in r["componentes"])


def test_catalogo_laboral_inicial_carga_salarios_camicon_2026_documentados():
    class ContextoDatos:
        def __init__(self):
            self.datos = {}

        def leer_datos(self, nombre):
            return self.datos.get(nombre)

        def guardar_datos(self, nombre, contenido):
            self.datos[nombre] = contenido

        def recurso(self, nombre):
            return (RAIZ / "complementos" / "pais-ecuador" / nombre).read_bytes()

    ctx = ContextoDatos()
    modulo = complemento._modulo_mano_obra(ctx)
    catalogo = complemento._catalogo_laboral_actual(ctx, modulo)
    assert len(catalogo["trabajadores"]) == 15
    peon = next(t for t in catalogo["trabajadores"] if t["codigo"] == "MO-PEON")
    assert peon["ocupacion"] == "Peón"
    assert peon["remuneracion_mensual"] == 494.53
    assert peon["clasificacion"] == "oficial"
    assert "CAMICON" in peon["fuente"]
    assert ctx.leer_datos("mano_obra_ecuador.json")


def test_base_ecuador_incluye_salarios_fuentes_y_plantillas_apu():
    base = json.loads((RAIZ / "complementos" / "pais-ecuador" / "datos" / "base_ecuador.json").read_text(encoding="utf-8"))
    assert base["pais_iso"] == "EC"
    assert len(base["datos"]["salarios"]) == 15
    assert len(base["datos"]["rubros"]) == 7
    assert any(x["institucion"] == "INEC" for x in base["fuentes_consultadas"])


def test_base_ecuador_migra_instalaciones_anteriores_sin_perder_datos_usuario():
    class ContextoDatos:
        def __init__(self):
            self.guardado = None
            self.base_anterior = {
                "pais_iso": "EC",
                "esquema": 1,
                "moneda": "USD",
                "datos": {
                    "salarios": [], "materiales": [{
                        "codigo": "MAT-LOCAL", "descripcion": "Material propio",
                        "unidad": "u", "valor": 2.5, "fuente": "Proveedor",
                        "vigencia": "2026-12", "clasificacion": "personalizada",
                    }],
                    "equipos": [], "rendimientos": [], "rubros": [], "indices": [],
                },
                "actualizado_en": None,
            }

        def leer_datos(self, nombre):
            return json.dumps(self.base_anterior)

        def recurso(self, nombre):
            return (RAIZ / "complementos" / "pais-ecuador" / nombre).read_bytes()

        def guardar_datos(self, nombre, contenido):
            self.guardado = json.loads(contenido)

    ctx = ContextoDatos()
    base = complemento._base_ecuador(ctx)
    assert len(base["datos"]["salarios"]) == 15
    assert len(base["datos"]["rubros"]) == 7
    assert base["datos"]["materiales"][0]["codigo"] == "MAT-LOCAL"
    assert ctx.guardado is not None
    assert ctx.guardado["datos"]["materiales"][0]["valor"] == 2.5


def test_biblioteca_y_catalogo_laboral_migran_si_ya_existia_un_catalogo_vacio():
    class ContextoDatos:
        def __init__(self):
            self.datos = {
                "biblioteca_rubros.json": json.dumps({"pais_iso": "EC", "esquema": 1, "rubros": []}),
                "mano_obra_ecuador.json": json.dumps({"pais_iso": "EC", "esquema": 1, "trabajadores": []}),
            }

        def leer_datos(self, nombre):
            return self.datos.get(nombre)

        def guardar_datos(self, nombre, contenido):
            self.datos[nombre] = contenido

        def recurso(self, nombre):
            return (RAIZ / "complementos" / "pais-ecuador" / nombre).read_bytes()

    ctx = ContextoDatos()
    rubros = complemento._biblioteca_actual(ctx, complemento._modulo_biblioteca(ctx))
    laboral = complemento._catalogo_laboral_actual(ctx, complemento._modulo_mano_obra(ctx))
    assert len(rubros["rubros"]) == 7
    assert len(laboral["trabajadores"]) == 15
    assert len(json.loads(ctx.datos["biblioteca_rubros.json"])["rubros"]) == 7
    assert len(json.loads(ctx.datos["mano_obra_ecuador.json"])["trabajadores"]) == 15


def test_indices_ipco_oficiales_se_siembran_hasta_ultimo_periodo_definitivo():
    class ContextoDatos:
        def __init__(self):
            self.datos = {}

        def leer_datos(self, nombre):
            return self.datos.get(nombre)

        def guardar_datos(self, nombre, contenido):
            self.datos[nombre] = contenido

        def recurso(self, nombre):
            return (RAIZ / "complementos" / "pais-ecuador" / nombre).read_bytes()

    ctx = ContextoDatos()
    base = complemento._indices_ipco_actuales(ctx)
    assert len(base["indices"]) == 154
    acero = sorted(
        (x for x in base["indices"] if x["codigo"] == "IPCO-ACERO-BARRAS"),
        key=lambda x: x["periodo"],
    )
    assert len(acero) == 11
    assert acero[0]["periodo"] == "2025-10"
    assert acero[-1]["periodo"] == "2026-08"
    assert acero[-1]["valor"] == 339.12
    assert all(x["ambito"] == "NACIONAL" and x["clasificacion"] == "oficial" for x in acero)
    assert not any(x["periodo"] == "2026-09" for x in base["indices"])
    assert json.loads(ctx.datos["indices_ipco_ecuador.json"])["indices"]


def test_base_ecuador_migra_tambien_series_ipco_mensuales():
    class ContextoDatos:
        def __init__(self):
            self.base_anterior = {
                "pais_iso": "EC", "esquema": 1, "moneda": "USD",
                "datos": {k: [] for k in complemento._CATEGORIAS_BASE},
                "actualizado_en": None,
            }
            self.guardado = None

        def leer_datos(self, nombre):
            return json.dumps(self.base_anterior)

        def recurso(self, nombre):
            return (RAIZ / "complementos" / "pais-ecuador" / nombre).read_bytes()

        def guardar_datos(self, nombre, contenido):
            self.guardado = json.loads(contenido)

    base = complemento._base_ecuador(ContextoDatos())
    assert len(base["datos"]["indices"]) == 154
