# Creaciones: doble envío, confirmaciones y límites

Revisión del 28 de noviembre de 2026. Todos los ensayos usan datos ficticios.
No se conectó el ensayo a Atlas, no se ejecutaron migraciones y no se cambiaron
modelos, permisos, configuración habitual ni índices existentes.

## Inventario y alcance comprobado

| Flujo existente | Transporte y protección visual | Protección del servidor y evidencia | Límite |
|---|---|---|---|
| Alta tradicional de trabajador y cuenta, Administrador/RR. HH. | POST y redirección; componente compartido, spinner y bloqueo por formulario. | RUT/username únicos existentes. MongoDB real: dos solicitudes dejan una cuenta y un trabajador; el alta usa ahora una transacción real con su contador. Un fallo intermedio revierte todo y permite reintentar. | Repetir el RUT devuelve un error controlado para revisar/reactivar; no crea otra identidad ni simula otra creación exitosa. Cuentas incompletas antiguas no se reparan automáticamente. |
| Autorregistro por invitación | POST; mismo componente, conservando retirada del secreto de la URL y limpieza de contraseña/código. | Servicio anterior de reserva y consumo atómicos, índices de cuenta e invitación. MongoDB real: una solicitud gana, la otra se rechaza; fallo intermedio revierte cuenta y reserva y permite reintentar. | Requiere los interruptores y la privacidad existentes; no se habilitaron en el servidor habitual. |
| Predio | POST y redirección; componente y confirmación al llegar al listado. Error 400 reabre el modal con los datos. | Validaciones y PK únicas de documentos distintos. MongoDB real reproduce dos creaciones ante dos solicitudes de contenido igual. | **Sin idempotencia de operación en servidor.** La interfaz evita el doble envío común, pero no garantiza deduplicación entre procesos ni peticiones directas. |
| Huerto | Igual al predio; conserva nombre y referencia válida al corregir. | Referencias y valores validados; mismo resultado de dos documentos en el ensayo concurrente directo. | Mismo límite estructural. No imponer unicidad de nombre. |
| Cuartel | Igual al predio; conserva nombre, huerto y hectáreas ante errores. | Validación de referencias/hectáreas; mismo límite comprobado en MongoDB real. | Mismo límite estructural. |
| Cuadrilla nueva | POST; componente. Campo oculto `operacion_uuid`, conservado en errores y reintentos, se utiliza como la PK UUID existente. | Una misma clave no crea dos grupos ni sobrescribe uno anterior. Transacción PyMongo para grupo, integrantes y jefe. MongoDB real: concurrencia, rollback, reintento y dos grupos compitiendo por un integrante; no queda grupo huérfano. | Clientes antiguos sin `operacion_uuid` conservan la generación anterior y **no identifican el reintento**. La edición AJAX sigue siendo un flujo distinto; no se afirma que sus escrituras antiguas tengan rollback MongoDB completo. |
| Emitir invitación | POST; componente con «Generando…», código solo en primera respuesta. | `operacion_uuid` usa la PK UUID existente. Dos solicitudes con la misma clave producen una invitación; el segundo intento no revela otro código. Hash del código también único. Comprobado con MongoDB real. | Peticiones antiguas sin clave generan otra operación. Dos claves distintas para un mismo RUT pueden emitir invitaciones distintas, como antes; no se inventó una regla de una única invitación pendiente por persona. |
| Entrega individual o aporte colectivo, QR/manual online | AJAX o POST de respaldo; conserva el controlador especializado, bloqueo breve y mensajes existentes. | UUID único, comparación de trabajador/cantidad y cooldown de 60 s independiente. MongoDB real comprueba que el UUID repetido no duplica la cosecha y que el reintento devuelve el registro. Regresiones de modalidades y QR en Django y navegador aislado. | No deduplicar por cantidad o parecido: otra entrega legítima utiliza otra clave y debe cumplir el intervalo. |
| Entrega sin conexión y sincronización | IndexedDB y AJAX; continúa su interfaz especializada. | No se cambió la cola, los UUID, el acuse ni la eliminación solo tras confirmar. El estado local no se presenta como confirmado en servidor. | Pruebas de navegador aislado; no equivalen a validación nueva en Android físico ni a escrituras en Atlas. |
| Bin completado por cuadrilla | POST con dos acciones; componente compartido conserva `accion` y `entrega_uuid`. | PK UUID de bin, jornada determinista y bloqueo existente. MongoDB real comprueba reintentos, carrera inicial de jornada, un bin para una clave y un segundo bin para una clave distinta. | Cierre es otra acción y mantiene su confirmación; una respuesta incierta no autoriza cambiar a cierre automáticamente. |
| Tarifa de huerto | Actualización de configuración; no es una creación nueva y no recibe el componente. | Mantiene validaciones e historial. | No se cambian cálculos. |
| Tarifa automática de cosecha | Creación interna con `get_or_create`, sin formulario de usuario. | Carrera real sincronizada: dos trabajadores y dos UUID legítimos crean dos tarifas equivalentes; cada entrega conserva su tarifa de $15.000. | **No hay índice único para su clave natural.** Se reprodujo la duplicación del catálogo, sin duplicar una misma entrega. Requiere una garantía estructural pendiente. |
| Jornada, integrantes y asignación de jefe | Creaciones internas de los servicios. | Jornada con UUID determinista; integrantes con clave de trabajador y jefe con clave de cuadrilla. Nuevas cuadrillas verificadas transaccionalmente en MongoDB real. Asignación inicial de RR. HH. conserva su servicio separado. | No se amplían roles ni se crean operaciones de asistencia. |
| Trazabilidad y ReporteJornada/PDF | Creaciones internas, no botones de alta independientes. | Conservan sus claves por entrega/jornada y las regresiones Django existentes. | No se activaron reportes. No se declara un nuevo ensayo MongoDB completo del PDF o de todos los fallos de trazabilidad en esta tarea. |
| Django Admin: cuentas, grupos y altas geográficas disponibles | Formularios nativos del framework; fuera del componente de las pantallas AgroKODIT. | Unicidad definida por Django para username/grupo; el historial agrícola registrado como solo consulta permanece así. | **La nueva UX no se aplica a Django Admin.** Su revisión completa de dobles envíos queda pendiente; no se modificaron sus permisos. |

## Qué se corrigió y por qué

1. El alta tradicional de personal podía recibir dos POST: el segundo chocaba con
   la identidad ya creada. Ahora la interfaz bloquea por formulario y el servicio
   mantiene el límite por RUT/username. En MongoDB se sustituyó el supuesto de
   rollback de Djongo por una sesión/transacción PyMongo para cuenta, trabajador,
   activación y contador. Se reutilizan comprobación y serialización seguras existentes.
2. Cuadrillas e invitaciones reutilizan sus PK UUID para distinguir el mismo envío
   de una creación nueva, sin campos nuevos de modelo ni índices nuevos.
3. Djongo 1.3.7 puede envolver una colisión MongoDB `11000` como `DatabaseError`.
   `errores_mongo.es_duplicado` examina la causa y rechaza errores mixtos o de
   write concern. No se convierte cualquier error de base en éxito.
4. Se reprodujo esa carrera al crear la jornada de un bin. Solo ante una colisión
   comprobada se vuelve a consultar la clave determinista y sus relaciones. Bines
   y cosechas conservan la comprobación de carga/autoría de su reintento.

## Componente visual

`envios_creacion.js` actúa únicamente sobre formularios marcados
`data-envio-creacion="tradicional"`. No intercepta filtros, búsquedas, login,
ediciones AJAX, escáner ni sincronización.

- Espera a las validaciones existentes; doble clic, tacto y Enter comparten el
  evento `submit`. Bloquea ese formulario, no todos los formularios de la página.
- Desactiva solo botones de envío. Conserva el botón elegido en un campo oculto
  cuando `name/value` es necesario; no desactiva campos ni cambia el UUID.
- Muestra spinner/estado accesible y respeta movimiento reducido y temas.
- El componente nunca muestra «Creado». Los mensajes de éxito salen del servidor
  después del guardado; la redirección no tiene retraso artificial.
- Los errores de validación muestran el formulario y sus valores. Las contraseñas
  continúan sin volver a imprimirse por seguridad.
- Tras 20 segundos sin navegación confirmada libera controles y muestra un
  resultado **incierto**. No reenvía automáticamente. En altas sin clave de
  operación pide revisar el listado antes de volver a enviar.
- En bines, cuadrillas nuevas e invitaciones se permite el reintento explícito
  solo con el mismo UUID y la misma acción, mediante `data-reintento-seguro`.
- Atrás restaura controles. `history.state` guarda únicamente una marca de envío,
  identidad de pantalla/cuenta y los UUID existentes; sin copiar los campos
  rellenados, contraseñas, RUT ni códigos. Así se conserva la clave incluso si el navegador
  reconstruye el formulario en vez de recuperar su DOM.
- Un corte de red en un POST tradicional puede mostrar la página de error del
  navegador. Al volver con Atrás se muestra la advertencia y se evita repetir
  ciegamente. No se añadió una navegación AJAX general para ocultar ese comportamiento.

La PWA incluye este recurso público y la versión del script de bines en su caché
v26. No se borran cachés anteriores ni IndexedDB, ni se cambia su versión.

## Propuesta pendiente para ubicaciones y catálogo

No deduplicar por nombre, ubicación ni cantidades. Para garantizar reintentos de
predios/huertos/cuarteles hace falta una identidad persistente de operación con
unicidad, vinculada al emisor y a la carga validada, creada en la misma transacción
que el documento final. Puede ser un campo con índice único o una colección de
operaciones; requiere diseño y migración autorizados. No se implementó ninguna.

Para las tarifas automáticas hay que definir/verificar su clave natural antes de
imponer una restricción única. No se crearon índices ni se corrigieron filas existentes.

## Archivos de la tarea

| Grupo | Archivos y propósito |
|---|---|
| Componente | `administracion/static/administracion/js/envios_creacion.js` nuevo. |
| Scripts existentes | `js/invitaciones.js`, `js/registro_invitacion.js` y `js/cuadrillas.js`: retirar bloqueos duplicados conservando secretos, resumen y navegación. |
| Persistencia | `personal.py`, `persistencia_cuadrilla.py` nuevo: transacciones reales; `errores_mongo.py` nuevo: clasificación estricta. |
| Servicios/formularios | `forms.py`, `invitaciones.py`, `invitaciones_views.py`, `servicios_cuadrillas.py`, `services.py`: clave de operación y recuperación de colisiones verificadas. |
| Vistas | `views.py` y `autorregistro_views.py`: confirmaciones y formularios con errores, sin cambiar permisos. |
| Plantillas | `administracion/base.html`, `registration/base_publica.html`; altas de trabajadores, predios, huertos, cuarteles, cuadrillas, invitaciones y autorregistro; `errores_creacion.html` nuevo. `cuadrillas_planillera.html` y `planillera.html` conservan acciones/versiones. |
| Demostración | `herramientas/locales/plantillas_demo/registration/registro_invitacion.html`: mismo componente; no modifica privacidad ni interruptores. |
| PWA | `static/administracion/pwa/service-worker.js`: recurso público versionado, sin datos personales. |
| Pruebas | `administracion/tests/tests_envios_creacion.py` nuevo; `tests_integridad.py` espera formulario 400 en altas inválidas; `administracion/tests_responsivo.js` modo `--solo-envios-creacion`. |
| MongoDB local | `pruebas/ensayo_asignacion_rrhh_mongo.py` conserva su modo previo y añade `--creaciones`; `pruebas/comprobar_creaciones_mongo.py` nuevo con escenarios reales ficticios. |

## Comandos de comprobación aislada

```powershell
.\.venv\Scripts\python.exe -B herramientas/locales/previsualizar_planillera.py --test
node administracion/tests_responsivo.js --solo-envios-creacion
node administracion/tests_responsivo.js --solo-flujo-cosechas
node pruebas/tests_preparacion_pwa.js
# Portable local ya disponible; el ejecutor no acepta host, URI ni base externos:
.\.venv\Scripts\python.exe -B pruebas/ensayo_asignacion_rrhh_mongo.py --creaciones --ejecutar --mongod "$env:TEMP\agrokodit-repro-schema-vlq0pujv\bin\mongod.exe"
```

MongoDB real utiliza un proceso nuevo 8.0.38, puerto aleatorio de localhost y base
ficticia nueva. Antes de escribir se comprueban PID, carpeta y destino; se bloquean
conexiones externas y configuraciones de Atlas. Solo se construyen colecciones e
índices iniciales en esa fixture desechable, sin migraciones. Al terminar se
comprueba que los índices y documentos históricos previos siguen intactos.

Las capturas y resultados de navegador pertenecen a Edge/SQLite aislados; no
certifican experiencia en todos los dispositivos Android ni rendimiento de Atlas.

## Resultados obtenidos

- Suite Django aislada: **506 pruebas correctas**, incluidas nueve nuevas de
  creaciones y las regresiones anteriores de roles, permisos, cosechas y pagos.
- MongoDB real **8.0.38**, Django **3.1.12** y Djongo **1.3.7**, proceso desechable
  de localhost: concurrencia y reintentos de personal, invitaciones, autorregistro,
  cuadrillas, cosechas y bines; fallos intermedios de altas y cuadrillas con
  rollback real. Índices e historial inicial conservados. Los casos geográficos
  y de tarifas **reprodujeron los límites**, no demostraron deduplicación.
- Edge con Django/SQLite local: `--solo-envios-creacion` correcto. Doble envío,
  Enter, validación fallida, datos conservados, confirmación del servidor,
  movimiento reducido, temas, móvil/escritorio, corte real de red del navegador,
  resultado incierto y regreso con Atrás.
- `--solo-flujo-cosechas` correcto: QR, cancelación, cámara, confirmación sin
  recarga, dos trabajadores consecutivos, doble envío, cooldown de 60 segundos,
  offline, reapertura, acuse perdido y reintento con el UUID original. Se corrigió
  una carrera del propio ensayo: ahora retira el QR ficticio antes de cancelar y
  presentar el siguiente; no se modificó el lector de producción.
- `--solo-ui-planillera` y `--solo-arranque-actualizacion` correctos: formularios
  de bines, confirmación de cierre y conservación de pendientes tras actualizar
  y reabrir offline. `pruebas/tests_preparacion_pwa.js` correcto, sin red.

Resultado detallado de la última instancia MongoDB de esta ejecución, fuera del
proyecto: `%TEMP%\agrokodit-asignacion-rrhh-bmbgpyo4\resultado_creaciones.json`.
Los fallos simulados y los datos pertenecen exclusivamente a esa instancia.
No se ensayaron estas operaciones contra el servidor habitual ni contra Atlas.
