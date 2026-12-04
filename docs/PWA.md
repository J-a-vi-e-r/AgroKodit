# AgroKODIT PWA: instalación y jornada offline

> Los comandos se ejecutan desde la raíz del proyecto, donde está `manage.py`, no desde `docs/`. Los enlaces Markdown son relativos a este documento.

## Activación y primera entrega controlada: preparado, no ejecutado (v7)

La revisión de lectura posterior a 0016 confirmó 6 cosechas conservadas, colección de trazabilidad vacía, historial hasta 0016 e índices correctos. En el proceso de revisión no hay opción explícita `COSECHA_TRAZABILIDAD_ACTIVA` en settings y la variable de entorno está apagada. Eso no certifica el entorno de otro proceso que ya esté sirviendo Django. No se cambió ninguna opción ni se escribió en producción durante esta preparación.

Para observar el servidor real, `/planillera/offline/estado/` informa ahora `trazabilidad_activa` exclusivamente a Planillera/o autenticada. La PWA lo muestra en **Diagnóstico** como «Trazabilidad informada por el servidor: APAGADA/ACTIVA». Es una lectura sin cambios de estado. No compartir la respuesta JSON completa del endpoint: también contiene CSRF. Si el indicador no aparece, actualizar primero el código/estáticos y PWA; no asumir que una variable de otra consola representa al servidor.

Procedimiento reservado hasta autorización de activación y de una entrega de producción:

1. Mantener los registros ordinarios y sincronizaciones de otras personas pausados durante la prueba. Confirmar por lectura el punto inicial 6 cosechas/0 trazabilidades y proteger las 6 existentes con la referencia previa. Si hubo actividad legítima después, revisar el nuevo punto inicial antes de probar; no borrar datos para forzar el conteo. Elegir una planillera activa y un trabajador autorizado con cuartel, huerto CAPACHO y tarifa válidos, sin otra entrega en los últimos 60 segundos.
2. **Solo tras autorización**, configurar en la terminal que inicia Django:

   ```powershell
   $env:AGROKODIT_TRAZABILIDAD_ACTIVA = '1'
   ```

   Reiniciar el servidor con su mismo comando, host, puerto y dominio. Una variable cambiada en otra terminal no modifica un proceso ya iniciado. Si hay un servicio o varios workers, configurar y reiniciar todos de forma coherente desde su gestor. No cambiar SECRET_KEY ni credenciales. Actualmente no existe una opción explícita en settings; si se añadiera `COSECHA_TRAZABILIDAD_ACTIVA=False`, tendría prioridad sobre la variable y bloquearía la activación.
3. Como planillera, comprobar que el Diagnóstico de una respuesta nueva informa **ACTIVA** y renovar jornada. Antes de guardar, verificar que no quedan otros pendientes por enviar. Si el servidor sigue informando APAGADA o falta el indicador, detenerse sin crear la entrega.
4. Capturar **una sola entrega de 1 CAPACHO** sin internet. Conservar su fecha y UUID y descargar su respaldo privado mientras siga pendiente, antes de recuperar la red. El respaldo no debe publicarse ni enviarse por chat. Restaurar conexión y sincronizar esa misma operación: no pulsar Registrar otra vez para reintentar.
5. Verificación de solo lectura: deben existir **7 cosechas y 1 trazabilidad**, con exactamente el mismo UUID entre la nueva cosecha, su detalle y la fila respaldada. Las 6 cosechas anteriores y sus UUID deben conservar sus huellas. El detalle debe quedar CONFIRMADO, con planillera_identificador igual a la cuenta autenticada; captura igual a la hora original del pendiente y recepción posterior a esa captura offline. Revisar día/hora de Chile, IDs/nombres históricos de predio/huerto/cuartel, cantidad 1, unidad CAPACHO, tarifa aplicada y jornada/cuadrilla si corresponde. Deben conservarse los índices únicos.
6. Probar un reintento **de la petición original**, manteniendo UUID, QR, fecha, cantidad y firma idénticos, con sesión y CSRF vigentes. Puede prepararse desde la petición capturada en las herramientas del navegador o el respaldo, sin divulgar sus datos. No usar un UUID nuevo ni una segunda pulsación de Registrar: eso sería otra entrega y no prueba idempotencia. El resultado esperado es el mismo UUID confirmado y `creado: false`; los conteos deben seguir 7/1 y no deben cambiar la primera recepción, la planillera ni el snapshot de ubicación.
7. Si falta el detalle, queda RECIBIDO, hay error o los conteos no coinciden: detener otras pruebas y conservar pendiente, UUID y diagnóstico. No rellenar datos a mano, borrar cosechas, revertir la migración ni probar con otro UUID. Si se necesita volver al funcionamiento previo, solicitar autorización para poner la variable a 0 y reiniciar; los detalles ya guardados permanecerán y no se reconstruirán los desconocidos. No considerar validada la activación hasta completar la comprobación.

El verificador `--despues` existente exige trazabilidad vacía y sirve **antes de activar**. No debe usarse para exigir 0 después de la entrega controlada: en ese momento 1 es el resultado esperado. La verificación del par y las huellas se realizará por lectura después de autorizar y efectuar la prueba; no se ha ejecutado aún.

Archivos ajustados para esta preparación: `administracion/offline_views.py`, `administracion/static/administracion/js/jornada_offline.js`, `administracion/static/administracion/pwa/service-worker.js`, `administracion/tests/tests_offline.py`, `administracion/tests_responsivo.js` y esta guía. No se modifican settings, credenciales, migraciones ni variables del servidor.

## Preparación de producción para 0016 (revisión del 16/11/2026)

Se consultó realmente agrokodit_db en solo lectura: historial aplicado hasta 0015, 6 cosechas con UUID válidos y únicos, índices UUID/QR y claves de cuadrillas presentes, 3 trabajadores y 4 usuarios. La colección de trazabilidad y su metadata todavía no existen. El plan real de Django contiene únicamente `administracion.0016_trazabilidad_cosecha: Create model TrazabilidadCosecha`. No se ejecutó esa operación ni se activó la trazabilidad. La configuración observada está apagada en el proceso de revisión; no demuestra cómo está configurado un servidor ya iniciado en otra terminal.

Nuevo control `verificar_integracion_0016.py`: valida identidad/destino y permisos exclusivos de agrokodit_db; admite datos actuales, sin exigir cero cosechas ni controles NULL. Comprueba 0011–0015, metadatos, UUID lógicos e índices únicos. Puede guardar una referencia **local** con conteos, huellas de documentos/índices e identificadores también hashados, sin documentos, nombres, RUT, contraseñas ni UUID en claro. Esa referencia sirve para detectar cambios, no permite restaurar una base: no reemplaza un respaldo.

Procedimiento propuesto; **los pasos de aplicación y activación siguen sin autorización**:

1. Conservar los pendientes del celular y revisar el respaldo/plan de recuperación acordado. Antes de aplicar, detener nuevas capturas, sincronizaciones y cambios administrativos en el servidor para obtener una referencia consistente. La PWA puede seguir guardando pendientes sin red; no borrar almacenamiento. Mantener `AGROKODIT_TRAZABILIDAD_ACTIVA=0` en el proceso que sirve Django y también en la terminal de integración. Ningún comando de inspección modifica esa variable automáticamente.
2. En esa ventana, crear una referencia nueva y comprobar nuevamente el plan (MongoDB solo lectura; escritura del JSON únicamente local). Si el archivo ya existe, no se sobrescribe: usar otro nombre y conservar ambos.

   ```powershell
   .\.venv\Scripts\python.exe -B verificar_integracion_0016.py --antes --plan --guardar-referencia referencia_0015_pre0016.json
   ```

   Detenerse si no están aplicadas exactamente las migraciones hasta 0015, si falta un índice, si aparecen UUID inválidos/duplicados, si ya existe parte de 0016 o si el plan propone algo distinto de crear TrazabilidadCosecha. No usar el verificador antiguo con la referencia de 0010: sus conteos ya no representan el sistema actual.
3. **Solo después de autorización explícita para escribir producción**, ejecutar este único comando. No ejecutar makemigrations, --fake, limpiezas ni reversión de colecciones:

   ```powershell
   .\.venv\Scripts\python.exe -B manage.py migrate administracion 0016_trazabilidad_cosecha
   ```

   La operación crea la colección nueva; no actualiza, borra ni rellena cosechas/trabajadores. Django registra 0016 y puede añadir los permisos/content type habituales del modelo nuevo. No repetir 0011–0015. Ante un error, mantener la opción apagada y conservar el estado parcial para inspección; no reintentar ni borrar automáticamente.
4. Sin reabrir todavía el registro ni activar la opción, ejecutar la comprobación posterior de solo lectura:

   ```powershell
   .\.venv\Scripts\python.exe -B verificar_integracion_0016.py --despues --referencia referencia_0015_pre0016.json
   ```

   Deben conservarse todas las filas originales y sus índices, incluidas las cosechas completas y UUID; los conteos de negocio no deben cambiar. Se permite exactamente un nuevo registro de migración y un nuevo documento de esquema, más las adiciones de permisos/content types de Django y avance de sus contadores. Ninguna fila anterior de esos sistemas puede alterarse o desaparecer. La colección nueva debe estar vacía, con tipos correctos e índice UUID único completo. Si hay actividad durante la ventana, detenerse y revisar la diferencia, sin asumir corrupción ni descartarla.
5. Presentar el resultado para autorizar la activación por separado. Solo entonces establecer la opción en el servidor, reiniciarlo y verificar una entrega controlada y su reintento. No activar si el control posterior falla. Mientras siga apagada, la aplicación conserva su funcionamiento anterior sin leer ni escribir la colección nueva; no se inventarán datos históricos.

Las 6 cosechas se conservarán según el plan revisado porque ninguna operación apunta a su colección. La confirmación empírica posterior se hará con las huellas capturadas justo antes de aplicar, no solo comparando el número de filas. No existe aún una verificación posterior real porque 0016 no se ha aplicado en producción.

Archivos nuevos de esta revisión: `verificar_integracion_0016.py` y `tests_integracion_0016.py`; actualizado este procedimiento. No se modifican modelos, migración 0016, credenciales ni activación de producción. Pruebas locales: `.\.venv\Scripts\python.exe -B -m unittest tests_integracion_0016`.

## Trazabilidad preparada y protecciones independientes (v6 / 0016)

El intervalo por defecto del servidor es **60 segundos por trabajador**. Revisar cualquier configuración explícita `COSECHA_INTERVALO_SEGUNDOS` o `AGROKODIT_COSECHA_INTERVALO_SEGUNDOS`: debe estar en 60 para esta entrega. Los tests antiguos pueden usar otros valores explícitos para verificar compatibilidad, sin cambiar producción. La interfaz exige al menos 60 incluso si una jornada antigua descargó 30. Un pendiente antiguo que ahora incumpla la regla se conserva para revisión; no se cambian su UUID, hora o firma.

El bloqueo de doble clic dura **hasta 5 segundos por trabajador**, separado del intervalo. Cada operación mantiene su UUID. La pantalla se libera para seleccionar a otra persona antes de recibir una respuesta lenta; las confirmaciones tardías no borran la selección de otra operación. Una cuenta regresiva corresponde solo al trabajador seleccionado y considera entregas locales pendientes, en vuelo y confirmadas conocidas. El servidor sigue siendo la validación final. Los horarios se presentan en `America/Santiago`; el proyecto ya usa esa zona con `USE_TZ=True`. La fecha de cosecha nueva se deriva de la captura, no del día de sincronización.

Se preparó **0016_trazabilidad_cosecha**, dependiente solo de 0015. Es un `CreateModel` para una colección independiente `administracion_trazabilidadcosecha`, sin ALTER, SET DEFAULT, relleno de cosechas ni referencias inversas que obliguen a consultar esa colección antes de existir. Se vincula por el mismo UUID de entrega, sin generar un segundo identificador. Guarda primera recepción observada por el servidor, identificador de la planillera, ubicación histórica serializada (IDs y nombres disponibles de predio/huerto/cuartel), datos de captura y estado RECIBIDO/CONFIRMADO. Trabajador, cantidad, unidad, tarifa y jornada continúan en RegistroCosecha, con copia necesaria para verificar reintentos. No se recalculan tarifas.

**La escritura adicional está apagada por defecto.** Solo se activa con `AGROKODIT_TRAZABILIDAD_ACTIVA=1` o la opción booleana `COSECHA_TRAZABILIDAD_ACTIVA=True`. Apagada, los servicios y consultas existentes no acceden a la nueva colección. Encendida, se verifican existencia, metadatos e índice UUID único antes de crear una cosecha. La aplicación actual puede desplegarse con la opción apagada sin esperar 0016; en ese periodo todavía no guarda la trazabilidad adicional, y no se reconstruirá después.

Las cosechas antiguas no reciben filas ficticias: detalle ausente significa desconocido. Los pendientes antiguos conservan su firma; si no contienen nombres o predio histórico, esos valores quedan nulos en el detalle y no se copian del presente. Para nuevas jornadas se descargan los nombres autorizados de trabajador, predio, huerto y cuartel, sin RUT. Cambios de ubicación/tarifa producen conflictos conservados. Las fechas del celular se validan contra el periodo firmado y el límite futuro existente; no se consideran prueba infalible de la hora física. No se corrigen automáticamente fechas conflictivas.

Djongo no ofrece una transacción real entre colecciones. Por eso se registra primero la recepción y luego la cosecha; solo al final queda CONFIRMADO. Un reintento con el mismo UUID puede completar una recepción interrumpida con payload coincidente sin reemplazar su fecha o autoría. Payload incompatible requiere revisión. Una fila RECIBIDO no demuestra producción confirmada ni debe contarse en ganancias.

### Pasos posteriores: ninguno ejecutado sobre MongoDB

1. Respaldar los pendientes del celular y conservar el mismo origen/perfil. Mantener `AGROKODIT_TRAZABILIDAD_ACTIVA=0`. No borrar datos locales ni ejecutar makemigrations general: las diferencias previas de id/cargo quedan fuera de 0016.
2. **Tras autorización para el ensayo**, desde la terminal con variables limitadas `AGROKODIT_ENSAYO_HOST`, `AGROKODIT_ENSAYO_USER`, `AGROKODIT_ENSAYO_PASSWORD`, verificar primero la conexión con el comando de solo lectura:

   ```powershell
   .\.venv\Scripts\python.exe -B probar_migraciones_atlas.py --verificar-conexion
   ```

   Luego, solo con autorización para ejecutar 0016 en ensayo:

   ```powershell
   .\.venv\Scripts\python.exe -B probar_migraciones_atlas.py --solo-0016
   ```

   Este modo rechaza permisos fuera de agrokodit_ensayo, comprueba el esquema requerido posterior a 0015, aplica únicamente la operación nueva si no existe, verifica documentos/índices anteriores y crea nuevas personas y cosechas ficticias. Prueba Juan/Pedro consecutivos, rechazo a los 59 segundos, aceptación a los 60, recepción separada e idempotencia. No repite 0001–0015, no borra ni inventa django_migrations. Una creación parcial se detiene para revisión, sin reparación automática. Al repetir un ensayo completo, conserva los datos anteriores y añade otra tanda ficticia.
3. Solo si el ensayo real pasa y se autoriza producción: revisar en el entorno principal el historial y el plan, ambos comandos de lectura:

   ```powershell
   .\.venv\Scripts\python.exe -B manage.py showmigrations administracion
   .\.venv\Scripts\python.exe -B manage.py migrate administracion 0016_trazabilidad_cosecha --plan
   ```

   El plan debe contener únicamente 0016; si aparecen migraciones anteriores pendientes, detenerse. Revisar respaldo/ventana de mantenimiento antes de escribir. No marcar nada con --fake.
4. **Comando reservado hasta autorización explícita de producción**, con trazabilidad aún apagada:

   ```powershell
   .\.venv\Scripts\python.exe -B manage.py migrate administracion 0016_trazabilidad_cosecha
   ```

   Django registrará el historial y podrá crear los permisos/content type habituales del nuevo modelo. Verificar esquema e índice único, conservación de cosechas y aplicación de 0016. Solo entonces activar la variable en el proceso del servidor y reiniciarlo. Mantener el registro detenido durante ese paso si se necesita trazabilidad completa desde el primer evento. Activar la variable antes de verificar no es un procedimiento válido.
5. Revisar una entrega controlada y su reintento: un único UUID, captura original, recepción diferente si offline, planillera correcta, ubicación congelada, precio aplicado y estado CONFIRMADO. Una incidencia exige desactivar la opción y revisar; nunca deshacer con borrados ni repetir UUID distintos. Los detalles ya guardados permanecen aunque se apague la opción.

### Comprobación local y archivos

```powershell
.\.venv\Scripts\python.exe -B herramientas/locales/previsualizar_planillera.py --test
.\.venv\Scripts\python.exe -B -m unittest tests_ejecutor_migraciones
node administracion/tests_responsivo.js --solo-turnos
node administracion/tests_responsivo.js --solo-recuperacion
node administracion/tests_responsivo.js --solo-sync-estados
```

Las pruebas locales usan SQLite en memoria, red bloqueada para el servidor y SQL recopilado por el compilador de Djongo sin conexión. No ejecutan 0016 en Atlas. El ensayo MongoDB real sigue pendiente de autorización y credenciales de ensayo en esta terminal. En el celular: actualizar PWA, renovar jornada para recibir nombres y ventana de 60, registrar Juan/Pedro consecutivos y volver a Juan para ver su cuenta; comprobar también modo avión, reapertura y sincronización, sin borrar almacenamiento.

La demo fija 60 segundos y desactiva la trazabilidad por defecto para no heredar variables del entorno principal. Se puede probar la versión activada solo en SQLite con `.\.venv\Scripts\python.exe -B herramientas/locales/previsualizar_planillera.py --trazabilidad`; al cerrar se pierde únicamente esa base ficticia en memoria.

Nuevos: `administracion/trazabilidad.py` y `administracion/migrations/0016_trazabilidad_cosecha.py`. Modificados: `models.py`, `services.py`, `control_entregas.py`, `offline_views.py`, `views.py`, `qr_views.py`, JS de planillera/jornada, plantilla `planillera.html`, service worker, `administracion/tests/tests_offline.py`, `tests_responsivo.js`, `herramientas/locales/previsualizar_planillera.py`, `probar_migraciones_atlas.py`, `tests_ejecutor_migraciones.py` y esta guía. No se modifican credenciales, dependencias ni migraciones históricas.

## Recuperación de pendientes y diagnóstico (v4)

Se corrigió una incompatibilidad concreta con Djongo 1.3.7: `has_native_uuid_field=True` hace que RegistroCosecha guarde UUID BSON nativos, mientras la reserva del trabajador escribe texto hexadecimal. La comprobación antigua buscaba el registro con ese texto y podía declarar una entrega en curso indefinidamente. Ahora busca las representaciones equivalentes sin cambiar UUID, documentos, índices ni migraciones. Esto reproduce un bloqueo posible; no confirma por sí solo cuál fue la respuesta del servidor al celular real.

Con internet, Entregas intenta primero el POST a Django y exige su UUID confirmado; no crea una fila pendiente si obtiene el acuse. Si se pierde la respuesta o falla la sesión, conserva exactamente la entrega y su UUID para un reintento idempotente. Offline conserva la escritura atómica y el intervalo local. La consulta de sesión/CSRF y cada POST muestran fase y HTTP; 403 HTML, 500 HTML, JSON inválido, redirección y timeout no se confunden con éxito. Los errores imprevistos del backend devuelven una referencia segura y registran solo los tipos de excepción.

El formato local sigue siendo **agrokodit-jornada-v1, versión 1**, sin migración. Las filas antiguas sin cantidad explícita representan 1 capacho. No se cambian UUID, firma, QR, propietario ni hora al reintentar; solo se añaden metadatos de error/estado. Nunca se descarta un pendiente por antigüedad, error, renovación de catálogo o cambio de sesión. Solo se elimina después del acuse exacto del UUID. Una actualización no significa que tus dos pendientes reales hayan sido sincronizados.

Recuperación segura de los dos registros reales:

1. No reinstalar, borrar almacenamiento ni volver a registrar esas entregas. Actualizar AgroKODIT en el mismo origen y perfil Chrome; IndexedDB permanece. Los pendientes antiguos se detectan y esperan sincronización manual, incluso al recuperar internet.
2. Pulsar **Guardar respaldo de pendientes** y conservar el JSON privado. Es una lectura: no borra ni transforma filas, y no contiene contraseñas, cookies ni CSRF. Sí conserva las firmas originales; no enviarlo a terceros. No hay importación automática que pueda duplicar datos.
3. Iniciar sesión con la misma cuenta Planillera/o. Renovar la jornada para descargar los nombres autorizados actuales; esto no reemplaza la firma histórica guardada en cada pendiente.
4. Pulsar **Sincronizar pendientes**. Deben verse la comprobación de sesión/CSRF, el POST y su HTTP, y cada fila como sincronizando/confirmada/pendiente/rechazada/autenticación requerida. Solo esperar contador 0 si ambos UUID fueron confirmados. Un UUID ya guardado se confirma sin crear una entrega adicional.
5. Si persisten: comunicar solo HTTP, fase, mensaje y referencia de diagnóstico, nunca firma, respaldo, cookies, RUT o contraseña. Un 401/403 pide revisar sesión/CSRF/permisos; un 409 exige revisar la causa concreta (intervalo, tarifa, asignación, jornada u hora); un 500 requiere revisar la referencia del servidor. No cambiar UUID o tarifas para forzar aceptación.

Se probó el flujo completo con SQLite en memoria y el navegador, y el formato UUID con el driver BSON real y las características de Djongo. No hay MongoDB local ni credenciales del ensayo en este entorno: **no se ejecutó una integración contra MongoDB real ni se inspeccionó producción**. Por eso el resultado HTTP del celular sigue siendo una comprobación pendiente, no una garantía derivada de los tests.

Archivos v4: `administracion/control_entregas.py`, `administracion/offline_views.py`, `administracion/static/administracion/js/jornada_offline.js`, `administracion/templates/administracion/jornada_offline.html`, `administracion/static/administracion/pwa/service-worker.js`, `administracion/tests/tests_offline.py`, `administracion/tests_responsivo.js` y esta guía. No se crean archivos ni se cambian modelos, migraciones o credenciales.

## Ajustes de sesión, QR propio y navegación (v3)

En login hay dos opciones independientes: **Mantener mi sesión iniciada (24 horas)** utiliza la sesión normal de Django para cualquier rol; **Preparar jornada offline** solo se atiende para Planillera/o. Sin marcar ninguna, la cookie es de sesión de navegador. Cerrar sesión sigue siendo POST con CSRF. No se guardan contraseñas. Django cuenta el plazo desde el guardado de la sesión; no se ha cambiado su backend ni su serializador.

Temporero/a ve su QR grande en el panel y en `/mi-qr/`. Reutiliza exactamente `Trabajador.qr_uuid`. `/mi-qr/datos/` devuelve únicamente UUID propio y límite de disponibilidad, con sesión válida y `no-store`; ignora identificadores ajenos. No descarga jornadas ni otros trabajadores. El QR no concede permisos ni registra una entrega.

Después de abrirlo online se prepara una plantilla pública vacía `/pwa/mi-qr/` y recursos públicos. Solo si termina esa preparación se guarda `agrokodit-mi-qr-v1` en localStorage con `{qr, hasta}` durante hasta 24 horas; no se guarda el panel, nombre, RUT ni ganancias. La copia se retira al caducar, cerrar sesión, abrir login o cambiar de cuenta. No es cifrada: usar un dispositivo propio con bloqueo. Al borrar esta copia no se toca ningún pendiente de cosecha. Reabrir la PWA offline puede mostrar únicamente esa tarjeta pública. Si falla la preparación, el QR sigue siendo visible online.

La carcasa pública de Entregas tiene navegación local a Entregas, Pendientes e inicio de sesión, sin fingir una sesión Django ni ofrecer funciones colectivas offline. El selector incorpora los trabajadores autorizados de la jornada renovada aunque no estuvieran en el HTML inicial. El diagnóstico diferencia descargados, activos autorizados, sin cuartel, otra unidad/pago colectivo y configuración inválida. No incluye trabajadores de cuadrillas ajenas. Un contador cero no demuestra un fallo de IndexedDB: revisar primero estos filtros en administración; nunca se inventan asignaciones.

Para probar en celular con datos ficticios y HTTPS: pulsar **Actualizar AgroKODIT**, abrir el panel temporero y esperar el aviso del QR local; comprobar que otro dispositivo lo lee y que sigue visible en modo avión. Restaurar internet y cerrar sesión: la copia debe desaparecer. Como planillera, renovar jornada, revisar contadores, activar modo avión y comprobar navbar, selección y registro. No borrar los datos del sitio para actualizar: podrían existir entregas pendientes.

Archivos de estos ajustes: `administracion/login_views.py`, `qr_views.py`, `offline_views.py`, `urls.py`; plantillas `base.html`, `inicio.html`, `jornada_offline.html`, `registration/login.html` y nuevas `mi_qr.html`/`mi_qr_tarjeta.html`; JavaScript nuevo `mi_qr.js`, `jornada_offline.js` y `pwa/service-worker.js`; pruebas `administracion/tests/tests_login.py`, `administracion/tests/tests_offline.py`, `tests_responsivo.js` y esta guía. No se modifican modelos, migraciones, MongoDB ni registros reales.

## Alcance

Manifest público `/manifest.webmanifest`, iconos PNG 192/512 con zona segura para Android, nombre AgroKODIT, color verde y modo `standalone`. El inicio sigue siendo `/`: Django determina el panel o pide iniciar sesión. Las páginas principal y login comparten la declaración de PWA.

`/service-worker.js` es una ruta pública Django, con MIME JavaScript, alcance de aplicación y cabeceras de revalidación. No protegerla con login, redirigirla ni servir allí una página HTML. En un despliegue bajo prefijo se utilizan rutas generadas con `reverse`.

El worker solo almacena recursos públicos de una lista cerrada y `/pwa/entregas/`, una versión vacía de la **misma plantilla de Entregas**, sin trabajadores, sesión, mensajes ni CSRF. Nunca almacena páginas privadas, login, respuestas de API o POST. La preparación descarga estos recursos sin cookies y solo se anuncia completa cuando termina.

La pantalla usa IndexedDB `agrokodit-jornada-v1`: jornada mínima firmada (QR, nombres autorizados de trabajador/cuartel/huerto, códigos de asignación, unidad, tarifa y plazo) y pendientes separados por cuenta. Los nombres son necesarios para identificar las entregas, pero no se guardan RUT, contraseñas ni tokens CSRF. El almacenamiento pertenece al origen del sitio; no sustituye autenticación ni protege frente a alguien que controle el dispositivo o un script malicioso del mismo sitio. Utilizar dispositivo propio con bloqueo. La firma evita alterar autorizaciones y tarifas; no cifra el catálogo. Se solicita persistencia al navegador, que puede denegarla. Borrar datos del sitio o perder el dispositivo puede destruir pendientes: comprobar siempre el contador antes de hacerlo.

Solo se admiten **entregas individuales de 1 CAPACHO** offline, también en cuadrillas de modalidad individual. Otras unidades y aportes colectivos conservan su registro online. La opción del login conserva la sesión Django por 24 horas y solicita preparación tras autenticarse; no permite iniciar sesión sin internet. También se puede preparar/renovar desde Entregas. Una jornada caducada bloquea nuevas capturas offline, pero no elimina pendientes; renovar conserva sus firmas originales.

Cada entrega tiene UUID y hora de captura. Online se intenta Django directamente; offline o sin acuse se conserva localmente. La sincronización se hace con la pantalla abierta al recuperar conexión, volver a ella o pulsar Sincronizar; las filas antiguas esperan revisión manual. Consulta sesión y CSRF nuevos, verifica propietario y firma, permisos actuales, asignaciones, modalidad, tarifa y la separación de 30 segundos por hora de captura. Una entrega capturada dentro de sus 24 horas puede sincronizar después de caducar la jornada. Se consulta primero el UUID para confirmar reintentos incluso si después cambió la asignación o el precio. Cada pendiente se borra únicamente tras recibir su UUID confirmado. Fallos de red, 401/403, 5xx y conflictos lo conservan. No hay sincronización de fondo con la aplicación cerrada.

Los conflictos se muestran en «Revisar entregas pendientes», con tarifa anterior/actual cuando está autorizada. Requieren revisión administrativa y reintento explícito: esta etapa no cambia ni acepta automáticamente otra tarifa/asignación ni ofrece borrar pendientes. La hora procede del dispositivo y se limita al plazo firmado; mantener su reloj correcto. Un conflicto no equivale a una cosecha confirmada.

## Probar desde Android con Chrome

1. Publicar los archivos y estáticos en el alojamiento habitual bajo **HTTPS con certificado válido**. Deben responder el manifest, el worker y ambos PNG sin pedir sesión. El manifest es información pública y no contiene datos de personas.
2. Abrir el sitio en Chrome Android, navegar normalmente y usar el menú de Chrome → **Instalar aplicación** (el texto puede variar). No utilizar incógnito. Si todavía solo aparece un acceso directo, revisar HTTPS, iconos y manifest desde DevTools antes de dar por verificada la instalación.
3. Confirmar nombre AgroKODIT e icono verde. Abrir desde el icono: debe aparecer sin la barra normal del navegador y conservar el login/los permisos de cada rol. Instalar no concede acceso a un panel protegido.
4. Iniciar sesión como Planillera/o marcando **Recordarme y preparar jornada (24 horas)**. Esperar «Jornada preparada» y comprobar el plazo. Activar modo avión, escanear QR o elegir el código abreviado, registrar 1 capacho y comprobar «Pendientes: 1». Cerrar y abrir AgroKODIT: la misma pantalla debe conservarlo. Restaurar internet: debe confirmarlo una sola vez. Si caducó la sesión, iniciar sesión con la misma cuenta y volver a sincronizar. La cámara sigue pidiendo permiso.

`http://192.168.x.x:8001` desde el teléfono no es un origen seguro válido para esta prueba. `localhost` del teléfono tampoco representa automáticamente tu PC.

Alternativa USB, solo para la demo ficticia, si tienes Android Platform Tools y depuración USB autorizada:

```powershell
.\.venv\Scripts\python.exe -B herramientas/locales/previsualizar_planillera.py
```

En otra terminal:

```powershell
adb reverse tcp:8001 tcp:8001
```

Abrir `http://localhost:8001` en Chrome del teléfono. El reenvío hace accesible la demo local bajo localhost; no usa MongoDB. Mantener conectados el equipo y la demo: esta instalación de prueba depende de ellos. No instalar o configurar herramientas Android automáticamente desde el proyecto.

El reenvío USB puede mantener accesible localhost incluso en modo avión. Sirve para revisar la interfaz; para probar la pérdida real de internet en Android, usar un entorno de ensayo con datos ficticios bajo HTTPS. La prueba automatizada local sí corta la red tanto de la pestaña como del worker sin reiniciar la base ficticia.

## Actualizar sin interrumpir entregas

Al publicar una versión del worker, cambiar su comentario y `CACHE_PUBLICA` para que cambien sus bytes y publicar todos los recursos correspondientes. Después de actualizar, preparar/renovar la jornada con internet para descargar la pantalla y recursos de esa versión. Se registra con `updateViaCache: none`; el servidor no debe fijar una caché duradera para el worker. Los archivos estáticos deben desplegarse con su política habitual de revalidación/versionado.

Con una pestaña antigua abierta, cargar la versión nueva: debe aparecer **Actualizar AgroKODIT**. No se recarga ni se envía ningún formulario automáticamente. Guardar o terminar primero el formulario; solo al pulsar el botón se activa el worker pendiente y se recarga esa pestaña. Las otras pestañas no se recargan forzosamente. Si el navegador impide registrar un worker, la web online permanece disponible.

Para inspección local: DevTools → Application → Manifest / Service Workers / IndexedDB / Cache Storage. La caché `agrokodit-publica-v8` solo debe contener plantillas públicas vacías, estáticos y Bootstrap público. Revisar los pendientes sin borrarlos. Las actualizaciones no limpian IndexedDB ni las cachés de otras aplicaciones.

## Pruebas automatizadas

```powershell
.\.venv\Scripts\python.exe -B herramientas/locales/previsualizar_planillera.py --test
node administracion/tests_responsivo.js --solo-pwa
node administracion/tests_responsivo.js --solo-offline
node administracion/tests_responsivo.js --solo-ajustes
node administracion/tests_responsivo.js --solo-recuperacion
```

Las pruebas usan SQLite en memoria, red del servidor bloqueada y Edge/Chromium instalado. El ensayo offline corta también la red del service worker mediante un proxy local: comprueba QR, cantidad fija, bloqueo local, cierre/reapertura, sesión vencida, 503, pérdida del acuse y reintento del mismo UUID. Los casos del servidor cubren CSRF, firmas, permisos, cambios de tarifa/asignación, caducidad y horas fuera de orden. No conectan a Atlas. No equivale a haber instalado físicamente en Android; esa comprobación sigue siendo manual.

El ensayo `--solo-sync-estados` comprueba además cola vacía, reapertura con un pendiente, reconexión temporalmente fallida, reintento automático y dos ventanas simultáneas. Simula fallos reales de transacciones IndexedDB después del acuse: una actualización secundaria no convierte la entrega confirmada en un error. Si no puede retirarse localmente, conserva el acuse del mismo UUID y vuelve a finalizarlo sin reenviarlo. No cambia la versión ni la estructura de IndexedDB.

La versión pública v8 corrige un aviso rojo falso: el resumen de éxito contenía «HTTP» y el clasificador del toast lo trataba como error. El éxito usa ahora un estado explícito; los detalles HTTP permanecen en Diagnóstico. Para probar en Android, aceptar **Actualizar AgroKODIT** con conexión y renovar la jornada, sin borrar datos del sitio. Con un pendiente, cortar/reponer internet y comprobar un único acuse verde y el contador en cero; volver a abrir sin pendientes no debe anunciar otra sincronización. Si falla realmente, conservar la entrega y consultar Diagnóstico; no volver a registrarla.

## Archivos de esta etapa

- Backend: `administracion/offline_views.py` (nuevo), `login_views.py`, `urls.py`, `forms.py`, `services.py`, `control_entregas.py`.
- Plantillas: `templates/registration/login.html`, `templates/administracion/planillera.html`, `templates/administracion/jornada_offline.html` (nueva).
- JavaScript: `static/administracion/js/jornada_offline.js` (nuevo), `planillera.js`, `lector_qr.js` y `static/administracion/pwa/service-worker.js`.
- Pruebas: `administracion/tests/tests_offline.py` (nuevo), `administracion/tests_responsivo.js`, `herramientas/locales/previsualizar_planillera.py`; documentación: `docs/PWA.md`.

No se modifican modelos, migraciones, credenciales ni dependencias. Las escrituras de prueba son únicamente datos ficticios en SQLite en memoria. La inserción offline usa los mismos campos del modelo con fecha y hora explícitas para conservar el día de captura, evitando que `auto_now_add` lo sustituya por el día de sincronización. Debe ensayarse también en MongoDB aislado con autorización antes de dar por validado ese backend real.

Referencias: [criterios de instalación de Chrome](https://web.dev/articles/install-criteria) y [actualización de service workers](https://developer.chrome.com/docs/workbox/handling-service-worker-updates).
También: [IndexedDB](https://developer.mozilla.org/en-US/docs/Web/API/IndexedDB_API) y [uso de service workers](https://developer.mozilla.org/en-US/docs/Web/API/Service_Worker_API/Using_Service_Workers).

## Registro rápido y aportes colectivos (PWA v10)

- El botón muestra **Registrar 1 capacho** para pagos por capacho y aportes
  colectivos. Cada lectura requiere confirmación; no se registra por escanear.
  Al reconocer se apaga la cámara mientras se confirma la entrega. Tras confirmar
  o guardar offline se reactiva automáticamente. **Cancelar y volver a escanear**
  limpia solo la lectura sin confirmar, sin tocar pendientes. El mismo QR debe
  salir del encuadre para volver a leerlo.
  Si la app pasa a segundo plano, la cámara se detiene por privacidad.
- Todas las unidades se registran sin recargar la página, mediante los servicios
  existentes. Cajas, kilos y bines individuales conservan cantidades manuales.
  Los bines de cuadrilla siguen en su acción separada; los capachos colectivos
  conservan tarifa individual cero y no generan un segundo pago.
- La preparación offline automática sigue vinculada a la casilla **Mantener mi
  sesión iniciada (24 horas)**. Sin marcarla, se cargan los datos online; no se
  descargan datos de jornada de forma persistente automáticamente. La revisión
  automática rechazó eliminar esta condición y se conservó la protección.
- El paquete firmado v2 incluye todas las cuadrillas autorizadas y sus trabajadores
  aptos para capachos individuales o aportes colectivos en huertos por BIN. Al
  recuperar conexión se renuevan las asignaciones de una jornada vigente. No se
  renuevan ni reescriben las firmas de las entregas pendientes.
- IndexedDB conserva nombre y versión anteriores: **agrokodit-jornada-v1**, versión
  **1**. No se migran, eliminan ni cambian los UUID de los pendientes. Se aceptan
  paquetes individuales v1. Las entregas se guardan antes de enviarse; se borran
  únicamente al confirmar el mismo UUID, incluso tras un cierre durante el envío.
- Se mantienen el intervalo de 60 segundos por persona, el bloqueo breve y la
  idempotencia. Se comprueban sesión, CSRF, QR, asignaciones, modalidad, tarifa por
  bin, captura dentro de la jornada y cierre. Los conflictos permanecen guardados.
  La asignación nueva no puede conocerse sin conexión: renovar con internet antes
  de capturar para un trabajador recién reasignado. Los históricos no se recalculan.

Prueba en Android: con conexión aceptar **Actualizar AgroKODIT**, iniciar sesión
marcando la opción de 24 horas y esperar «Jornada preparada». Escanear dos integrantes
distintos de una cuadrilla colectiva y registrar uno por vez. Repetir sin internet,
cerrar/reabrir la PWA y recuperar conexión: los pendientes deben confirmarse una sola
vez. No borrar datos del sitio ni reinstalar para actualizar. Comprobar también una
cantidad manual en otra unidad y el botón separado de bines, usando datos ficticios.

Comprobaciones aisladas (nunca importan credenciales de Atlas):

```powershell
.\.venv\Scripts\python.exe -B herramientas/locales/previsualizar_planillera.py --test
node administracion/tests_responsivo.js --solo-flujo-cosechas
node administracion/tests_responsivo.js --solo-offline
node administracion/tests_responsivo.js --solo-turnos
node administracion/tests_responsivo.js --solo-sync-estados
node administracion/tests_responsivo.js --solo-recuperacion
```

El ensayo del escáner usa una cámara y QR simulados; la comodidad del enfoque y
permisos de cámara debe comprobarse en el celular. No se cambian modelos,
migraciones ni activación de trazabilidad; esta última se prueba únicamente en
SQLite aislado. Djongo se cubre mediante pruebas simuladas; no se ensayó contra Atlas.

Archivos modificados en esta mejora:

- Backend: `administracion/views.py`, `services.py`, `offline_views.py` y `servicios_cuadrillas.py`.
- Interfaz: `templates/administracion/planillera.html`, `jornada_offline.html`;
  `static/administracion/js/planillera.js`, `lector_qr.js`, `jornada_offline.js`;
  `static/administracion/pwa/service-worker.js`.
- Pruebas: `administracion/tests/tests_offline.py`, `tests_responsivo.js`,
  `herramientas/locales/previsualizar_planillera.py` y esta guía. No se crean archivos nuevos.

Resultado: 234 pruebas Django aisladas correctas, incluido el ensayo de trazabilidad
de aportes colectivos. Pasaron los recorridos de cámara simulada y flujo rápido,
offline, turnos entre personas, estados de sincronización con fallos locales,
recuperación de pendientes anteriores y privacidad por rol en Edge.

### Diagnóstico del rechazo del registro rápido

El lector anterior detenía solo la decodificación, dejando vídeo y cámara activos.
Ahora detiene las pistas y ofrece cancelar; no reactiva tras un rechazo, sino tras
la confirmación o guardado offline. Cancelar está deshabilitado mientras se envía.

El endpoint QR no devolvía la última entrega. Al reconocer, reemplazaba los datos
que contenían esa fecha: podía perderse el contador y habilitar un intento dentro
del cooldown. Además, los 400 ocultaban su motivo con «Revisa los datos…».
El QR devuelve ahora la fecha existente, el botón respeta la cuenta regresiva y
Django informa errores de campos, servicio y cooldown por separado. Cantidad,
QR, UUID y CSRF se envían; cuadrilla, cuartel, jornada, unidad y tarifa se resuelven
en Django a partir de las asignaciones, sin confiar en valores enviados por el móvil.

El aviso junto a **Registrar** incluye **Detalle del rechazo**, con fase y campos
afectados, sin RUT, UUID, firmas ni datos personales. Solo una validación conocida
indica que el intento no creó cosecha. Ante respuesta perdida o error desconocido,
se conserva el mismo UUID; el reintento debe confirmar antes de aplicar el cooldown.
El ensayo simula guardar y devolver 400 sin acuse: se comprueba que el reintento
no crea otra cosecha. No se consultaron los intentos reales del celular ni Atlas;
sin la respuesta original no se puede asegurar cuál validación rechazó aquel intento.

```powershell
node administracion/tests_responsivo.js --solo-diagnostico-cosechas
```

Este ensayo sin catálogo preparado comprueba la ruta nativa del formulario rápido:
identificar, registrar, volver a identificar, ver los segundos restantes y comprobar
que el rechazo del servidor no registra una segunda entrega. Actualizar la PWA
para recibir v10 sin borrar IndexedDB ni los pendientes anteriores.

Archivos de esta corrección: `administracion/views.py`, `qr_views.py`,
`offline_views.py`; `planillera.js`, `lector_qr.js`, `jornada_offline.js`;
`planillera.html`, `service-worker.js`; `administracion/tests/tests_offline.py`, `tests_responsivo.js`
y esta guía. No se modifican modelos, migraciones ni bases reales.

## Panel compacto de Planillera/o (PWA v11)

Esta etapa cambia únicamente presentación. Se conservan servicios, permisos,
CSRF, UUID, cierre, cálculos y procesos de preparación/sincronización. IndexedDB
sigue en versión 1 y no se reescriben los registros ni sus diagnósticos originales.

- Escanear es la acción principal. El nombre y cuartel aparecen al identificar;
  la asignación completa queda plegada. El campo fijo de 1 capacho se conserva
  en el formulario sin ocupar espacio; otras unidades muestran su cantidad y unidad.
- Pendientes se abre bajo demanda y muestra contador, nombre, fecha/hora chilena
  y estado breve. Los datos técnicos y las comparaciones de tarifas quedan solo
  en **Opciones de jornada → Revisar un problema**. Su presentación oculta RUT,
  UUID, firmas y credenciales si aparecen en un error guardado; el original local
  permanece intacto para recuperación.
- Renovación, sincronización manual, respaldo e inicio de sesión siguen accesibles
  en Opciones. La preparación y los reintentos automáticos no cambian.
- Cuadrillas prioriza cuartel, modalidad efectiva de hoy, bines y **+1 bin**.
  El cierre es una sección separada y conserva la confirmación y validación del
  servidor. Registros, tarifas y ganancias siguen consultables en secciones
  secundarias que indican la fecha y modalidad de esa jornada.
- Estilos aislados con `.planillera-ui`: claro/oscuro según el dispositivo,
  objetivos táctiles y transiciones que respetan movimiento reducido. Los otros
  roles no reciben estos estilos.

Para comprobar en el celular, actualizar AgroKODIT con conexión y renovar la
jornada. No borrar datos del sitio. Probar QR, registro manual, expandir pendientes,
Opciones y respaldo; después usar modo avión y reabrir la PWA. En Cuadrillas,
probar +1 bin y el cierre sin marcar/marcando la confirmación, solo con datos ficticios.

```powershell
node administracion/tests_responsivo.js --solo-ui-planillera
```

El ensayo usa SQLite en memoria y comprueba 320/360/390/768/1440 px en claro y
oscuro, contraste, prioridad del escáner, pendientes sin códigos, diagnóstico
saneado sin modificar el original, respaldo, sincronización con el mismo UUID,
producción y cierre confirmado. También se verifican el registro rápido por QR,
la reapertura offline y la distribución original de administrador y temporero.

Archivo nuevo: `administracion/static/administracion/css/planillera.css`.
Modificados: plantillas `base.html`, `planillera.html`, `jornada_offline.html`,
`cuadrillas_planillera.html`; JavaScript `planillera.js`, `jornada_offline.js`;
`service-worker.js`, `administracion/tests_responsivo.js` y esta guía.
