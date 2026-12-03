# Expediente contractual Ecuador por partida y planilla

Este módulo es una base de datos aditiva para documentar el cronograma contractual
y la trazabilidad del reajuste en contratos ecuatorianos. No modifica la tabla
actual `cronograma_partidas`, el Gantt, los metrados ni el cálculo general de
valorizaciones.

## Información registrada

- Cronograma contractual aprobado del proyecto: fechas, versión, documento,
  aprobación, responsable y observaciones.
- Fechas contractuales y reales de cada partida, causa del desfase, soporte y
  observaciones.
- Historial de reprogramaciones por partida. Una revisión marcada como aprobada
  exige fecha de aprobación y documento.
- Fecha de presentación y pago de cada planilla, con sus respectivos soportes.
- Criterio de reajuste por partida y planilla: período programado, período de
  ejecución, causa del desfase, período de índice aplicado, soporte, revisor y
  fecha de revisión.

## Seguridad de cálculo y alcance

El módulo **no elige automáticamente índices ni determina responsabilidad
jurídica**. Las causas incluyen contratista, entidad contratante, fuerza mayor,
concurrente, otra y pendiente de revisión. El estado inicial es siempre
pendiente de revisión.

Una decisión manual sobre el período de índice aplicado exige responsable,
fecha y soporte documental. Las reprogramaciones aprobadas también exigen
documento y fecha de aprobación. Esto evita convertir un retraso técnico en una
conclusión legal automática.

Las tablas se crean de forma aditiva mediante `asegurar_esquema(conn)`; no se
alteran ni eliminan los datos históricos del cronograma existente. Las funciones
reciben una conexión SQLite y no hacen `commit`: el llamador controla la
transacción. Las relaciones entre proyecto, partida y planilla se verifican
antes de guardar.

## Uso desde el núcleo

El módulo se importa como `core.ecuador_cronograma_contractual`. Las funciones
principales son:

- `guardar_cronograma_contractual(...)`
- `guardar_fechas_partida(...)`
- `registrar_reprogramacion(...)`
- `guardar_eventos_planilla(...)`
- `guardar_criterio_reajuste_partida(...)`
- `expediente_partida(...)` y `expediente_planilla(...)`

## Integración con el cálculo de reajuste por partida

El motor de valorizaciones consulta los criterios registrados para cada
partida y planilla. Solo calcula una partida cuando existe un criterio distinto
de pendiente de revisión, un período de índice aplicado, responsable, fecha de
revisión y soporte documental. Los valores de período y causa son capturados
por un usuario; el programa no deduce responsabilidad a partir de fechas ni
escoge un índice por su cuenta.

Cada partida se calcula con su propio período aplicado y la fórmula contractual
configurada. Si falta un criterio, soporte, índice o existe ambigüedad, la
planilla queda con reajuste incompleto y no se presenta una suma parcial como
total. El detalle identifica partidas calculadas y pendientes.

Al cerrar la planilla, el snapshot incluye fórmula contractual, resultados por
partida, criterios documentados e índices exactos de todos los períodos
utilizados. La huella SHA-256 protege el conjunto completo. Los reportes PDF y
Excel muestran el desglose por partida, período, criterio, causa registrada,
revisor y valores Po/Pr/reajuste. Reabrir la planilla invalida el snapshot según
el mecanismo existente.

Este cálculo continúa siendo provisional y requiere revisión del contrato,
cronograma vigente, documentos de aprobación, normativa aplicable e índices
oficiales definitivos. No constituye una determinación jurídica automática ni
sustituye la revisión de fiscalización/administración contractual.
