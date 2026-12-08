# Esquema MongoDB de AgroKODIT

Consolidación documental: **7 de diciembre de 2026**, copia habitual con cambios
locales y migraciones de `administracion` hasta **0021**. Se leyeron archivos;
no se ejecutaron pruebas, modelos, settings, migraciones o consultas a Atlas.

Este es el **contrato del código**, acompañado de evidencia histórica identificada.
No certifica que todos los documentos, índices o validadores remotos actuales
coincidan con él. Una comprobación en `agrokodit_ensayo` no verifica `agrokodit_db`.

**Actualización documental del 8/12/2026:** después de esta consolidación se
verificó y aplicó en la base habitual la [corrección acotada de esquema web](CORRECCION_ESQUEMA_WEB.md),
el 7/12: metadatos e índices de sesiones y tres descriptores históricos. Ese
procedimiento conserva documentos, referencias, contadores e historial; su
resultado posterior no debe confundirse con las limitaciones de la revisión
documental original que se describen abajo. No se realizaron nuevas consultas
a Atlas para preparar esta publicación.

## 1. Fuentes y cómo leer el diccionario

- [Modelos propios](../administracion/models.py): 15 modelos concretos.
- Migraciones 0001–0021 (`../administracion/migrations/`, referencia local no incluida): evolución y operaciones
  físicas específicas para Djongo, distintas a veces del estado Django.
- [Servicios de cosecha](../administracion/services.py),
  [cuadrillas](../administracion/servicios_cuadrillas.py),
  [tarifas automáticas](../administracion/tarifas_automaticas.py),
  [invitaciones](../administracion/invitaciones.py),
  [autorregistro](../administracion/autorregistro.py),
  [perfil](../administracion/perfil.py) y
  [resumen del Temporero](../administracion/resumen_temporero.py).
- Código instalado de **Django 3.1.12 / Djongo 1.3.7 / PyMongo 3.11.4**, coincidente
  con las versiones declaradas: lectura de sus fuentes, no ensayo de compatibilidad
  nuevo. Se consultaron los modelos de auth/sesiones/admin y los tipos del backend.

En las tablas, los nombres son **campos físicos esperados**: una relación Django
`usuario` se escribe normalmente `usuario_id`. Ningún modelo propio usa `db_table`
alternativo: el prefijo es `administracion_`.

| Notación | Tipo y alcance |
|---|---|
| `A` | ID numérico automático: estado Django `AutoField`, descriptor Djongo `int`; hay perfiles históricos `long`. BSON puede ser `int` o `long`. |
| `I` / `L` | `IntegerField` / `BigIntegerField`: descriptores `int` / `long`. No deducir el tamaño BSON de cada valor a partir del descriptor. |
| `P` / `PS` | `PositiveIntegerField` / `PositiveSmallIntegerField`: descriptores Djongo `long` / `int`; rango positivo en la validación Django, no prueba de un validator MongoDB. |
| `F` | `FloatField`: descriptor `double`. El código puede admitir valores numéricos BSON históricos compatibles; no afirmar que se auditó cada documento. |
| `S(n)` / `Texto` | `CharField(max_length=n)` / `TextField`: `string`. El límite de longitud es del código, no un límite BSON declarado en esta revisión. |
| `B` | `BooleanField`: `bool`. |
| `U` | `UUIDField`: valor lógico UUID; descriptor Djongo `string`, pero el backend declara UUID nativo y PyMongo puede escribir `binData`. Hay rutas históricas/directas con texto hexadecimal. Ver §6. |
| `D` / `DT` | `DateField` / `DateTimeField`: descriptor BSON `date`. `D` tiene significado de día; `DT` de instante. |
| `Ref(X)` | Referencia escalar al campo indicado, con el tipo de su destino. **No es un DBRef ni una clave foránea física de MongoDB.** |

**Obligatoriedad:** «Sí» significa `null=False` y `blank=False` en el modelo;
«No, NULL» admite `null=True`; «No, vacío» permite cadena vacía mediante `blank=True`.
Los campos automáticos también deben quedar presentes, aunque no los introduzca
el usuario. `—` significa **sin default explícito**, no un valor inventado.
Cuando un campo nullable no tiene default, su valor inicial normal es `None`.
Estas declaraciones no demuestran presencia obligatoria en documentos MongoDB.

`editable=False`, `choices`, `max_length`, validadores y `clean()` no son
restricciones físicas del servidor. Django no llama automáticamente `full_clean()`
al hacer cualquier `save()`; servicios y formularios aplican controles adicionales.

## 2. Terrenos y configuración de cosecha

### `administracion_predio` — Predio

| Campo | Tipo | Obligatorio | Default explícito / regla |
|---|---|---|---|
| `id` | A, PK | Sí, automático | Contador Djongo; no es `_id`. |
| `nombre` | S(100) | Sí | —; no único por modelo. |
| `ubicacion` | S(200) | Sí | —. |

### `administracion_huerto` — Huerto

| Campo | Tipo | Obligatorio | Default explícito / regla |
|---|---|---|---|
| `id` | A, PK | Sí, automático | Contador. |
| `nombre` | S(100) | Sí | —. |
| `predio_id` | Ref(Predio.id), A | Sí | —; `CASCADE` en ORM. |
| `estado_cosecha` | S(20) | Sí | `NO_INICIADO`; también `EN_PROCESO`, `COSECHADO`. |
| `tipo_unidad` | S(20) | Sí | `KG`; también `CAPACHO`, `CAJA`, `BIN`. |
| `tarifa_pago` | I | Sí | `150`; configuración actual, no historial de una entrega. |

### `administracion_cuartel` — Cuartel

| Campo | Tipo | Obligatorio | Default explícito / regla |
|---|---|---|---|
| `id` | A, PK | Sí, automático | Contador. |
| `nombre` | S(100) | Sí | —. |
| `huerto_id` | Ref(Huerto.id), A | Sí | —; `CASCADE` en ORM. |
| `hectareas` | F | Sí | —; no `MinValueValidator` declarado en este campo. |

La ubicación del trabajador se obtiene por cuartel→huerto→predio. El modelo no
impone unicidad de nombres de terrenos ni una restricción compuesta por ubicación.

## 3. Identidad, contactos e invitaciones

### `administracion_trabajador` — Trabajador

| Campo | Tipo | Obligatorio | Default explícito / regla |
|---|---|---|---|
| `rut` | S(12), PK | Sí | —; identidad laboral lógica. Normalización/validación en formularios y servicios. |
| `qr_uuid` | U, único | Sí, automático | `uuid.uuid4`; no editable; identidad estable del trabajador, no de una entrega. |
| `usuario_id` | Ref(User.id), A, 1:1 | Sí | —; `CASCADE` en ORM. |
| `cargo` | S(50) | Sí | `Temporero/a`; no tiene `choices` en el modelo. |
| `cuartel_asignado_id` | Ref(Cuartel.id), A | No, NULL | —; `SET_NULL` en ORM. |
| `recolectado_hoy` | I | Sí | `0`. |
| `recolectado_semana` | I | Sí | `0`. |
| `ultima_entrega_en` | DT | No, NULL | —; reserva/control de intervalo, no editable. |
| `ultima_entrega_uuid` | U | No, NULL | —; identificador del control de última entrega, no editable. |

Los resúmenes actuales consultan entregas y jornadas; no interpretar los dos
contadores como prueba de ganancias históricas. «Pendiente de asignación» se deriva
de relaciones existentes, no es un campo nuevo. `rut_formateado` es una propiedad
Python, no una columna. Ver §6 para el `id` legado conservado.

### `administracion_datoscuenta` — DatosCuenta, 0021

| Campo | Tipo | Obligatorio | Default explícito / regla |
|---|---|---|---|
| `usuario_id` | Ref(User.id), A, PK y 1:1 | Sí | —; `db_constraint=False`, `CASCADE` en ORM; sin `id` numérico propio. |
| `telefono` | S(32) | No, vacío | `''`. |
| `telefono_emergencia` | S(32) | No, vacío | `''`. |
| `version_aviso_presentado` | S(32) | No, vacío | `''`; no editable. |
| `aviso_presentado_en` | DT | No, NULL | —; no editable. |

El correo está en **`auth_user.email`**, no aquí. Una cuenta antigua o un
Administrador sin Trabajador puede no tener DatosCuenta; el GET no lo crea.
Los teléfonos son opcionales: el formulario admite `+`, dígitos y separadores,
elimina espacios/paréntesis/guiones y exige 7–15 dígitos si hay contenido.
No se afirma verificación del correo ni de los teléfonos.

El servicio limita la edición a contactos propios de una cuenta activa. En Mongo
coordina correo y teléfonos mediante una sesión/transacción nativa; no sustituye
esa garantía por `transaction.atomic()` de Djongo. El soporte de transacciones
depende del entorno. La columna de aviso conserva su nombre, pero el código la
actualiza **al cerrar mediante POST la versión vigente**, no al pedir el GET.
La versión actual del servicio es `uso-datos-1`. No acredita lectura,
consentimiento ni cumplimiento legal.

### `administracion_invitaciontrabajador` — InvitacionTrabajador, 0019

| Campo | Tipo | Obligatorio | Default explícito / regla |
|---|---|---|---|
| `id` | U, PK | Sí, automático | `uuid.uuid4`; el servicio puede recibir el UUID de la operación. |
| `codigo_hash` | S(64), único | Sí | —; huella SHA-256, no código en claro; no editable. |
| `rut` | S(12) | Sí | —; RUT vinculado normalizado; **no** FK ni campo único del modelo. |
| `emisor_id` | Ref(User.id), A | Sí | —; `PROTECT` ORM, `db_constraint=False`, `db_index=False`. |
| `cargo` | S(50) | Sí | `Temporero/a`, única opción; no editable. |
| `creada_en` | DT | Sí, automático | `timezone.now`; no editable. |
| `vence_en` | DT | Sí | —. |
| `estado` | S(16) | Sí | `PENDIENTE`; también `EN_PROCESO`, `UTILIZADA`, `REVOCADA`; no editable. |
| `reserva_uuid` | U | No, NULL | —; no editable. |
| `reservada_en` | DT | No, NULL | —; no editable. |
| `utilizada_en` | DT | No, NULL | —; no editable. |

El código emitido tiene 43 caracteres `[A-Za-z0-9_-]`; solo se recortan espacios
exteriores antes de calcular la huella. La caducidad inicial habitual de 24 horas
es un **default del servicio**, no de `vence_en`. El estado visual «vencida» se
deriva de la fecha; no existe una opción persistida `VENCIDA` en este modelo.

El servicio comprueba código, RUT, caducidad y estado y reserva mediante una
actualización condicional atómica. Autorregistro crea solo Temporero y vuelve a
comprobar disponibilidad; la confirmación/alta usa la transacción nativa prevista.
`clean()` exige coherencia de fechas, estado y reserva. No hay índice TTL ni
unicidad de RUT/pending declarados: no inventar eliminación automática ni una
restricción de «una invitación pendiente por RUT».

## 4. Tarifas y entregas

### `administracion_tarifa` — Tarifa

| Campo | Tipo | Obligatorio | Default explícito / regla |
|---|---|---|---|
| `id` | A, PK | Sí, automático | Contador; perfiles históricos de metadatos `int` y `long` admitidos por 0020. |
| `nombre` | S(100) | Sí | —; no único. |
| `tipo_unidad` | S(20) | Sí | `kilo`; opciones `kilo`, `tarro`, `capacho`, `bandeja`, `caja`, `bin`. |
| `precio` | I | Sí | —; el campo no declara `MinValueValidator`; el servicio automático sí valida su rango. |
| `activa` | B | Sí | `True`. |
| `clave_automatica` | S(100) | No, NULL o vacío | —; no editable. El servicio normaliza manuales sin clave a `None`. |

Desde 0020, las nuevas automáticas usan exclusivamente el servicio:
`v1:h{huerto_id}:u{KG|CAPACHO|CAJA|BIN}:p{precio_entero}:a0`.
La identidad combina huerto, unidad, precio normalizado y `activa=False`.
Precios equivalentes como `15000` y `15000.00` generan la misma clave; no admite
fracciones, booleanos, no finitos ni precios fuera de 0–2147483647. El huerto de la
clave es un componente lógico: **no existe una FK `Tarifa.huerto`**.

El servicio exige metadatos e índice verificados antes de emitir y usa upsert
protegido por unicidad. Las automáticas con clave son inmutables por sus rutas
de guardado/update/bulk; cambiar el huerto sirve para futuras entregas. Las tarifas
manuales quedan fuera de la clave. 0020 no añade el campo a cada documento antiguo,
no rellena claves, no fusiona tarifas y no modifica importes ni referencias.
`activa=False` por sí solo no demuestra origen automático. El contador puede
tener saltos por concurrencia: no es un conteo de documentos.

### `administracion_registrocosecha` — RegistroCosecha

| Campo | Tipo | Obligatorio | Default explícito / regla |
|---|---|---|---|
| `id` | A, PK | Sí, automático | Contador. |
| `trabajador_id` | Ref(Trabajador.rut), S(12) | Sí | —; `CASCADE` en ORM. |
| `cuartel_id` | Ref(Cuartel.id), A | Sí | —; `CASCADE` en ORM. |
| `tarifa_id` | Ref(Tarifa.id), A | Sí | —; `PROTECT` en ORM. |
| `fecha` | D | Sí, automático | `auto_now_add=True`; el servicio conserva/corrige la fecha de captura local. |
| `cantidad` | F | Sí | —; el servicio exige valor positivo y finito. |
| `entrega_uuid` | U, único | Sí, automático | `uuid.uuid4`; el reintento conserva el UUID recibido; no editable. |
| `registrada_en` | DT | No, NULL | —; al añadir, `save()` usa `timezone.now()` si falta. No editable. |
| `unidad_aplicada` | S(20) | No, NULL | —; opciones de Huerto; snapshot histórico. |
| `tarifa_aplicada` | I | No, NULL | —; `MinValueValidator(0)`; snapshot histórico. |
| `jornada_cuadrilla_id` | Ref(JornadaCuadrilla.id), U | No, NULL | —; `PROTECT` en ORM; no editable. |

El `save()` solo copia unidad/tarifa actuales cuando añade una entrega nueva sin
esos datos. No recalcula registros existentes. Las migraciones no inventan precios
o unidades antiguos desconocidos: NULL sigue significando información faltante.
La tarifa referenciada y la instantánea aplicada son conceptos relacionados pero
distintos. Cambiar la tarifa vigente no cambia el pasado.

`entrega_uuid` identifica **una entrega**, no el trabajador ni su QR. El servicio
resuelve el UUID al reintentar y rechaza una carga incompatible. El endpoint offline
comprueba además firma, propietario, alcance, fecha y exactamente 1 CAPACHO; esto
no limita todas las modalidades de registro online a 1. Véase §8 para la evidencia
de una sincronización real de ensayo, no una garantía de carga/concurrencia global.

## 5. Cuadrillas, jornadas, producción y extensiones

### `administracion_cuadrilla` — Cuadrilla

| Campo | Tipo | Obligatorio | Default explícito / regla |
|---|---|---|---|
| `id` | U, PK | Sí, automático | `uuid.uuid4`; no editable. |
| `nombre` | S(100) | Sí | —. |
| `modalidad_pago` | S(20) | Sí | `COLECTIVO_BIN`; también `INDIVIDUAL`. No confundir con defaults de formularios. |
| `cuartel_id` | Ref(Cuartel.id), A | Sí | —; `PROTECT` en ORM. |
| `planillera_id` | Ref(User.id), A | Sí | —; `PROTECT` en ORM. |

`clean()` exige huerto BIN para modalidad colectiva y Planillera activa válida.
La supervisión del jefe se guarda aparte, no en un campo `jefe_id` de Cuadrilla.

### `administracion_miembrocuadrilla` — MiembroCuadrilla

| Campo | Tipo | Obligatorio | Default explícito / regla |
|---|---|---|---|
| `trabajador_id` | Ref(Trabajador.rut), S(12), PK y 1:1 | Sí | —; `CASCADE` en ORM. Sin `id` propio. |
| `cuadrilla_id` | Ref(Cuadrilla.id), U | Sí | —; `PROTECT` en ORM. |

Una membresía actual por trabajador. `clean()` exige trabajador activo de cosecha
y el mismo cuartel de la cuadrilla. No hay columna `activo` en MiembroCuadrilla:
la actividad se consulta en la cuenta. Las entregas conservan sus jornadas
históricas aunque cambie la asignación actual.

### `administracion_asignacionjefecuadrilla` — AsignacionJefeCuadrilla, 0017

| Campo | Tipo | Obligatorio | Default explícito / regla |
|---|---|---|---|
| `cuadrilla_id` | Ref(Cuadrilla.id), U, PK y 1:1 | Sí | —; `CASCADE` en ORM. Sin `id` propio. |
| `jefe_id` | Ref(User.id), A | Sí | —; `CASCADE` en ORM. |

Como máximo un jefe actual por cuadrilla en este modelo; un jefe puede supervisar
varias. `clean()` valida cargo/estado. Eliminar una asignación no elimina su cuadrilla.

### `administracion_jornadacuadrilla` — JornadaCuadrilla

| Campo | Tipo | Obligatorio | Default explícito / regla |
|---|---|---|---|
| `id` | U, PK | Sí | —; el servicio calcula `uuid.uuid5(cuadrilla.id, fecha.isoformat())`. No editable. |
| `cuadrilla_id` | Ref(Cuadrilla.id), U | Sí | —; `PROTECT` en ORM. |
| `fecha` | D | Sí | —. |
| `modalidad_pago` | S(20) | Sí | `COLECTIVO_BIN`; también `INDIVIDUAL`; snapshot no editable. |
| `cerrada_en` | DT | No, NULL | —; no editable. |
| `cerrada_por_id` | Ref(User.id), A | No, NULL | —; `PROTECT` en ORM. |
| `bloqueo` | U | No, NULL | —; `blank=False`, no editable; reserva de operaciones/cierre. |

La clave determinista evita jornadas repetidas en la ruta del servicio. **No hay
`UniqueConstraint(cuadrilla, fecha)` declarado**: no atribuir esa garantía a un
índice compuesto inexistente en el modelo. El cierre y la reserva se validan en
servicios; no hay una CHECK MongoDB declarada entre los dos campos de cierre.

### `administracion_bincuadrilla` — BinCuadrilla

| Campo | Tipo | Obligatorio | Default explícito / regla |
|---|---|---|---|
| `id` | U, PK | Sí, automático | `uuid.uuid4`; el servicio admite el UUID de operación; no editable. |
| `jornada_id` | Ref(JornadaCuadrilla.id), U | Sí | —; `PROTECT` en ORM. |
| `planillera_id` | Ref(User.id), A | Sí | —; `PROTECT` en ORM. |
| `registrada_en` | DT | Sí, automático | `timezone.now`; no editable. |
| `tarifa_aplicada` | P | Sí | —; **descriptor `long` de Djongo 1.3.7**, no `int`. |

El bin representa producción de la jornada. Los aportes individuales vinculados
no ganan de nuevo como entregas individuales. El reparto utiliza participantes,
tarifas y modalidad históricos según el servicio; no atribuye a cada trabajador
el importe completo del bin. Los bines estadísticos no duplican ganancias de una
jornada individual. Provisional/confirmado describe el cálculo/cierre, **no pago**.

### `administracion_trazabilidadcosecha` — TrazabilidadCosecha, 0016

| Campo | Tipo | Obligatorio | Default explícito / regla |
|---|---|---|---|
| `entrega_uuid` | U, PK | Sí | —; mismo identificador lógico que RegistroCosecha; no es FK declarada. |
| `recibida_en` | DT | Sí | —; no editable. |
| `planillera_identificador` | L | Sí | —; identificador histórico numérico, no FK. |
| `ubicacion_historica` | Texto | Sí | —; JSON serializado por el servicio, no documento BSON embebido tipado. |
| `estado` | S(20) | Sí | `CONFIRMADO`; el servicio también usa `RECIBIDO`. Sin `choices` en el modelo. |

Es una extensión con bandera propia. La falta de fila antigua no autoriza a
inventar trazabilidad. No equivale a una auditoría completa de todas las gestiones.

### `administracion_reportejornada` — ReporteJornada, 0018

| Campo | Tipo | Obligatorio | Default explícito / regla |
|---|---|---|---|
| `jornada_id` | Ref(JornadaCuadrilla.id), U, PK y 1:1 | Sí | —; `PROTECT` ORM; `db_constraint=False`; no editable. |
| `responsable_id` | Ref(User.id), A | Sí | —; `PROTECT` ORM; `db_constraint=False`, `db_index=False`; no editable. |
| `creada_en` | DT | Sí, automático | `timezone.now`; no editable. |
| `version` | PS | Sí | `1`; versión del reporte, no editable. |
| `estado` | S(16) | Sí | `PREPARADO`; también `CONFIRMADO`; no editable. |
| `instantanea` | Texto | Sí | —; instantánea JSON serializada por el servicio, no editable. |
| `huella` | S(64) | Sí | —; huella del contenido; no única por modelo, no editable. |

Como máximo un reporte por jornada por su PK. La existencia del modelo/colección
no activa PDF. Su habilitación y validación son independientes del esquema.

## 6. Particularidades de Djongo y legado

### `_id`, claves del modelo y contadores

- MongoDB añade `_id` (habitualmente ObjectId si no se suministra), con su índice
  `_id_`. No sustituye a `id`, `rut` o `usuario_id` del ORM. No se declara aquí un
  tipo fijo obligatorio para todo `_id` histórico.
- Django 3.1 instalado añade `AutoField` a modelos sin PK explícita. Las primeras
  migraciones crearon `BigAutoField` y 0004 declaró `AutoField`: no deducir que
  aquello convirtió todos los descriptores/documentos BSON antiguos.
  Aunque settings declara `DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'`,
  el `Options._prepare` instalado de Django 3.1 usa `AutoField` para la PK implícita;
  no interpretar esa opción como una migración de tipos ya realizada.
- Djongo mantiene `__schema__.fields.<campo>.type_code` y, cuando corresponde,
  `auto.field_names` / `auto.seq`. Son metadatos del adaptador, **no un validator
  `$jsonSchema` del servidor**. Su contador no es el número de documentos.
- El índice llamado `__primary_key__` no prueba qué campo indexa: debe leerse
  `key`. La clave del modelo puede haber evolucionado y su nombre seguir igual.

En Trabajador, 0005 retiró `id` del estado Django y estableció `rut` como PK. La
revisión histórica del entorno habitual detectó el antiguo descriptor/índice y
contador; la corrección aplicada fue comunicada como verificada: añadir descriptores
de `rut`/`usuario_id`, retirar solo la descripción de `id`, sustituir el antiguo
índice único sobre `{id:1}` por `trabajador_id_legado_unico_sparse`
(`unique:true, sparse:true`) y conservar documentos, `id` existentes y contador.
Es un antecedente comunicado, no una nueva inspección realizada para este documento.
Este documento no adjunta un informe final exportable que inventaríe todo ese estado.

El código instalado de Djongo `InsertQuery.execute` incrementa `auto.seq` y añade
los campos de `auto.field_names` incluso antes de recorrer los campos enviados.
Por tanto, conservar el contador legado puede seguir generando un `id` en altas
ORM aunque el modelo ya no lo tenga. Una inserción directa PyMongo no hace eso
automáticamente. No extrapolar un fallo de inserción directa al autorregistro.

Un índice sparse omite campos **ausentes**, no todos los valores NULL: ausente,
NULL y valor tipado son estados distintos. No retirar contadores/campos/índices
históricos ni reinterpretarlos como corrupción solo por discrepar del modelo.

### UUID y fechas

Djongo tiene `has_native_uuid_field=True`, pero describe UUID como `string`.
No es evidencia de que el documento guarde texto. La inspección anterior de
ensayo informó BSON `binData` en referencias a cuadrilla/jornada y NULL en
`RegistroCosecha.jornada_cuadrilla_id`; esto puede ser compatible con los modelos.
La migración 0011 contiene una comprobación histórica de texto hexadecimal; 0014
explica el uso de UUID nativo. No normalizar datos existentes basándose solo en
comentarios antiguos. La reserva de invitaciones también usa hex en su ruta
PyMongo; verificar cada campo y ruta, no asumir una representación uniforme.

El lector offline contempla UUID BSON subtipos 3/4 y texto hex/con guiones para
no producir un falso cero. Eso no establece que todas las variantes existan en
la principal ni valida formatos arbitrarios. El inventario físico completo de
subtipos/representaciones sigue pendiente. `_id` no es `entrega_uuid` ni `qr_uuid`.

Con `USE_TZ`, los instantes BSON son UTC (precisión de milisegundos) y la aplicación
interpreta el día en **America/Santiago**, sin un desfase fijo durante todo el año.
Historial usa fecha de jornada para aportes; si no, `registrada_en` local; para
registros antiguos sin hora, `fecha`. No reconstruir horas desconocidas, sumar
unidades incompatibles ni convertir importes históricos desconocidos en cero.

## 7. Índices y restricciones: contrato frente a verificación

| Colección / campo | Declarado o exigido por código | Evidencia MongoDB disponible / límite |
|---|---|---|
| Todas, `_id` | Índice MongoDB `_id_`, independiente de la PK del ORM. | Propiedad del servidor; no se inventarió ahora cada colección remota. |
| Predio, Huerto, Cuartel, Tarifa, RegistroCosecha: `id` | PK numérica única del ORM. | Tipos/metadatos históricos pueden ser `int`/`long`; inventario remoto completo pendiente. |
| Trabajador: `rut`, `usuario_id`, `qr_uuid` | PK, OneToOne y UUID único. 0014 exige QR único completo; nombre previsto `trabajador_qr_uuid_unico`. | Antecedente de reparación legado, no inventario nuevo. El ensayo offline revisa sus claves/índices; no verifica la principal. |
| Trabajador: `id` legado | Fuera del modelo; índice histórico sparse descrito en §6. | Corrección comunicada como aplicada/verificada; definición y vigencia remotas actuales no releídas. |
| RegistroCosecha: `entrega_uuid` | 0011: `{entrega_uuid:1}`, `unique:true`, sin sparse ni filtro parcial; nombre previsto `registrocosecha_entrega_uuid_uniq`. | **Verificado en el ensayo Atlas del recorrido guardado** por el lector; 0→1→1 para U. No auditoría global ni lectura de principal. |
| RegistroCosecha: `jornada_cuadrilla_id` | FK declara `db_index=True` por defecto. Procedimiento correctivo exige `registrocosecha_jornada_cuadrilla_idx`, no único, no sparse, sin filtro parcial. | Procedimiento (`PROCEDIMIENTO_PRODUCCION.md`, referencia local no incluida) y [verificador](../verificar_integracion_0016.py); no equivalen a inventario actual. |
| Tarifa: `clave_automatica` | Modelo: UniqueConstraint no NULL. 0020 Mongo: `{clave_automatica:1}`, nombre `tarifa_auto_clave_unica`, `unique:true`, `partialFilterExpression:{clave_automatica:{$type:'string'}}`, collation `simple`, **sin sparse**. | Definición exacta en 0020; aplicación habitual comunicada como verificada. Preparación de ensayo incluye esa estructura. No se hizo consulta física nueva aquí. |
| Cuadrilla, JornadaCuadrilla, BinCuadrilla: `id` | PK UUID única. No índice único compuesto `(cuadrilla_id,fecha)` en Jornada. | Declaración de modelos/migraciones y controles del ensayo; no inventario remoto universal. |
| MiembroCuadrilla: `trabajador_id`; AsignacionJefeCuadrilla: `cuadrilla_id` | PK/OneToOne única completa. | Declaradas en 0015/0017; no confirmar todos los índices de principal por inferencia. |
| TrazabilidadCosecha: `entrega_uuid` | PK única, misma identidad lógica de entrega. | 0016 y servicio la exigen si se habilita; no prueba de que esté activa ni completa. |
| ReporteJornada: `jornada_id` | PK/OneToOne única. `responsable_id` no pide índice. | 0018 declarada; descriptor de Bin tarifa `long` documentado en [REPORTES_0018](REPORTES_0018.md). |
| InvitacionTrabajador: `id`, `codigo_hash` | Dos índices únicos completos, sin sparse ni parcial; emisor sin índice pedido. | El servicio los comprueba; revisión histórica de 0019 descrita en integridad (`REVISION_INTEGRIDAD_0019.md`, referencia local no incluida). No se relee ahora. |
| DatosCuenta: `usuario_id` | PK/OneToOne única completa, sin contador `id` propio. | Informe de aplicación habitual de 0021: colección vacía, cinco campos e índice único completo verificados entonces. Ver §8. |
| Otras FK | Django solicita índice por defecto, salvo `db_index=False` explícito. | **Declarado**, no promesa de que Djongo haya dejado cada índice correcto. Comprobar `key`, unique/sparse/parcial y opciones, no solo nombres. |

La restricción SQL «clave no NULL» y el filtro Mongo «tipo string» de Tarifa no
son idénticos frente a valores mal tipados. El servicio limita la escritura a
claves válidas. En Mongo, campo ausente o NULL legado queda fuera del índice
parcial; `''` sí es string y participa en unicidad. 0020 preserva los demás
descriptores exactamente, incluidos `id:long`, los índices anteriores y `auto.seq`.

Los `ForeignKey`, `OneToOne`, `CASCADE`, `SET_NULL` y `PROTECT` expresan relaciones
y comportamiento del ORM/servicio. MongoDB no proporciona integridad referencial
entre estas colecciones por esos nombres. Un escritor que use PyMongo directamente
puede saltarse validaciones. No se encontró una declaración de validator de
colección que imponga todos los campos, rangos, choices o relaciones de este
diccionario; los validadores físicos existentes **no se inspeccionaron** aquí.

## 8. Qué se comprobó y en qué entorno

| Fuente / estado | Qué demuestra | Qué no demuestra |
|---|---|---|
| Lectura actual de modelos, migraciones y backend instalado | Contrato lógico, defaults explícitos, filtros/índices solicitados y diferencias de rutas. | Esquema físico actual de Atlas o pruebas recién ejecutadas. |
| Informe integración 0021 (`superpowers/plans/2026-12-06-integracion-mejora-general-0021.md`, referencia local no incluida), 6/12, `agrokodit_db`, MongoDB 8.0.39-patch-a3d00565977 / Django 3.1.12 / Djongo 1.3.7 / PyMongo 3.11.4 | Registra aplicación exclusiva de 0021, colección vacía, cinco campos, PK `usuario_id` única y conservación de estructuras/documentos anteriores. | Contenido/índices actuales de todas las colecciones ni escritura de contactos reales. No se repitió aquí. |
| 0018/0019 y 0020, antecedentes de aplicación comunicados y verificadores/documentos citados | Versiones previstas, reparación de expectativa `long`, perfiles de metadatos admitidos y controles definidos. | Un resultado automático actual de todos sus verificadores. No convertir un archivo de código de verificación en evidencia de ejecución. |
| [Recorrido offline nuevo](FICHA_ENSAYO_OFFLINE_ATLAS.md) y `evidencias/ensayo-offline-persistente-2026-12-06/resultado.json`, **agrokodit_ensayo**, Edge, aplicación habitual bajo lanzador aislado | Lecturas del usuario para el mismo UUID U: **0 antes, 1 tras sincronizar, 1 tras repetir el fetch**; índice único presente y huella idéntica. Primer envío 200/creado true; reintento HTTP 200. | JSON del reintento no visible: no afirmar observado `creado:false` ni su acuse. No prueba principal, todos los datos, concurrencia/carga o reinicio de servidor en Atlas. Versión remota exacta de esa captura no quedó en el resultado agregado. |
| Ensayo aislado del arranque persistente, documentado en plan (`superpowers/plans/2026-12-06-arranque-ensayo-persistente.md`, referencia local no incluida) | Evidencia guardada: 20 pruebas, DPAPI Windows y dos procesos Django/SQLite, firma preservada, CSRF, rechazo de firma alterada y 0→1→1 ficticio. | Recuperación de la clave anterior ni verificación Atlas. No se ejecutaron otra vez para esta documentación. |

Las evidencias bajo `evidencias/` y `docs/superpowers/` están excluidas de la entrega
Git según la configuración actual. Compartir solo copias saneadas expresamente;
no incluir respaldos con firmas, sesiones, claves, identificadores personales o
documentos completos. El resultado agregado no contiene UUID ni firma.

## 9. Colecciones de soporte Django/Djongo

Contrato de los modelos instalados, **no auditoría de sus índices remotos**.
`A` y los límites/blank/default conservan el significado explicado en §1.

### `auth_user`

| Campo | Tipo | Obligatorio | Default / restricción declarada |
|---|---|---|---|
| `id` | A, PK | Sí, automático | Contador. |
| `username` | S(150) | Sí | —; único; el registro laboral suele usar RUT normalizado. |
| `password` | S(128) | Sí | —; hash codificado de Django, nunca contraseña en claro. |
| `first_name`, `last_name` | S(150), cada uno | No, vacío | —; sin default explícito del campo. |
| `email` | EmailField(254), string | No, vacío | —; **no único ni verificado** por el modelo. |
| `is_staff`, `is_superuser` | B, cada uno | Sí | `False`. |
| `is_active` | B | Sí | `True`. |
| `last_login` | DT | No, NULL | —. |
| `date_joined` | DT | Sí, automático | `timezone.now`. |

`groups` y `user_permissions` son ManyToMany opcionales, almacenados en
colecciones puente, no arrays nuevos inventados en `auth_user`. El rol de negocio
Administrador usa cuenta autenticada/activa y grupo **Administrador AgroKODIT**;
`is_staff`, `is_superuser` o `cargo` no lo conceden por sí solos. El Django Admin
incorporado conserva sus reglas. Ver [permisos](../administracion/permisos.py).

### Grupos, permisos y colecciones puente

| Colección | Campos y tipos | Obligatoriedad/defaults y restricciones del código |
|---|---|---|
| `auth_group` | `id:A`; `name:S(150)` | Ambos requeridos; id automático; name único, sin default explícito. |
| `auth_permission` | `id:A`; `name:S(255)`; `content_type_id:Ref(ContentType.id),A`; `codename:S(100)` | Todos requeridos, id automático; sin otros defaults. FK CASCADE; único compuesto `(content_type_id,codename)`. |
| `auth_user_groups` | `id:A`; `user_id:Ref(User.id),A`; `group_id:Ref(Group.id),A` | Requeridos, id automático; relaciones CASCADE; único compuesto `(user_id,group_id)` por el modelo through de Django. |
| `auth_user_user_permissions` | `id:A`; `user_id:Ref(User.id),A`; `permission_id:Ref(Permission.id),A` | Requeridos, id automático; relaciones CASCADE; único compuesto `(user_id,permission_id)` declarado. |
| `auth_group_permissions` | `id:A`; `group_id:Ref(Group.id),A`; `permission_id:Ref(Permission.id),A` | Requeridos, id automático; relaciones CASCADE; único compuesto `(group_id,permission_id)` declarado. |
| `django_content_type` | `id:A`; `app_label:S(100)`; `model:S(100)` | Requeridos, id automático; sin otros defaults; único compuesto `(app_label,model)`. |

Esas unicidades/FK e índices automáticos son contratos Django. La aplicación usa
las pertenencias para autorizar, pero esta revisión no inventaría todos los roles,
grupos, permisos efectivos o índices físicos de las bases.

### Sesiones, bitácoras y metadatos

| Colección | Campos y tipos | Obligatoriedad/defaults y alcance |
|---|---|---|
| `django_session` | `session_key:S(40),PK`; `session_data:Texto`; `expire_date:DT` | Requeridos, sin defaults explícitos; índice declarado en expire_date. El campo de sesión no es una FK a User; no exponer ni documentar valores de sesiones. |
| `django_migrations` | `id:A`; `app:S(255)`; `name:S(255)`; `applied:DT` | Requeridos; id automático, applied=`timezone.now`; sin otros defaults. El recorder no declara aquí unicidad compuesta `(app,name)`. Su existencia no sustituye comprobar estructura; no inventar historial en ensayo. |
| `django_admin_log` | `id:A`; `action_time:DT`; `user_id:Ref(User.id),A`; `content_type_id:Ref(ContentType.id),A`; `object_id:Texto`; `object_repr:S(200)`; `action_flag:PS`; `change_message:Texto` | id automático; action_time=`timezone.now`; content_type_id y object_id admiten NULL/vacío; change_message admite vacío; resto requerido, sin otros defaults. User CASCADE, ContentType SET_NULL; flags 1/2/3 (alta/cambio/baja). object_id es referencia textual genérica, no FK. **No asumir que cubre las vistas propias.** |
| `__schema__` | `_id`; `name:string`; `fields:object` con descriptores `{type_code:...}`; `auto:object` opcional con `field_names:array<string>` y `seq:entero` | No modelo Django ni defaults de negocio. El backend crea índice único en name e índice no único en auto. No todas las colecciones tienen auto; pueden conservarse entradas históricas. No se auditó ahora la estructura física completa. |

No hay modelos propios persistentes de «asistencia», «pago realizado», resúmenes
de Historial, calendario o barras. Son funciones/consultas o alcances distintos;
no añadirles colecciones al diagrama ni interpretar un día sin cosechas como ausencia.
Los pendientes offline residen en IndexedDB, separados por cuenta y perfil/origen;
no son una colección MongoDB. Solo la sincronización confirmada crea la entrega.

## 10. Relaciones principales

Cardinalidades lógicas del modelo; las líneas punteadas son vínculos de aplicación
sin ForeignKey. Se omiten algunas referencias secundarias a User para legibilidad;
sus campos/destinos y reglas de borrado están completos en las tablas anteriores.

```mermaid
erDiagram
    User ||--o| Trabajador : "usuario_id"
    User ||--o| DatosCuenta : "usuario_id PK"
    User ||--o{ InvitacionTrabajador : "emisor_id"
    Predio ||--o{ Huerto : "predio_id"
    Huerto ||--o{ Cuartel : "huerto_id"
    Cuartel o|--o{ Trabajador : "cuartel_asignado_id"
    Cuartel ||--o{ Cuadrilla : "cuartel_id"
    User ||--o{ Cuadrilla : "planillera_id"
    Trabajador ||--o| MiembroCuadrilla : "trabajador_id PK"
    Cuadrilla ||--o{ MiembroCuadrilla : "cuadrilla_id"
    Cuadrilla ||--o| AsignacionJefeCuadrilla : "cuadrilla_id PK"
    User ||--o{ AsignacionJefeCuadrilla : "jefe_id"
    Cuadrilla ||--o{ JornadaCuadrilla : "cuadrilla_id"
    JornadaCuadrilla ||--o{ BinCuadrilla : "jornada_id"
    JornadaCuadrilla ||--o| ReporteJornada : "jornada_id PK"
    JornadaCuadrilla o|--o{ RegistroCosecha : "jornada_cuadrilla_id"
    Trabajador ||--o{ RegistroCosecha : "trabajador_id"
    Cuartel ||--o{ RegistroCosecha : "cuartel_id"
    Tarifa ||--o{ RegistroCosecha : "tarifa_id"
    RegistroCosecha ||..o| TrazabilidadCosecha : "entrega_uuid logico"
```

## 11. Discrepancias y pendientes expresos

1. **Contrato versus físico:** no se inspeccionaron ahora documentos, índices,
   validadores, metadatos ni historial remoto. La presencia de migraciones en el
   repositorio no demuestra su aplicación; en ensayo se prepararon estructuras
   específicas sin inventar filas de `django_migrations`.
2. **Legado:** descriptores numéricos int/long, `id` legado de Trabajador, campos
   antiguos ausentes/NULL y UUID texto/binario requieren distinguirse por colección
   y ruta. No reparar ni reconstruir `__schema__` desde el modelo a ciegas.
3. **Integridad histórica posterior a 0019:** informe existente (`REVISION_INTEGRIDAD_0019.md`, referencia local no incluida)
   registra cambios de una cuadrilla, dos cuentas y una membresía cuyo origen no
   quedó explicado. No se alteraron esas diferencias ni su referencia histórica;
   no deducir daño o legitimidad solo de un cambio de huella.
4. **Evidencia offline:** unicidad/documento invariable de un recorrido de ensayo
   comprobados; JSON del reintento no observado. La entrega anterior con clave
   efímera sigue conservada, no validada ni importada. No generalizar al historial
   de todas las entregas o a producción.
5. **Permisos, cierre y carga:** la estructura no certifica el comportamiento de
   todos los casos. Su matriz de resultados/evidencias y la definición de «carga»
   siguen en revisión de entrega (`REVISION_PENDIENTES_ENTREGA.md`, referencia local no incluida).

Verificación de esta consolidación: lectura de fuentes y evidencia guardada,
inventario estático de modelos/campos, comprobación de enlaces locales y revisión
del diff. No se ejecutó ninguna suite ni se validó un estado remoto nuevo.
