# Arranque, sesión y redirecciones

## Diagnóstico del 29 de noviembre de 2026

| Hallazgo | Evidencia y alcance |
| --- | --- |
| Arranque sin el modo local de registro | El proceso en `127.0.0.1:8000` era el runserver de este proyecto. GET anónimos: login sin «Registrarme» ni identificación de demostración; `/registrarse/` devolvía 503. Con el lanzador, ambos formularios devuelven 200 y aparece el botón. No depende de 0020. |
| Recuperación de pantallas privadas | `inicio` no aplicaba `never_cache`. El código de QR mostraba un error ante 401 sin llevar al login. Se añadieron cabeceras privadas y comprobación de sesión al restaurar o volver a una pestaña. Las respuestas de API y las páginas privadas no entran al caché del service worker. |
| Cookies compartidas con otros proyectos | Antes se utilizaban `sessionid` y `csrftoken`, también predeterminadas en el restaurante. Los puertos no separan cookies. La interferencia se reprodujo de forma aislada; no se leyó el navegador habitual para atribuirle esa causa concreta. Ahora AgroKODIT usa `agrokodit_sessionid` y `agrokodit_csrftoken`. |
| Cuenta sin perfil | El inicio podía mostrar la estructura del Temporero aunque no existiera un trabajador o su cargo no fuera reconocido. Ese caso se reprodujo con una cuenta ficticia y ahora muestra una explicación, sin QR incompleto ni privilegios nuevos. No se afirma que fuera la situación de la cuenta habitual. |
| Parámetro `next` | Se conservan destinos seguros y autorizados. Se incorporaron Mi actividad y Mi QR para Temporero; login/logout, acciones POST y perfiles ajenos siguen excluidos. |

La identidad real se comprueba en `/sesion/estado/`, sin renovarla, escribir la sesión ni devolver RUT, nombre o QR. Si otra pestaña cambió de cuenta, se abandona el documento anterior y se abre el panel que indica Django. Una pantalla pública offline tiene `data-publica="si"` y no demuestra autenticación; conserva solamente las funciones offline previamente autorizadas.

**Recordar sesión:** marcada configura 86.400 segundos; desmarcada conserva `set_expiry(0)`, cookie de sesión sin fecha persistente. No se amplió ningún plazo. El cierre o la restauración de cookies de sesión también depende del navegador; una pestaña que sigue abierta no equivale a cerrar el navegador. En el Edge aislado ensayado, cerrar y reabrir sin marcar llevó al login y marcarla conservó la sesión válida. No se atribuye el fallo habitual a «24 horas».

`localhost` y `127.0.0.1` son hosts diferentes para cookies y almacenamiento; los service workers e IndexedDB también se separan por origen, incluido el puerto. Usar siempre la misma dirección. No trasladar ni borrar almacenamiento para intentar arreglarlo.

## Inicio reproducible

Desde la raíz de AgroKODIT, detener antes el servidor anterior con Ctrl+C. Conservar la misma terminal si contiene otras variables locales que se necesitan:

```powershell
.\.venv\Scripts\python.exe -B herramientas\locales\iniciar_registro_local.py --politica-demostracion-revisada
```

Abrir `http://127.0.0.1:8000/accounts/login/`. El lanzador existente está dentro del repositorio, usa `agrokodit.settings` y `agrokodit_db`, sin SQLite de demostración ni archivos de TEMP. Habilita el registro solo para el proceso hijo, con el aviso y la política ficticios cuya revisión humana se confirmó previamente. No configura datos legales reales ni elimina las comprobaciones de disponibilidad, privacidad, RUT, contraseña, CSRF o invitación. Los valores compartidos de invitaciones y autorregistro siguen apagados por defecto.

Detener con Ctrl+C. Ejecutar `manage.py runserver` sin las variables optativas no habilita «Registrarme» por sí mismo. Ver [Invitaciones](INVITACIONES.md) para la activación y desactivación.

La separación de cookies requiere volver a iniciar sesión una vez en AgroKODIT. No se borran cookies ajenas, sesiones guardadas en MongoDB, IndexedDB, pendientes ni UUID. Si la PWA ofrece una actualización, usar su botón después de conservar los formularios; no reinstalar ni vaciar almacenamiento. La comprobación de sesión conserva los borradores de Planillera antes de abandonar su pantalla y deja la cola intacta ante errores. Para recuperar la cola se debe autenticar su misma cuenta.

Generar invitaciones, registrar cuentas o iniciar sesión puede escribir en la base habitual. En esta revisión normal solo se hicieron GET anónimos nuevos. No se enviaron formularios a Atlas, aplicaron migraciones ni cambiaron credenciales, permisos o SECRET_KEY.

## Arranque local con conexiones de 60 segundos

Desde el 3 de diciembre de 2026 existe un lanzador independiente del modo de
registro de demostración. Conservar la terminal que contiene las variables
habituales y detener primero el servidor anterior con Ctrl+C:

```powershell
.\.venv\Scripts\python.exe herramientas\locales\iniciar_local.py
```

Abrir `http://127.0.0.1:8000/`. El lanzador utiliza el mismo intérprete con el que
se ejecuta, las rutas absolutas del proyecto y su raíz como directorio de trabajo.
Si se invoca desde otra carpeta, proporcionar las rutas absolutas del intérprete
y del lanzador. No depende de archivos de TEMP ni guarda credenciales.

Solo establece estas variables en una copia del entorno del proceso hijo:

| Variable | Valor en el hijo |
| --- | --- |
| `AGROKODIT_CONN_MAX_AGE` | `60` |
| `AGROKODIT_DIAGNOSTICO_TIEMPOS` | `0` |
| `AGROKODIT_COMPARAR_CONEXIONES` | `0` |

Diagnóstico y comparación quedan apagados aunque estuvieran activados en la
terminal. Las otras variables se heredan sin cambios: no habilita invitaciones,
autorregistro ni PDF, ni confirma una revisión de privacidad. Si el operador ya
tenía configuradas esas opciones, conserva sus valores. Este lanzador no sustituye
las comprobaciones del registro ni ejecuta migraciones; arranca el runserver
habitual, limitado a `127.0.0.1:8000`.

PowerShell y la configuración compartida no se modifican. La preferencia se
conserva al utilizar este comando en cada arranque. Ctrl+C detiene la ejecución;
el lanzador devuelve `130` si recibe `KeyboardInterrupt` y, cuando el hijo termina
normalmente, propaga su código de salida sin reintentarlo.

Para revertir, detener con Ctrl+C y ejecutar desde la raíz:

```powershell
Remove-Item Env:AGROKODIT_CONN_MAX_AGE -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe manage.py runserver
```

Retirar esa variable es necesario solo si estaba configurada previamente en la
terminal; el lanzador no la añade a PowerShell. El valor compartido sigue siendo
`0`. El arranque temporalmente muestra la línea `[Comparacion local]` con el valor
efectivo; ese texto por sí solo no activa el modo de comparación ni genera su JSON.

Verificación específica, sin importar settings ni iniciar Django:

```powershell
.\.venv\Scripts\python.exe -B pruebas\tests_arranque_local.py -v
```

Las pruebas usan entornos ficticios y subprocesos con una copia exacta del lanzador
y un `manage.py` de prueba fuera del proyecto. Comprueban el entorno del hijo,
aislamiento respecto al padre, rutas desde otra carpeta, loopback, intérprete y
códigos de salida. Ctrl+C se verifica simulando `KeyboardInterrupt`; no sustituye
una comprobación interactiva de la terminal de Windows. No prueban conexiones ni
rendimiento de Atlas.

## Comprobaciones y límites

Resultado final: **48 pruebas Django específicas y 12 del lanzador aprobadas**. Los tres escenarios Edge listados al final pasaron: sesiones, instalación nueva e instalación anterior. También pasó el ensayo del service worker sin red. En el servidor habitual, tras reiniciarlo el operador desde su misma terminal, se verificaron por GET anónimos el login y el formulario de registro (200), la política ficticia, el estado sin sesión (401) y las redirecciones a login desde `/`, `/historial/` y `/planillera/`. El puerto 8000 estaba enlazado exclusivamente a `127.0.0.1`.

- Pruebas Django aisladas de sesión, roles, `next`, caducidad efectiva, cookies, privacidad, QR, bloqueo del registro y PWA; pruebas del lanzador sin importar credenciales.
- Edge con perfil ficticio: sesión válida/caducada en SQLite, recordar/no recordar, logout, Atrás, recarga, cierre y reapertura; otra cuenta en otra pestaña y paneles de los cinco roles. No se usaron cookies ni sesiones habituales.
- PWA existente en Edge: instalación anterior, actualización, cierre completo, arranque y recarga offline, conservación de pendiente/UUID y sincronización en SQLite. También se verifica la preparación de una instalación nueva.
- El primer pase amplio detectó dos pruebas antiguas de `tests_offline.py`/`tests_planillera.py` que todavía simulan `Tarifa.objects.get_or_create`, sustituido por el resolver de 0020. No son errores atribuidos al cambio de sesión y no se alteró el servicio de cosechas para hacerlas pasar. Su actualización queda pendiente.
- No se reprodujo el estado exacto del navegador personal, una restauración específica de su sistema operativo ni el antiguo error Android «tunnel». No se extrajeron sus cookies, tokens, sesiones o entorno. Las pruebas de Edge no sustituyen una comprobación en Android real.

Comandos de navegador con servidor SQLite ficticio y perfil nuevo:

```powershell
node administracion/tests_responsivo.js --solo-sesiones
node administracion/tests_responsivo.js --solo-arranque
node administracion/tests_responsivo.js --solo-arranque-actualizacion
node pruebas/tests_preparacion_pwa.js
```

Los archivos temporales de estos ensayos son únicamente resultados de prueba; el arranque habitual no depende de ellos.

## Archivos de esta corrección

- Configuración y rutas: `agrokodit/settings.py`, `agrokodit/urls.py`, `administracion/urls.py`.
- Servidor: `administracion/sesion_views.py` (nuevo), `login_views.py`, `permisos.py` y `views.py`.
- Interfaz: `static/administracion/js/sesion.js` (nuevo), `mi_qr.js`, `jornada_offline.js` y `static/administracion/pwa/service-worker.js`; plantillas `administracion/pwa_head.html`, `base.html`, `planillera.html`, `cuenta_sin_perfil.html` (nueva) y `registration/login.html`.
- Pruebas: `administracion/tests/tests_sesiones.py` (nuevo), `administracion/tests_responsivo.js` y la opción exclusiva `--sesiones` de `herramientas/locales/previsualizar_planillera.py`. La ruta que caduca sesiones ficticias solo se instala con esa opción y SQLite en memoria; no existe en el servidor habitual.
- Documentación: este archivo y el enlace desde `INVITACIONES.md`. Se reutilizó `herramientas/locales/iniciar_registro_local.py` sin cambiar sus cinco requisitos ni sus variables de activación.
