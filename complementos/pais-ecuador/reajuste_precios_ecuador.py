# SPDX-License-Identifier: GPL-3.0-or-later
"""Motor de reajuste contractual ecuatoriano conforme RGLOSNCP arts. 380-397."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

MAX_PRINCIPALES = 10
MAX_X = Decimal("0.200")
NORMATIVA = "RGLOSNCP, Decreto Ejecutivo 193, arts. 380-397; reforma 08-04-2026"

class ErrorReajuste(ValueError): pass

def D(v, campo):
    try: x = Decimal(str(v))
    except (InvalidOperation, ValueError, TypeError): raise ErrorReajuste(f"{campo}: número inválido") from None
    if not x.is_finite(): raise ErrorReajuste(f"{campo}: número no finito")
    return x

@dataclass(frozen=True)
class Componente:
    codigo: str
    nombre: str
    coeficiente: Decimal
    tipo: str = "principal"
    indice_base: Decimal | None = None
    indice_periodo: Decimal | None = None
    fuente: str = ""
    vigencia_base: str = ""
    vigencia_periodo: str = ""

@dataclass(frozen=True)
class Resultado:
    po: Decimal
    factor: Decimal
    pr: Decimal
    reajuste: Decimal
    detalle: tuple
    normativa: str = NORMATIVA

def validar_formula(componentes):
    xs = tuple(componentes)
    if not xs: raise ErrorReajuste("La fórmula contractual está vacía.")
    principales = [x for x in xs if x.tipo in ("principal", "mano_obra")]
    no_principales = [x for x in xs if x.tipo == "no_principal"]
    if len(principales) > MAX_PRINCIPALES: raise ErrorReajuste("Máximo diez componentes principales.")
    if len(no_principales) > 1: raise ErrorReajuste("El componente no principal debe ser un único término X.")
    suma, codigos = Decimal("0"), set()
    for x in xs:
        codigo = str(x.codigo or "").strip().upper()
        if not codigo or codigo in codigos: raise ErrorReajuste("Código vacío o duplicado.")
        codigos.add(codigo)
        if x.tipo not in ("principal", "mano_obra", "no_principal"): raise ErrorReajuste("Tipo de componente inválido.")
        p = D(x.coeficiente, f"Coeficiente {codigo}")
        if p < 0 or p != p.quantize(Decimal("0.001")): raise ErrorReajuste(f"Coeficiente {codigo} debe expresarse al milésimo.")
        suma += p
        if x.tipo == "no_principal" and p > MAX_X: raise ErrorReajuste("El coeficiente X no puede exceder 0,200.")
        if x.tipo != "mano_obra":
            b, a = D(x.indice_base, "Índice base"), D(x.indice_periodo, "Índice período")
            if b <= 0 or a <= 0: raise ErrorReajuste("Los índices deben ser mayores que cero.")
            if not x.fuente or not x.vigencia_base or not x.vigencia_periodo: raise ErrorReajuste(f"Faltan fuente/vigencias del índice {codigo}.")
    if suma != Decimal("1.000"): raise ErrorReajuste(f"La suma de coeficientes debe ser 1,000; se recibió {suma}.")
    return xs

def calcular_reajuste(po, componentes, *, anticipo_proporcional=0, cuadrilla_base=None, cuadrilla_periodo=None, decimales=2):
    """Pr = Po × Σ(pi × índice1/índice0); Po debe excluir anticipo proporcional."""
    xs = validar_formula(componentes)
    po, anticipo = D(po, "Po"), D(anticipo_proporcional, "Anticipo")
    if po < 0 or anticipo < 0 or anticipo > po: raise ErrorReajuste("Po/anticipo inválidos: el anticipo no puede superar Po.")
    po -= anticipo
    factor, detalle = Decimal("0"), []
    for x in xs:
        p = D(x.coeficiente, "Coeficiente")
        if x.tipo == "mano_obra":
            b, a = D(cuadrilla_base, "Bo"), D(cuadrilla_periodo, "B1")
            if b <= 0 or a <= 0: raise ErrorReajuste("Bo y B1 deben ser mayores que cero.")
            fuente = "Cuadrilla tipo contractual"
        else:
            b, a, fuente = D(x.indice_base, "Índice base"), D(x.indice_periodo, "Índice período"), x.fuente
        ratio, aporte = a / b, p * (a / b)
        factor += aporte
        detalle.append({"codigo":x.codigo,"nombre":x.nombre,"tipo":x.tipo,"coeficiente":str(p),"base":str(b),"periodo":str(a),"relacion":str(ratio),"aporte":str(aporte),"fuente":fuente,"vigencia_base":x.vigencia_base,"vigencia_periodo":x.vigencia_periodo})
    q = Decimal("1").scaleb(-int(decimales))
    base = po.quantize(q, rounding=ROUND_HALF_UP)
    pr = (po * factor).quantize(q, rounding=ROUND_HALF_UP)
    return Resultado(base, factor, pr, (pr-base).quantize(q), tuple(detalle))

def seleccionar_indice_x(ipco_tipologia, ipc_general):
    """X usa IPCO no principal por tipología; IPC general INEC solo como respaldo."""
    if ipco_tipologia is not None and D(ipco_tipologia, "IPCO X") > 0: return D(ipco_tipologia, "IPCO X"), "IPCO no principal por tipología"
    if ipc_general is None or D(ipc_general, "IPC general") <= 0: raise ErrorReajuste("Falta IPCO X y no hay IPC general INEC de respaldo.")
    return D(ipc_general, "IPC general"), "IPC general INEC"
