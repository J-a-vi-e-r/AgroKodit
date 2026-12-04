# Invitaciones de trabajadores

Estado actual: el usuario confirmó 0018 y 0019 aplicadas y verificadas en la base principal, además del autorregistro completo en ensayo. Ya existen generación de invitaciones, autorregistro público y botón «Registrarme» condicionado. El alta tradicional se conserva. La configuración compartida conserva los interruptores desactivados por defecto. El arranque local optativo se describe a continuación; no activa PDF.

## Arranque local reversible del registro con la conexión habitual

Para el diagnóstico de sesiones, cookies exclusivas y redirecciones al reabrir, consultar [Arranque y sesiones](ARRANQUE_Y_SESIONES.md).

### Entrada visual del código

El código conserva sus **43 caracteres**, generados con `secrets.token_urlsafe(32)`: `A–Z`, `a–z`, `0–9`, `_` y `-`. Distingue mayúsculas y minúsculas; el servidor elimina únicamente espacios exteriores. No se insertan separadores ni se convierte a numérico. Escribir o pegar no consulta ni consume invitaciones. Con JavaScript se comprueba al pulsar «Continuar» y se vuelve a validar al crear la cuenta.

Con JavaScript, «Registrarme» abre directamente el diálogo nativo «Tu invitación» y oculta los datos personales. Pide código y «Tu RUT» porque la invitación está vinculada a esa persona; no revela el RUT almacenado. Conserva un único campo real de código, pegado, edición, ojo, foco verde, contador y cuatro grupos decorativos. No hay X ni tarjeta intermedia; el fondo no cierra el diálogo. Escape y «Volver al inicio de sesión» cancelan y navegan al login.

«Continuar» hace POST con CSRF a `/registrarse/comprobar-invitacion/`. La vista conserva los interruptores, privacidad, prohibición de usuarios ya autenticados y límite existente de intentos, compartido con el alta. Reutiliza los campos, limpiadores, metadatos y `_comprobar_codigo` del servicio. Solo lee disponibilidad, caducidad y vínculo código/RUT: no reserva, consume, guarda cuentas ni modifica la sesión. Devuelve únicamente `{"valida": true}` o un error genérico, sin datos personales, código, huellas ni registros del secreto en logs. Las respuestas son `no-store`. La protección de frecuencia mantiene el alcance del caché configurado; un despliegue con varios procesos requiere revisar su coordinación antes de exponerlo a Internet.

Solo la respuesta válida muestra el tick, cierra el modal y permite completar los datos. El cierre se marca expresamente como éxito y no redirige al login. La cancelación invalida la comprobación y aborta la consulta pendiente; aunque llegue una respuesta tardía, no puede revelar el formulario. La navegación y el retorno del navegador se distinguen de esos cierres: si se recupera una página previa, vuelve a abrirse el modal con la comprobación invalidada, sin tarjeta intermedia. «Cambiar invitación» también invalida la comprobación y conserva los datos ya escritos. El código y el RUT enviados al alta siguen siendo comprobados por `registrar`, dentro de su transacción original: la vista previa no es una reserva, un ticket de autorización ni garantía de disponibilidad futura. Si otra solicitud consume la invitación o esta caduca, el alta se rechaza sin cuentas parciales.

El bloqueo y el spinner se reutilizan mediante `AgroEnvios`, sin duplicar su lógica ni agregar animaciones de éxito ficticio. Los errores de red permiten reintentar sin borrar contenido. El diálogo adapta altura y desplazamiento al teclado móvil, devuelve el foco al cerrar y respeta movimiento reducido. Sin JavaScript o sin soporte de diálogo, permanece el formulario completo y la validación final existente; la consulta previa no es obligatoria para el servicio.

Los errores de validación conservan el código oculto y los datos no secretos. Las contraseñas no se reflejan en el HTML y, ante un fallo interno del servidor, tampoco se refleja el código, conservando la protección anterior. El código no se almacena en localStorage, sessionStorage ni history; el fragmento del enlace sigue retirándose antes de cargar recursos externos y los secretos se limpian al abandonar/restaurar la página.

Archivos del flujo: `administracion/autorregistro.py` (formulario y comprobación de lectura, sin cambiar `registrar`), `autorregistro_views.py` (vista protegida) y `urls.py`; las dos plantillas `registration/registro_invitacion.html` normal y local; los fragmentos compartidos `registration/fragmentos/codigo_invitacion.html` y `modal_invitacion.html`; `static/administracion/css/codigo_invitacion.css` y `static/administracion/js/registro_invitacion.js`. Pruebas: `administracion/tests/tests_comprobacion_invitacion.py`, `tests_codigo_invitacion_ui.py` y `administracion/tests_responsivo.js`.

Verificación del ajuste compacto: **86 pruebas Django aisladas aprobadas**, incluidos códigos inválidos, caducados y consumidos, comprobación sin escrituras, CSRF/límite y consumo o caducidad entre pasos. La rama Mongo se comprobó con colección simulada que solo admite la consulta esperada; no se afirma haber probado esta operación nueva en Atlas. Edge con SQLite ficticia comprobó ausencia de X y tarjeta intermedia, clic exterior sin cierre, Escape y botón de cancelación al login, cancelación con petición pendiente y respuesta tardía, éxito sin redirección, pegado, teclado, cambio de invitación, error de conexión, un solo POST y spinner, movimiento reducido, confirmación real y formulario sin JavaScript. Se revisaron 320, 390, 768 y 1440 px, altura reducida por teclado y ambos temas, con plantilla normal y de demostración. No se hicieron pruebas contra Atlas ni cambios de modelos, migraciones o configuración.

En este ajuste cambiaron solo las dos plantillas de registro (normal/local), los fragmentos `modal_invitacion.html` y `codigo_invitacion.html`, el CSS y JavaScript del código, las pruebas de interfaz/comprobación y esta documentación. No se modificaron la vista, el servicio ni la ruta de comprobación del servidor.

Capturas del flujo actual compacto: [modal móvil](capturas/registro-compacto/modal-movil.png), [modal escritorio oscuro](capturas/registro-compacto/modal-escritorio-oscuro.png), [datos personales móvil](capturas/registro-compacto/datos-movil.png), [datos escritorio oscuro](capturas/registro-compacto/datos-escritorio-oscuro.png), [comprobación](capturas/registro-compacto/comprobando.png) y [error](capturas/registro-compacto/error.png).

Capturas anteriores del modal, conservadas como referencia: [modal móvil](capturas/registro-dos-pasos/modal-movil.png), [modal escritorio oscuro](capturas/registro-dos-pasos/modal-escritorio-oscuro.png).

Capturas de la presentación anterior, conservadas como referencia: [móvil claro](capturas/codigo-invitacion/movil-claro.png), [móvil oscuro](capturas/codigo-invitacion/movil-oscuro.png), [escritorio claro](capturas/codigo-invitacion/escritorio-claro.png), [escritorio oscuro](capturas/codigo-invitacion/escritorio-oscuro.png), [envío](capturas/codigo-invitacion/enviando.png) y [error](capturas/codigo-invitacion/error.png).

La ausencia de «Registrarme» después de reiniciar no depende de 0020: el botón exige ambos interruptores y los tres requisitos de privacidad. Las variables introducidas en PowerShell no se conservan en otra terminal. El modo local tampoco se activa por aplicar una migración.

Se reutilizan `agrokodit.settings`, la conexión habitual a **agrokodit_db**, el helper `agrokodit.demostracion_local` y las pantallas reales. No se utiliza SQLite, `settings_demostracion` ni `demostrar_registro`.

La revisión humana del aviso y de la política para **uso local exclusivo con datos ficticios** fue confirmada expresamente por el operador en esta sesión de trabajo. No es una revisión legal para tratar datos reales. El lanzador requiere indicarlo de forma explícita; no lo infiere del contacto ficticio ni modifica los bloqueos de los servicios.

Desde la raíz del proyecto, en la misma terminal que contiene las demás opciones locales que se quieran conservar, detener primero el runserver anterior con Ctrl+C y ejecutar:

```powershell
.\.venv\Scripts\python.exe -B herramientas\locales\iniciar_registro_local.py --politica-demostracion-revisada
```

Ese es el único comando de arranque. Usa el Python de `.venv`, fija `127.0.0.1:8000`, comprueba settings habituales, motor Djongo, destino efectivo `agrokodit_db` y restricciones locales antes de arrancar. El destino se obtiene de Django, sin modificar la URI ni confundir su base predeterminada o de autenticación con la base de trabajo. Si se habían seleccionado otros settings, se detiene. No contiene ni persiste credenciales; usa la conexión que ya lee el proyecto. Admite opcionalmente `--noreload` y `--nothreading` si eran las opciones del servidor anterior.

Solo para el proceso hijo configura `INVITACIONES_ACTIVAS=1`, `AUTORREGISTRO_ACTIVO=1`, `AGROKODIT_DEMOSTRACION_LOCAL=1`, responsable ficticio «Mi Empresa (Demostración)», contacto no operativo `privacidad@example.invalid` y la revisión explícita del aviso de demostración. Conserva las demás variables del operador, incluidas las de cosecha y reportes; no las habilita ni deshabilita por su cuenta. No modifica los valores compartidos, la terminal, perfiles, `.env` ni el entorno de otros servidores.

Abrir `http://127.0.0.1:8000/accounts/login/`. Debe aparecer «Registrarme» y conducir a `/registrarse/`. Estos GET anónimos no crean invitaciones ni cuentas. El aviso y la política siguen identificando los datos ficticios, el responsable ficticio, el contacto no operativo y que la demostración no acredita cumplimiento legal.

**La conexión sigue siendo la base principal.** Enviar el formulario público, generar invitaciones o iniciar sesión sí puede escribir en Atlas y requiere el alcance autorizado correspondiente. El lanzador no realiza esas operaciones, no ejecuta migraciones ni comprueba la integridad de Atlas. Las validaciones de RUT, contraseña, código, caducidad, consumo único, CSRF y almacenamiento del servicio permanecen intactas. No usar túneles ni publicar este servidor.

Para detener este modo, **Ctrl+C en la terminal del lanzador**. Sus variables no se guardan en la terminal. Si se quiere volver al modo habitual apagado, comprobar primero que la terminal no tenía interruptores habilitados manualmente y ejecutar el `runserver` normal. Cerrar la terminal dedicada tampoco elimina cuentas, invitaciones ni pendientes offline.

Las secciones siguientes conservan el procedimiento manual y las observaciones históricas. El bloqueo de metadatos de trabajador descrito en la revisión del 25/11 fue posteriormente corregido y verificado mediante autorización independiente; no debe repetirse aquella reparación ni usarse esa observación histórica como diagnóstico del botón actual.

El procedimiento vigente está en [Configuración y activación reversible](#configuración-y-activación-reversible). Las instrucciones de migración y ensayo conservadas más abajo documentan etapas anteriores: no repetirlas sobre bases ya migradas.

## Modelo y migración

`InvitacionTrabajador` conserva UUID propio, huella SHA-256 del código, RUT normalizado, emisor, cargo permitido, creación, caducidad, estado y datos de reserva/uso. El código original se genera con `secrets.token_urlsafe(32)` y solo se devuelve al emitir; no se guarda ni se incluye en la representación del modelo. No es el QR permanente del trabajador.

`0019_invitacion_trabajador` depende de `0018_reporte_jornada` y del modelo de usuarios. Solo crea la colección de invitaciones y sus índices únicos de `id` y `codigo_hash`, sin contadores propios, ALTER, rellenos de datos, modificaciones de cuentas ni cambios de cosechas. La relación con el emisor usa PROTECT en Django y omite constraints/índices de relación que producirían ALTER con Djongo. MongoDB no comprueba esa relación por sí mismo; se valida antes de emitir.

La migración ya fue aplicada y verificada según el resultado informado por el usuario. No repetirla ni crear otra migración para esta configuración.

## Servicios internos

- `emitir_invitacion(usuario=..., rut=..., vigencia=...)`: solo administrador activo o RR. HH.; devuelve `(invitacion, codigo)`. Vigencia predeterminada de 24 horas, configurable mediante un `timedelta` positivo. El RUT debe ser válido y no tener cuenta previa, incluso inactiva. Una colisión detectada genera otro código; el índice único impide aceptar duplicados concurrentes.
- `reservar_invitacion(codigo=..., rut=...)`: valida código/RUT y cambia PENDIENTE a EN_PROCESO en una operación condicional atómica. Devuelve `(invitacion_id, reserva_uuid)` para el servicio de registro futuro. Solo un intento puede ganar; la reserva es interna y no concede permisos de usuario.
- `confirmar_uso(invitacion_id=..., reserva_uuid=...)`: cambia EN_PROCESO a UTILIZADA únicamente con la reserva correcta y antes de caducar. Un segundo uso o una reserva diferente se rechazan, conservando la primera fecha. Este servicio todavía no crea ni activa cuentas.

El cargo de esta primera versión es exclusivamente Temporero/a; no se asignan cuartel, cuadrilla, permisos administrativos ni condiciones laborales al emitir. La invitación queda vinculada al RUT, pero su entrega debe hacerse a la persona identificada previamente por RR. HH. El código por sí solo no demuestra identidad.

Una reserva no se libera automáticamente ante error o caducidad. Un fallo de conexión después del cambio atómico puede dejar EN_PROCESO: conservarlo para revisión, sin regenerar cuentas ni devolverlo a PENDIENTE automáticamente. La recuperación y el enlace con el alta de cuentas se implementarán en la siguiente etapa. El futuro registro debe crear una cuenta inicialmente inactiva, conservar sus índices únicos y tratar los fallos parciales de Djongo sin confiar en rollback.

Los servicios verifican colección, metadatos e índices antes de escribir. No inicializan almacenamiento faltante. La interfaz nueva solo llama a estos servicios tras comprobar permiso, habilitación y almacenamiento. El alta directa sigue funcionando aunque 0019 aún no esté aplicada. No se registró el modelo para edición directa en Django Admin.

## Interfaz privada de generación y consulta

Administrador y Recursos Humanos acceden a **Invitaciones** desde su navegación o desde **Personal y Trabajadores**. En `/invitaciones/`, una vez habilitada la función, introducen el RUT y generan una invitación de 24 horas. El servicio existente valida identidad vinculada, cuenta previa, emisor y cargo fijo Temporero/a; la pantalla no permite elegir permisos, cargo, emisor o caducidad mediante POST.

El código solo aparece en la respuesta del POST que lo creó, con botón **Copiar código**. No se coloca en URL, sesión, mensajes, cookies, IndexedDB o almacenamiento web. Las respuestas usan `no-store` y `no-referrer`; el script retira el código al abandonar la página o restaurarla desde la caché de navegación. El listado nunca consulta ni muestra la huella o la reserva. El portapapeles solo se escribe por petición del usuario. Si el navegador deniega copiar, permite seleccionar el texto para copia manual.

Tras copiar, **Listo, volver al listado** hace una consulta GET, sin recuperar ni regenerar el código. Una nueva emisión es una nueva invitación; no se ofrece recuperación del secreto anterior. El botón evita dobles envíos en la misma página mientras se tramita el formulario; no se presenta como garantía de idempotencia entre emisiones concurrentes. El uso único del código continúa protegido por los servicios atómicos.

El listado está paginado y muestra RUT, creación, caducidad y estado: Pendiente, Utilizada, Vencida, En proceso/En revisión o Revocada. La caducidad se calcula al leer, sin actualizar estados ni eliminar registros. Las fechas se muestran en `America/Santiago`. Se mantiene la misma autorización de gestores del panel de personal; temporeros, planilleras y jefes no pueden consultar ni generar invitaciones.

### Habilitación pendiente en producción

La interfaz está **apagada por defecto**. Ahora `settings.py` lee explícitamente las variables de entorno descritas al final. La generación privada usa `INVITACIONES_ACTIVAS`; el autorregistro requiere además `AUTORREGISTRO_ACTIVO`, responsable/contacto completos, política disponible y confirmación manual de revisión. Estos parámetros no habilitan reportes PDF.

Sin habilitación, el acceso autorizado muestra un aviso y no consulta la colección de invitaciones. Con habilitación pero esquema/índices incompletos, el servidor bloquea la emisión; no crea almacenamiento ni intenta reparaciones. Las cuentas no autorizadas se rechazan antes de comprobar el esquema. No habilitar esta interfaz sobre producción hasta completar su integración.

Para verla sin poner en riesgo Atlas, desde la raíz:

```powershell
.\.venv\Scripts\python.exe -B herramientas/locales/previsualizar_planillera.py --invitaciones --recursos-humanos
```

La herramienta indica las cuentas ficticias y sirve Django en `http://127.0.0.1:8001`. Utiliza SQLite en memoria y configuración independiente; no es la aplicación conectada a Atlas. Iniciar como administrador o RR. HH. y abrir **Invitaciones**. Se pueden probar RUT válidos que no correspondan a las cuentas ficticias ya creadas. Al detener el proceso desaparecen sus datos.

## Comprobaciones locales

```powershell
.\.venv\Scripts\python.exe -B herramientas/locales/previsualizar_planillera.py --test
```

El ejecutor local configura SQLite en memoria y bloquea conexiones de red; no carga `settings.py` ni `datos.py` principales. La suite descubre `administracion/tests/tests_invitaciones.py` automáticamente. Comprueba códigos aleatorios/huellas, permisos, RUT y cuentas existentes, caducidad, colisiones, estados, índice único, aplicación local de 0019 y conservación del alta actual sin su colección. Recopila y traduce el SQL real con Djongo 1.3.7 y MongoDB simulado para comprobar que solo crea la colección prevista, sin ALTER. También compara el modelo nuevo con su estado de migración.

Las pruebas de concurrencia lanzan varios hilos sobre un MongoDB simulado con actualización atómica: solo una reserva y un consumo pueden completarse. No sustituyen el ensayo real que el usuario confirmó después. Las pruebas locales de interfaz verifican permisos de ambos gestores, CSRF, rechazo de campos privilegiados, RUT/cuentas existentes, estados sin escrituras, paginación sin JOIN ni consulta de huellas, fallos seguros y código ausente de sesión, cabeceras y consultas posteriores.

La prueba de navegador reutiliza el ejecutor existente y levanta exclusivamente la demo SQLite; no permite combinar su modo con el servidor real:

```powershell
node administracion/tests_responsivo.js --solo-invitaciones
```

Comprueba rutas Django, RUT inválido, creación, copia, retirada del código al salir y consulta posterior; tamaños 320/390/768/1440 y temas claro/oscuro. Los datos y los códigos son ficticios. Requiere Edge instalado; en entornos restringidos puede necesitar permiso para iniciar el navegador.

## Ensayo protegido de 0019: procedimiento y resultado informado

El usuario confirmó `ENSAYO 0019 CORRECTO`. Los comandos siguientes documentan el procedimiento preparado; no repetirlos automáticamente sobre el ensayo ya completado. La revisión previa exige ausencia de 0019 y, por diseño, rechazará esa colección ahora existente. No borrar nada para forzar otra ejecución.

Se ampliaron los modos independientes del ejecutor existente. Desde la raíz del proyecto, en la terminal PowerShell con `AGROKODIT_ENSAYO_HOST`, `AGROKODIT_ENSAYO_USER` y `AGROKODIT_ENSAYO_PASSWORD` ya configuradas y `DJANGO_SETTINGS_MODULE` vacío:

```powershell
# Primer paso: solo lectura, sin preparar esquema ni escribir archivos o datos.
.\.venv\Scripts\python.exe -B probar_migraciones_atlas.py --revisar-0019
```

Esta revisión exige Python de `.venv`, Django 3.1.12 y Djongo 1.3.7; usa exclusivamente la configuración independiente de ensayo, TLS y `agrokodit_ensayo`. Verifica identidad y privilegios efectivos, rechazando acceso a otras bases o recursos globales. No importa configuraciones principales ni las de la antigua base de pruebas. El estado actual de Atlas no se comprobó durante esta preparación.

Comprueba la equivalencia posterior a 0018 mediante archivos y lecturas: colecciones, campos, tipos obtenidos del backend Djongo, índices completos, UUID/QR lógicos, relaciones y contadores. También exige reportes confirmados e íntegros del ensayo anterior y su administrador ficticio activo. No exige conteos históricos fijos ni recalcula pagos; tampoco genera PDF o reconstruye cierres. Rechaza colecciones o metadatos parciales de 0019, historial `django_migrations`, datos en colecciones ajenas y dependencias incompletas. Captura de nuevo datos y permisos para detectar cambios durante la revisión; no bloquea escrituras de otras terminales.

Resultados de revisión: `LISTO PARA ENSAYO` (0), `NO LISTO` (1) o `NO SE PUDO VERIFICAR` (2), con motivos sin documentos, códigos, RUT, usuarios, UUID ni URI en claro. No intenta reparaciones ni inicia el ensayo automáticamente.

**Solo después de revisar el resultado y autorizar escrituras por separado**, el comando preparado es:

```powershell
.\.venv\Scripts\python.exe -B probar_migraciones_atlas.py --solo-0019
```

Antes de escribir repite todas las comprobaciones de lectura, identidad y permisos. Aplica exclusivamente la operación de creación de 0019, sin repetir 0011–0018 ni registrar historial ficticio. Verifica colección vacía, metadatos sin contador y los tres índices previstos: `_id`, `id` único y `codigo_hash` único, completos y sin filtros parciales. Compara exactamente todos los documentos e índices anteriores; solo se añade el metadato nuevo de invitaciones.

Después reutiliza, sin modificarlo, el administrador ficticio de 0018. Crea exactamente dos invitaciones para RUT de prueba generados y sin cuenta previa; no crea usuarios, perfiles, cosechas, bines ni reportes, ni avanza contadores anteriores. Dos llamadas simultáneas a los servicios usan conexiones Django independientes; cada una vuelve a verificar su destino y permisos antes de reservar. Solo una puede reservar y confirmar. No son peticiones HTTP: aún no existen endpoints públicos de registro. Comprueba rechazo de otro RUT, caducidad real de una invitación de un segundo, reutilización y una inserción duplicada que debe rechazar el índice único. El ensayo no crea todavía cuentas de trabajadores; valida únicamente la base de invitaciones.

Al terminar compara de nuevo todos los datos anteriores, incluidos cosechas, tarifas históricas, cuentas, reportes y metadatos/contadores. No usa el comparador permisivo de altas de otros ensayos: no admite cambios en ningún documento previo. Los PDF permanecen desactivados en este proceso y no se modifica la configuración del servidor principal.

Mantener la base de ensayo sin otras escrituras durante ambos comandos. Si falla, puede quedar la colección nueva o alguna invitación ficticia; conservar el estado y diagnosticar antes de decidir otro intento. No borrar, recrear, restaurar automáticamente, repetir migraciones ni usar `--fake`. El modo de revisión se detendrá si detecta esa 0019 parcial o ya creada. Esta preparación no autoriza ejecutar ninguno de los comandos contra Atlas.

Pruebas locales del ejecutor y regresión de 0018, sin red ni credenciales reales:

```powershell
.\.venv\Scripts\python.exe -B -m unittest pruebas.tests_ensayo_0019 tests_ejecutor_migraciones.Revision0018Tests tests_ejecutor_migraciones.Ensayo0018Tests
```

La etapa de autorregistro ya está implementada y fue ensayada según informó el usuario. Su habilitación en el servidor normal continúa pendiente de los requisitos y la autorización siguientes.

## Configuración y activación reversible

### Qué lee el servidor normal

| Variable | Por defecto | Uso |
|---|---|---|
| `INVITACIONES_ACTIVAS` | `0` | Generación y consulta privada de invitaciones. |
| `AUTORREGISTRO_ACTIVO` | `0` | Solicitud de apertura del registro público. |
| `PRIVACIDAD_RESPONSABLE` | Vacío | Nombre real de la entidad responsable; AgroKODIT no se asigna automáticamente como responsable. |
| `PRIVACIDAD_CONTACTO` | Vacío | Correo o canal real de consultas sobre datos. |
| `PRIVACIDAD_POLITICA_REVISADA` | `0` | Confirmación manual de que se completó y revisó la política. |

Solo `1` o `true`, sin distinguir mayúsculas y admitiendo espacios exteriores, se convierten en `True`. Cualquier otro texto queda desactivado. Responsable y contacto se recortan; no tienen valores legales ficticios por defecto.

El botón y la ruta requieren ambos interruptores, los dos textos completos, revisión explícita y la plantilla de política existente y válida. Una petición directa al registro se rechaza con 503 si falta un requisito. Completar las variables no certifica cumplimiento legal: el sistema no puede comprobar que el nombre/contacto sean reales ni que el contenido sea jurídicamente suficiente.

La política actual (`administracion/templates/registration/privacidad.html`) todavía debe completarse con la entidad y canal reales, finalidades y bases de tratamiento revisadas, plazos y criterios de conservación, proveedores efectivos y procedimiento de atención de solicitudes. Revisar también destinatarios o transferencias aplicables al despliegue real. El propio documento señala estos pendientes; no marcar la revisión hasta resolverlos. Si cambia la política, retirar la confirmación y revisarla nuevamente. No usar los datos `example.invalid` de las pruebas para operar con personas reales.

### Runserver habitual con datos ficticios: preparación local reversible

`manage.py runserver` utiliza la configuración normal y **la base principal de Atlas**, no SQLite. Crear una invitación, completar un autorregistro o utilizar otras operaciones de gestión escribe en esa base, aunque los nombres y RUT sean ficticios. Mostrar el login, la política o el formulario público mediante GET no crea invitaciones ni cuentas. Iniciar sesión también puede actualizar sesiones y la fecha de último acceso; no utilizarlo como una comprobación estricta de solo lectura.

La opción nueva `AGROKODIT_DEMOSTRACION_LOCAL=1` únicamente selecciona la presentación de demostración y restringe los hosts. No cambia la conexión, cargos, permisos, los cinco requisitos, su revisión manual ni los interruptores. No activa PDF. Sin esa opción, las plantillas y configuración normales permanecen iguales.

Solo se admite `manage.py runserver` con `DEBUG=True`, dirección por defecto o `127.0.0.1`/`localhost`; se admiten puertos locales válidos, `--noreload` y `--nothreading`. Se rechazan `0.0.0.0`, direcciones de red, IPv6, WSGI/Gunicorn, comandos distintos y opciones no previstas. Retirar la variable antes de ejecutar verificadores u otros comandos. No utilizar túneles ni exponer este servidor de desarrollo a Internet.

**Bloqueo observado en la revisión de solo lectura del 25/11/2026:** se verificaron destino, identidad, privilegios limitados, estructura de 0019 e índices únicos de cuentas/invitaciones. El servicio de autorregistro rechazó los metadatos de `administracion_trabajador` en `__schema__`: existe `id: long`, mientras faltan las entradas de `rut: string` y `usuario_id: int` esperadas por el modelo actual. Son diferencias de los metadatos, no una afirmación de pérdida de esos campos en los documentos. Los metadatos de `auth_user` coincidieron. No se reparó ningún dato ni se completó una prueba de transacción en la principal. Un intento inicial falló por DNS; el posterior sí permitió esas lecturas.

**No habilitar altas todavía.** Hace falta diagnosticar esa diferencia con las migraciones y los documentos actuales, acordar cualquier corrección y verificarla mediante un procedimiento autorizado. No eliminar `id`, reconstruir metadatos, relajar el servicio ni marcar el sistema como listo automáticamente. También siguen pendientes de explicación las [diferencias históricas de integridad](REVISION_INTEGRIDAD_0019.md). La presentación del botón comprueba configuración, no certifica la integridad del almacenamiento.

Preparación sin habilitar invitaciones ni autorregistro, en una PowerShell nueva dedicada al servidor local:

```powershell
$env:AGROKODIT_DEMOSTRACION_LOCAL = '1'
$env:PRIVACIDAD_RESPONSABLE = 'Mi Empresa (Demostración)'
$env:PRIVACIDAD_CONTACTO = 'privacidad@example.invalid'
$env:INVITACIONES_ACTIVAS = '0'
$env:AUTORREGISTRO_ACTIVO = '0'
$env:PRIVACIDAD_POLITICA_REVISADA = '0'
.\.venv\Scripts\python.exe -B manage.py runserver
```

Abrir `http://127.0.0.1:8000/accounts/login/` y `/privacidad/` sin iniciar sesión ni enviar formularios: el login identifica el entorno de demostración y la política reutiliza el aviso de datos ficticios. «Registrarme» sigue oculto mientras falte cualquiera de los cinco requisitos.

**Paso futuro, no autorizado para escrituras todavía:** después de resolver el almacenamiento, revisar expresamente el aviso de pruebas y autorizar aparte las altas ficticias en Atlas, detener el servidor con Ctrl+C. En esa misma PowerShell, mantener las variables anteriores de entorno/responsable/contacto y ejecutar:

```powershell
# Solo después de leer y confirmar personalmente el aviso y el uso exclusivo de datos ficticios.
$env:PRIVACIDAD_POLITICA_REVISADA = '1'
$env:INVITACIONES_ACTIVAS = '1'
$env:AUTORREGISTRO_ACTIVO = '1'
.\.venv\Scripts\python.exe -B manage.py runserver
```

Esta confirmación manual en modo demostración se refiere únicamente al aviso para pruebas; no es una revisión jurídica ni habilita el tratamiento de datos reales. No asignarla automáticamente en el código ni utilizar los contactos ficticios para un despliegue real. El registro, RUT, CSRF, contraseñas, caducidad, uso único y transacciones continúan controlados por los mismos servicios.

Las variables `$env:` afectan esta PowerShell y sus procesos hijos nuevos. No modifican servidores ya iniciados ni otras terminales; no usar `setx`, perfiles de PowerShell, archivos `.env` o configuración del sistema para persistir esta activación. Un proceso hijo que herede el modo local no podrá arrancar con otro tipo de servidor, pero los indicadores no sustituyen el control del equipo o del entorno de despliegue.

Para desactivar, detener el servidor y ejecutar en la misma terminal:

```powershell
$env:INVITACIONES_ACTIVAS = '0'
$env:AUTORREGISTRO_ACTIVO = '0'
$env:PRIVACIDAD_POLITICA_REVISADA = '0'
$env:AGROKODIT_DEMOSTRACION_LOCAL = '0'
Remove-Item Env:PRIVACIDAD_RESPONSABLE -ErrorAction SilentlyContinue
Remove-Item Env:PRIVACIDAD_CONTACTO -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe -B manage.py runserver
```

No se borran cuentas, invitaciones, asignaciones ni pendientes offline. Para esta preparación se cambió únicamente la configuración optativa, su helper de presentación, la indicación condicional del login, las pruebas y esta documentación. No se ejecutaron los bloques de activación ni se inició el servidor normal desde las herramientas.

Comprobaciones locales de esta preparación: 56 pruebas específicas y 440 pruebas Django completas aprobadas en SQLite aislada, con red, DNS y clientes Mongo bloqueados durante la suite. Se verificó que falte cualquiera de los cinco requisitos mantiene el bloqueo, la presentación de demostración no cambia la política normal, los hosts externos se rechazan y el modo local no admite otros servidores/comandos. Esas pruebas no sustituyen la condición de metadatos pendiente de Atlas.

### 1. Verificación previa: únicamente lecturas de Atlas, con autorización

No se ejecutó esta conexión durante la preparación. Detener primero el servidor normal y, desde su PowerShell, mantener las funciones apagadas:

```powershell
$env:INVITACIONES_ACTIVAS = '0'
$env:AUTORREGISTRO_ACTIVO = '0'
$env:PRIVACIDAD_POLITICA_REVISADA = '0'
.\.venv\Scripts\python.exe -B verificar_integracion_0016.py --etapa 19 --despues --referencia .\referencia_pre0019_actual.json
```

Este comando solo lee MongoDB: comprueba destino `agrokodit_db`, identidad y privilegios efectivos limitados, historial/estructura de 0019 y conservación respecto de la referencia. No aplica migraciones ni corrige datos o índices. Mantener los PDF apagados: el verificador lo exige, y estas variables no cambian su estado.

**Límite del verificador histórico:** espera invitaciones y reportes vacíos, y datos anteriores compatibles con la referencia. Si ya hay invitaciones o cambios posteriores legítimos, detenerse para diagnosticar con lecturas; no borrar datos ni alterar referencias para forzar un resultado correcto. No reutilizarlo como verificador general después de registrar cuentas nuevas.

Este control no prueba nuevas transacciones ni sustituye las comprobaciones de índices/metadatos y contador de cuentas que hace el servicio antes del alta. El ensayo MongoDB real ya fue informado como correcto; no se repite ni se presume una prueba de escritura en producción a partir de este comando de lectura.

### 2. Completar privacidad y autorizar la activación

Revisar el archivo de política y el canal real antes de continuar. Si el sistema se expondrá a Internet, revisar también HTTPS, `DEBUG=False`, cookies/CSRF y el límite de intentos: la caché predeterminada es por proceso, por lo que un despliegue con varios procesos necesita una protección coordinada. Estos aspectos no se cambian automáticamente en esta tarea.

**Solo tras autorizar la activación**, configurar en la misma PowerShell que iniciará Django:

```powershell
$env:PRIVACIDAD_RESPONSABLE = Read-Host 'Nombre real de la entidad responsable'
$env:PRIVACIDAD_CONTACTO = Read-Host 'Canal real de privacidad'
$env:PRIVACIDAD_POLITICA_REVISADA = '1'
$env:INVITACIONES_ACTIVAS = '1'
$env:AUTORREGISTRO_ACTIVO = '1'
.\.venv\Scripts\python.exe -B manage.py runserver 127.0.0.1:8000
```

El servidor normal conecta a la base principal; no es la demo SQLite. Cambiar variables en otra terminal o después de iniciar un proceso no modifica ese proceso: detener y reiniciar desde la terminal configurada. No persistirlas con `setx` para esta primera prueba controlada.

### 3. Comprobar primero la interfaz; autorizar aparte las escrituras

Abrir una sesión anónima en `http://127.0.0.1:8000/accounts/login/`: debe aparecer «Registrarme». Abrir el formulario y la política no consume códigos ni crea cuentas. Confirmar también que el login normal funciona.

Generar una invitación y completar un alta **sí escribe en producción**: requiere autorización posterior y una identidad/cuenta de prueba acordada. Entonces comprobar una sola cuenta Temporero/a sin privilegios, invitación utilizada una vez, rechazo de reutilización y etiqueta «Pendiente de asignación» en RR. HH. No asignar cuartel automáticamente ni utilizar datos personales reales sin haber completado la preparación anterior.

### 4. Desactivar de forma reversible

Detener el servidor, ejecutar en su misma PowerShell y volver a iniciarlo:

```powershell
$env:AUTORREGISTRO_ACTIVO = '0'
$env:INVITACIONES_ACTIVAS = '0'
$env:PRIVACIDAD_POLITICA_REVISADA = '0'
.\.venv\Scripts\python.exe -B manage.py runserver 127.0.0.1:8000
```

El botón desaparece y GET/POST de autorregistro quedan bloqueados. No se borran cuentas, invitaciones ni historial; tampoco se revierte una cuenta ya creada. El login habitual continúa disponible. Una futura reactivación exige revisar nuevamente los requisitos.

### Pruebas y demostración sin Atlas

Para mostrar el recorrido completo mediante `manage.py`, sin depender del previsualizador, usar la [demostración local de registro](DEMOSTRACION_REGISTRO.md). Incluye el comando único, cuentas ficticias de RR. HH./Administrador, política marcada como pruebas y el recorrido hasta «Pendiente de asignación». Las [diferencias de integridad de 0019](REVISION_INTEGRIDAD_0019.md) se documentan por separado y no se corrigen desde la demo.

El ejecutor local conserva su configuración independiente, SQLite en memoria y privacidad marcada como ficticia. Su revisión explícita solo se habilita dentro de esa demo, no en `agrokodit/settings.py`:

```powershell
.\.venv\Scripts\python.exe -B herramientas/locales/previsualizar_planillera.py --invitaciones --autorregistro --recursos-humanos
```

Usar únicamente `http://127.0.0.1:8001` en una ventana privada dedicada. Al detener el proceso desaparecen los datos ficticios. El ensayo protegido también declara su política ficticia solo dentro de su contexto de prueba; no modifica los parámetros del servidor normal.
