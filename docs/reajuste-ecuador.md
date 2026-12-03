# Reajuste contractual de precios — Ecuador

El complemento Ecuador incorpora el cálculo del reajuste a la capa de valorizaciones de Control de Obra. La integración se activa únicamente cuando el proyecto tiene guardado un snapshot contractual Ecuador.

## Flujo de configuración

1. En el proyecto, ejecutar **Configurar fórmula contractual y anticipo Ecuador**.
2. Seleccionar un archivo JSON con la fórmula del contrato.
3. Revisar y confirmar la fecha base, ámbito, anticipo, cuadrilla tipo y coeficientes.
4. Ejecutar **Importar índices IPCO/IPC para reajuste de precios Ecuador** para incorporar los índices mensuales del INEC.
5. Abrir o recalcular la valorización del período. El resumen incorpora el resultado del reajuste.

La importación de índices no cambia contratos ni planillas por sí sola. El cálculo no modifica metrados, precios unitarios ni valores contractuales.

## Estructura del archivo contractual

El archivo JSON debe contener:

- `pais_iso`: `EC`.
- `esquema`: `1`.
- `modalidad`: `precios_unitarios`.
- `fecha_base`: mes base contractual, `YYYY-MM`.
- `ambito`: ámbito exacto que debe coincidir con la columna `ambito` del CSV de índices.
- `anticipo_pct`: proporción entre 0 y 1 (por ejemplo, 0.20 representa 20%).
- `cuadrilla_base`: valor contractual Bo, mayor que cero.
- `cuadrilla_codigo`: código de la serie de cuadrilla tipo; por defecto `B1`.
- `componentes`: lista de componentes de la fórmula.

Cada componente contiene `codigo`, `nombre`, `coeficiente` y `tipo`. El tipo puede ser `principal`, `mano_obra` o `no_principal`. Para componentes distintos de mano de obra se requieren además `indice_base`, `fuente_base` y `vigencia_base`. La vigencia base de cada índice debe coincidir con `fecha_base`.

El validador exige coeficientes al milésimo, suma total 1.000, máximo diez componentes principales y término X no mayor que 0.200. No genera índices, cuadrillas, salarios ni coeficientes por su cuenta.

## CSV de índices

Columnas obligatorias:

`codigo,periodo,ambito,valor,fuente,clasificacion`

- `periodo`: `YYYY-MM`.
- `valor`: número positivo.
- `clasificacion`: `oficial`, `referencial` o `personalizada`.
- Para mano de obra, debe existir la serie mensual correspondiente al código de cuadrilla configurado (por defecto `B1`).
- Cada combinación de código, período y ámbito debe ser única para que el cálculo no sea ambiguo.

## Alcance y controles

- El cálculo se muestra como provisional y conserva el detalle de cada relación índice/período en el resultado.
- Si falta un índice o hay más de una coincidencia para el mismo código, mes y ámbito, el reajuste no se calcula.
- El anticipo se descuenta proporcionalmente del monto valorizado antes de aplicar el factor.
- Esta primera integración no automatiza todavía la selección de índices por mora o reprogramación del cronograma, ni la reliquidación definitiva cuando se publiquen índices definitivos. Esos casos requieren revisión contractual y una ampliación posterior.
- Antes de usar el resultado para una planilla oficial, el responsable debe comprobar la fórmula del contrato, la fecha base, la cuadrilla tipo, el cronograma vigente, el período de pago y las publicaciones definitivas del INEC.

## Snapshot por planilla

Al cerrar una valorización, si el proyecto tiene una fórmula contractual Ecuador activa, el sistema guarda un registro independiente asociado al ID de esa planilla. Incluye:

- Copia de la fórmula contractual utilizada.
- Copia de los registros de índices que coinciden con los códigos, el mes y el ámbito aplicados.
- Monto valorizado, anticipo proporcional, factor K, Pr, diferencia de reajuste y detalle de componentes.
- Fecha de captura y huella SHA-256 para detectar alteraciones.

La pantalla y los reportes PDF y Excel utilizan ese snapshot en lugar de recalcular con la base de índices actualizada. El PDF incorpora un bloque de reajuste separado; el Excel agrega una hoja «Reajuste Ecuador» con los valores y el detalle de los componentes. Si la huella no coincide, informa que el snapshot es inválido y no lo sustituye silenciosamente. El guardado del snapshot y el cambio de estado a cerrada se realizan dentro de la misma transacción. Al reabrir la planilla se elimina el snapshot, porque el metrado vuelve a ser editable; al cerrarla otra vez se genera uno nuevo. El snapshot incompleto también conserva el motivo y los índices encontrados para dejar constancia de que faltaban datos al cierre.

La base de datos crea la tabla de snapshots durante la inicialización, sin alterar las tablas históricas de metrados. Para las bases existentes, la inicialización normal del programa crea la tabla si todavía no existe.
