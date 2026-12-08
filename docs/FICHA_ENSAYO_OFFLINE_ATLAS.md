# Ficha: una entrega offline, una sincronización efectiva

**Estado: objetivo principal verificado en un recorrido nuevo de agrokodit_ensayo, con limitación de evidencia del JSON de reintento.** El detalle del resultado consta al final. No constituye una prueba de concurrencia, carga ni de la base principal.

**Intento anterior interrumpido:** se conservan una entrega ficticia pendiente en el perfil original y su respaldo privado. Las lecturas comunicadas dieron 0 registros para aquel UUID. El servidor se reinició con otra clave antes de sincronizar; no se recuperó la clave anterior. No alterar esa entrega ni contarla como un recorrido válido. El recorrido nuevo usa otro UUID y el perfil web-v1; no se importó el respaldo anterior.

## Condiciones de entrada — detenerse si falta alguna

- [ ] Autorizar escrituras y registrar fecha, revisión/cambios locales, versiones Python/Django/Djongo/PyMongo, navegador y MongoDB.
- [ ] Destino exclusivo **`agrokodit_ensayo`**, documentado en [EJECUTOR_MIGRACIONES.md](EJECUTOR_MIGRACIONES.md) e [INVITACIONES.md](INVITACIONES.md). Con variables privadas de ensayo, ejecutar posteriormente `.\.venv\Scripts\python.exe -B probar_migraciones_atlas.py --verificar-conexion`. Exigir identidad/permisos correctos; no ejecutar `--ejecutar`, `--solo-*` ni migraciones. Su disponibilidad actual no se comprobó aquí.
- [ ] Arranque web protegido preparado en `herramientas/locales/iniciar_ensayo_offline.py`, **probado sin red, todavía no ejecutado contra Atlas**. Exige credenciales exclusivas, sesiones/CSRF y verificación de su propia conexión. Solo escucha en `http://127.0.0.1:8011`; se detiene si el puerto está ocupado. No usar el `runserver` habitual, `settings_pruebas.py` ni las demos SQLite como sustitutos.
- [ ] Comprobar por lectura esquema/metadatos/índices actuales, incluidas tarifas de 0020 si intervienen. Conservar ensayos anteriores; no limpiar ni repetir migraciones.
- [ ] Datos ficticios: Planillera y Temporero activos/autorizados, predio→huerto CAPACHO con tarifa válida→cuartel y asignaciones compatibles. Modalidad individual, Temporero sin cuadrilla; sin entrega reciente que bloquee el intervalo ni actividad concurrente. Confirmar que las cuentas permiten login.

**Escrituras previstas:** preparación de ficticios autorizada; sesiones/`last_login`; cosecha, posible tarifa automática y control de última entrega. Incluir trazabilidad si ya está activa; no activar trazabilidad, invitaciones ni PDF para esta ficha.

## Arranque web protegido — preparado, no ejecutar en esta etapa

Tras autorizar la conexión y comprobar las condiciones anteriores, abrir **otra terminal PowerShell** desde la raíz del proyecto. Cargar únicamente `AGROKODIT_ENSAYO_HOST`, `AGROKODIT_ENSAYO_USER` y `AGROKODIT_ENSAYO_PASSWORD` mediante los `Read-Host` de [EJECUTOR_MIGRACIONES.md](EJECUTOR_MIGRACIONES.md); la contraseña se introduce con `-AsSecureString`. No copiar `settings.py`, `datos.py`, credenciales habituales ni guardarlas en scripts. `DJANGO_SETTINGS_MODULE` debe estar ausente/vacío; si está definido, detenerse y usar una terminal nueva, sin alterar la terminal habitual. Si existe `AGROKODIT_ENSAYO_DB`, solo admite `agrokodit_ensayo`.

La comprobación previa ya dispone de un modo **exclusivamente lector**, ejecutable en esa misma terminal: `.\.venv\Scripts\python.exe -B probar_migraciones_atlas.py --revisar-offline`. No inicia el servidor. Revisa campos/metadatos, tipos BSON agregados, índices únicos, contadores, estructura de tarifas 0020 y una pareja activa individual CAPACHO sin cuadrilla. Solo reconoce las marcas de ficticios del ejecutor existente (`ficticio_*` concretos y prefijos técnicos de ensayos QR/0016–0018); otras cuentas no se presumen ficticias. El formato de contraseña se filtra sin recuperar el hash; no confirma una contraseña ni realiza login. Muestra `LISTO PARA ENSAYO`, `NO LISTO` con requisitos faltantes o `NO SE PUDO VERIFICAR`, sin identidades. Un resultado listo es puntual y no sustituye las verificaciones del servidor ni autoriza escrituras.

### Preparación conjunta — implementada y ensayada localmente, no aplicada aquí a Atlas

Con las variables de ensayo ya cargadas, un único comando prepara y verifica el conjunto:

```powershell
.\.venv\Scripts\python.exe -B probar_migraciones_atlas.py --preparar-web-offline
```

Antes de escribir, verifica destino/identidad/permisos exclusivos, esquema previo, contadores, índices, ausencia de historial, soporte anunciado de transacciones y posibles colisiones. Exige el estado de tarifas aportado (o una etapa válida de su propia referencia): ocho documentos sin clave, contador 8. Rechaza condiciones no previstas, validadores o índices únicos no ensayados. Solicita y confirma dos contraseñas mediante entrada sin eco en terminal interactiva, con los validadores existentes y mínimo diez caracteres; no acepta entrada redirigida ni una alternativa que muestre la clave. No guarda contraseñas ni hashes de contraseña en archivos o evidencias.

1. Prepara 0020 con su operación original: índice `tarifa_auto_clave_unica` único parcial sobre `{clave_automatica: 1}`, filtro `{clave_automatica: {$type: 'string'}}`, colación simple; añade únicamente el descriptor `string`. Conserva las ocho tarifas, precios, referencias, campos ausentes, índice anterior y contador 8.
2. Crea `django_session` y `administracion_datoscuenta` mediante sus `CreateModel`, con metadatos e índices completos; índice normal de caducidad, sin TTL. No crea contactos ni sesiones.
3. Inserta mediante transacción nativa una pareja nueva Planillera/Temporero, sus perfiles y ubicación ficticia propia predio→huerto CAPACHO→cuartel, tarifa del huerto 500 y asignaciones individuales sin cuadrilla. El login real exige RUT: usa RUT sintéticos válidos y marcas exactas `FICTICIO OFFLINE PLANILLERA V1` / `FICTICIO OFFLINE TEMPORERO V1` en el nombre, no nombres técnicos incompatibles con el formulario. Ambas cuentas quedan activas, sin staff/superusuario ni pertenencias administrativas. Solo avanza los contadores expresamente autorizados: `auth_user` +2; Predio, Huerto y Cuartel +1 cada uno. Un fallo en las altas revierte también esos incrementos.
4. Comprueba automáticamente los documentos anteriores mediante huellas agregadas, metadatos/índices, contadores, roles y elegibilidad final. No inicia el servidor ni ejecuta la ficha; no crea cosechas, invitaciones, bines, reportes o historial de migraciones.

La referencia inicial se crea exclusivamente, sin sobrescribir, en `%LOCALAPPDATA%\AgroKODIT\ensayo_offline\preparacion-v1-<huella-de-destino>.json`, fuera del repositorio. Contiene huellas/cantidades, metadatos e índices anteriores y los identificadores ficticios planificados; estos últimos permiten consultar localmente los usuarios de login. No contiene documentos de personas anteriores, URI, credenciales, contraseñas ni sus hashes. Conservarla: vincula el reintento a ese destino y evita inventar otra tanda.

DDL y altas no forman una única transacción. Ante un fallo se conserva lo aplicado y se detiene. El mismo comando reconoce y verifica sus etapas completas antes de continuar; no duplica ficticios ni restablece sus contraseñas. Rechaza estructuras parciales no reconocidas, cambios del legado, referencias ajenas o estructuras/cuentas ya utilizadas; no elimina ni repara automáticamente. Después del uso web no repetir la preparación como limpieza. No borrar la referencia para forzar una ejecución nueva.

Ensayo integrado: `pruebas/ensayo_preparacion_offline_mongo.py`, con mongod 8.0.38 propio, PID/puerto/carpeta verificados y red limitada a localhost. Comprobó fallos tras 0020, entre colecciones, entre cuenta y trabajador (rollback real de las altas y cuatro contadores), después del commit y repetición completa sin nuevas escrituras; comprobó autenticación por RUT sin guardar sesiones, roles e integridad. Django 3.1.12, Djongo 1.3.7 y PyMongo 3.11.4. Esta evidencia local no demuestra la ejecución en Atlas ni la sincronización offline real, que siguen pendientes.

Comando de arranque web, **para la etapa posteriormente autorizada**:

```powershell
.\.venv\Scripts\python.exe -B herramientas\locales\iniciar_ensayo_offline.py
```

El lanzador configura Django independientemente, sin importar settings privados, y utiliza las rutas, plantillas y middleware reales. Usa WSGI multihilo de Django y sirve los estáticos con `DEBUG=False`, sin recarga automática ni comprobaciones/aplicación de migraciones. No selecciona un puerto alternativo ni vuelve a la base habitual. Antes de servir páginas, `revisar_conexion` valida el cliente de Django: nombre físico `agrokodit_ensayo`, identidad y únicamente el rol `readWrite` sobre esa base, sin privilegios sobre otras bases. `admin` es la base de autenticación, no la de trabajo. No se crea otro MongoClient de comprobación.

Abre automáticamente Edge en **`http://127.0.0.1:8011/accounts/login/`**, reutilizando el perfil exclusivo `%LOCALAPPDATA%\AgroKODIT\ensayo_offline\perfiles\web-v1`. La clave de firma del ensayo se conserva en `%LOCALAPPDATA%\AgroKODIT\ensayo_offline\clave-web-v1.dpapi`, protegida mediante DPAPI del usuario Windows. No guarda credenciales de Atlas; queda vinculada al host, usuario de ensayo y base mediante una huella. No se guarda en Git ni se cambia la clave habitual. Sin LOCALAPPDATA, con otro destino/identidad o con estado privado corrupto, el arranque se detiene: no vuelve a TEMP ni regenera una clave sobre ese perfil.

No reutiliza el navegador habitual ni transmite a Edge las variables de credenciales. No importa, selecciona ni borra los perfiles anteriores `ensayo-*`; se conservan como evidencia con sus pendientes. La clave persistente nueva **no recupera firmas antiguas** emitidas por el lanzador anterior. No importar respaldos ni volver a firmarlos para dar aquel intento por válido. No importar cuentas, sincronización del navegador o colas habituales. También utiliza nombres de cookies exclusivos: los puertos por sí solos no separan cookies.

El arranque solo consulta identidad/permisos: no prepara colecciones, índices, sesiones, cuentas ni datos ficticios. El login posterior sí escribe sesión/`last_login` y requiere la autorización del ensayo. Invitaciones, autorregistro, PDF, trazabilidad y diagnóstico permanecen desactivados en esta configuración independiente; no se modifican las banderas habituales. La disponibilidad del esquema y de los ficticios se revisará antes de iniciar la ficha; el arranque no los repara.

**Detener:** Ctrl+C en esa terminal y cerrar únicamente la ventana de Edge del ensayo. No se detiene el servidor habitual ni se elimina el perfil, sus workers o pendientes. Los arranques posteriores del lanzador corregido reutilizan clave y perfil. Si falta el archivo de clave y ya existe `web-v1`, se detiene en vez de generar otra. No borrar ni trasladar el estado privado para forzar otro arranque; DPAPI está ligado al usuario Windows. Tras reiniciar puede ser necesario iniciar sesión de nuevo; la sincronización conserva las comprobaciones actuales de cuenta, CSRF, alcance y firma. Si hubo una interrupción con pendientes del lanzador anterior, conservarlos y detener la ficha para revisar el caso, sin limpiar ni repetir altas.

**Verificación local sin red:** `.\.venv\Scripts\python.exe -B -m unittest pruebas.tests_arranque_ensayo_offline -v`. Prueba inicialización real Django/Djongo, respuestas WSGI y DPAPI real; MongoDB, socket servidor y apertura de Edge están simulados y las conexiones de red bloqueadas. Incluye dos procesos separados: preparar una entrega ficticia con Django/SQLite temporal, reiniciar y sincronizar la misma entrega con las vistas reales, CSRF y permisos vigentes. Comprueba 0→1→1, conservación de UUID/fecha/cantidad/tarifa y rechazo de firma alterada. No demuestra conexión Atlas ni reapertura del navegador real para esta corrección. No valida el pendiente original.

## Ejecución y evidencia mínima

### Incidencia de navegación offline y reanudación

El intento en Edge de `127.0.0.1:8011` mostró `ERR_FAILED` al navegar a
`/pwa/entregas/`, después de indicar «Listo». No se había registrado ninguna
entrega. La ficha de unicidad continúa **pendiente**, no aprobada.

Se reprodujo el mismo fallo con Edge nuevo, los settings web del arranque protegido
(`DEBUG=False`, WSGI multihilo, rutas y middleware reales) y SQLite ficticio en lugar
de Atlas. El worker v34 verificaba correctamente los recursos, pero trataba la
navegación explícita a la carcasa pública como una navegación de red sin respaldo.
La versión v35 consulta primero la lista ya existente de recursos públicos
permitidos. No añade páginas privadas a esa lista ni modifica IndexedDB.

Regresiones: `node pruebas/tests_preparacion_pwa.js` (worker real en VM, sin red) y
`node administracion/tests_responsivo.js --solo-carcasa-offline`, con
`AGROKODIT_PUERTO_PRUEBAS=18081` (Edge/SQLite aislados). Añadir
`--worker-carcasa-anterior` comprueba el relevo de v34 y la conservación de un
pendiente ficticio con el mismo UUID. Estos ensayos no verifican Atlas.

La corrección v35 permite retomar una prueba **sin reinicio del servidor**. Volver a
«Sin limitaciones» en Red, abrir `/planillera/` en esa misma ventana y aceptar
«Actualizar AgroKODIT» cuando aparezca. Esperar «Listo para trabajar sin conexión».
El endpoint del worker lee el archivo actualizado en cada GET: no hace falta
reiniciar el servidor ni ejecutar la preparación de ficticios. No limpiar cachés,
workers o colas. Si aparecen pendientes inesperados, detenerse y conservarlos.
Comprobar primero la entrada offline sin registrar; después continuar con **una**
entrega según la tabla. El reintento posterior usa su mismo envío/UUID, no otra
pulsación en Registrar. No dar la ficha por superada hasta comprobar los conteos.

**Incidencia posterior:** se reinició el lanzador antiguo, que abrió otro perfil y
generó otra clave. La ventana original sí conserva su pendiente; el cero de la
ventana nueva no demuestra sincronización. No se encontró servidor original
escuchando ni persistencia de su clave. La entrega original queda conservada y
no verificable con la nueva clave: no reconectarla para forzar el envío, cambiar
su UUID/firma, importar el respaldo ni borrar su perfil. El siguiente recorrido
con el arranque persistente exige acordar una prueba nueva; no se inició aquí.

Usar **perfil nuevo de navegador y origen reservado**. No importar sesiones/respaldos habituales ni borrar cachés, IndexedDB, pendientes o workers. Si aparecen pendientes anteriores, detenerse y revisar el aislamiento.

| Paso | Operación | Resultado y evidencia mínima saneada |
|---|---|---|
| 1 | **Lectura.** Confirmar conexión del servidor, índice único `entrega_uuid`, revisión y estado inicial vigente. | Destino exclusivo/versiones/índice correctos; no reutilizar conteos históricos de PWA.md. |
| 2 | **Sesión/preparación.** Entrar en `/accounts/login/` como Planillera ficticia; abrir `/planillera/`. En Red, activar «Conservar registro». | «Listo para trabajar sin conexión»: captura recortada sin nombres/RUT. Detenerse si falta catálogo o vigencia; no ampliar sesión. |
| 3 | **Escritura local.** Desconectar realmente la red del equipo. Elegir al Temporero mediante QR/búsqueda y registrar **una** entrega de 1 CAPACHO. | Un pendiente y mensaje de guardado local. «Guardar respaldo» conserva UUID/firma/fecha: mantenerlo privado. **U** es el `uuid` de la entrega, no el QR del trabajador. |
| 4 | **Lectura MongoDB.** Con el navegador offline, consultar U desde otro equipo conectado/consola separada. | `registros: 0`; evidencia «antes», conteo y estado. Sin esa lectura, el punto inicial queda no verificado. |
| 5 | **Escritura en ensayo.** Recuperar conexión; puede sincronizar automáticamente. Si continúa pendiente, pulsar «Sincronizar pendientes» una vez en Opciones de jornada. | POST `/planillera/offline/sincronizar/`: 200, `confirmado` = U, primera recepción efectiva `creado: true`. Pendiente retirado tras acuse. No volver a Registrar. |
| 6 | **Lectura MongoDB.** Consultar U. | `registros: 1`; guardar huella H. Revisar privadamente cantidad, unidad, tarifa, relaciones y fecha originales; evidencia solo sí/no. |
| 7 | **Reintento POST.** Red → POST original → Copiar como fetch. Revisarlo y ejecutarlo una vez en **ese perfil/origen de ensayo**, con misma URL, cuerpo, UUID, QR, firma, fecha y cantidad; sesión/CSRF vigentes. | 200, `confirmado` = U, `creado: false`. «Replay XHR» puede no existir para fetch. El fragmento lleva firma/CSRF: no guardarlo ni compartirlo. Ejecutarlo es otra petición, no lectura. |
| 8 | **Lectura MongoDB.** Consultar U otra vez. | `registros: 1`, huella H igual; evidencia «tras reintento», conteo e igualdad. |

Identificar reintentos automáticos: pueden producir `creado: false` antes del manual. Una cola vacía no prueba unicidad. Ante error, falta de acuse o conteo inesperado, detenerse, conservar pendiente/respaldo y marcar **no verificado/fallido**; no limpiar ni cambiar UUID.

## Comprobación MongoDB exclusivamente lectora

PowerShell desde la raíz, variables privadas `AGROKODIT_ENSAYO_HOST`, `AGROKODIT_ENSAYO_USER` y `AGROKODIT_ENSAYO_PASSWORD` cargadas según la documentación y `DJANGO_SETTINGS_MODULE` vacío. **No ejecutar ahora.** Compartir solo los agregados impresos.

```powershell
$uuidEnsayo = Read-Host 'UUID de la entrega ficticia (no el QR)'
@'
import hashlib, json, sys, uuid
from bson import BSON
from bson.binary import Binary, PYTHON_LEGACY, STANDARD
from pymongo import MongoClient
import probar_migraciones_atlas as e
try:
    e.revisar_entorno()
    host, usuario, clave = e.leer_variables()
    destino = e.preparar_configuracion_django(host, usuario, clave)['DATABASES']['default']
    e.revisar_destino(destino, host, usuario)
    assert e.BASE == 'agrokodit_ensayo'
    identificador = uuid.UUID(sys.argv[1])
    with MongoClient(**destino['CLIENT']) as cliente:
        estado = cliente.admin.command('connectionStatus', showPrivileges=True)
        e.validar_aislamiento(estado['authInfo'], usuario)
        coleccion = cliente[e.BASE]['administracion_registrocosecha']
        indices = list(coleccion.list_indexes())
        assert any(list(i['key'].items()) == [('entrega_uuid', 1)] and i.get('unique')
                   and not i.get('sparse') and not i.get('partialFilterExpression') for i in indices)
        variantes = [Binary.from_uuid(identificador, r) for r in (PYTHON_LEGACY, STANDARD)]
        filtro = {'entrega_uuid': {'$in': variantes + [identificador.hex, str(identificador)]}}
        cantidad = coleccion.count_documents(filtro)
        documento = coleccion.find_one(filtro) if cantidad == 1 else None
        huella = hashlib.sha256(BSON.encode(documento)).hexdigest() if documento else None
        print(json.dumps({'registros': cantidad, 'huella': huella, 'indice_unico': True}))
except Exception:
    print('NO SE PUDO VERIFICAR: revisar entorno, UUID, destino, permisos e indice sin divulgar errores completos.')
    raise SystemExit(2)
'@ | .\.venv\Scripts\python.exe -B - $uuidEnsayo
```

La consulta contempla UUID BSON subtipos 3/4 y texto histórico para evitar falsos ceros por representación. Solo cuenta/lee U e índices/permisos; no repara ni escribe. Revisar los valores originales privadamente, sin exportar documento o relaciones.

## Resultado del recorrido nuevo

Evidencia aportada por el usuario mediante capturas de Edge y salidas del lector
protegido ejecutado en su terminal. El agente no hizo estas consultas de Atlas ni
envió las entregas. Se reutilizaron las cuentas/asignaciones ficticias preparadas,
el perfil web-v1 y el lanzador corregido, cuya escucha en 127.0.0.1:8011 y archivos
privados se comprobaron localmente. La nueva entrega fue 1 CAPACHO con UUID
distinto al del intento interrumpido; se conservó su respaldo privado.

| Momento | Registro en Atlas para U | Evidencia |
|---|---|---|
| Antes de reconectar | 0 | Lector: huella null, índice único true. |
| Después de sincronizar | 1 | HTTP 200; creado: true; cola 0; huella H. |
| Después de repetir el fetch original una sola vez | 1 | HTTP 200; huella idéntica H; índice único true. |

H: `890d2e9d8cce7bb62cbb06346925cb2bb2932b0677eddec260a121e050e37855`.
El conteo 0→1→1 y la igualdad de huella demuestran que el documento no se
duplicó ni cambió tras el reintento realizado según el procedimiento.

**Limitación:** Vista previa y Respuesta del reintento aparecieron vacías en
DevTools. No se capturó ni se afirma `creado: false` o el acuse JSON de ese envío.
No se hicieron envíos adicionales para obtenerlos. La aprobación completa de
todas las evidencias de la ficha queda limitada por ese punto y por cualquier
revisión de campos que no se haya documentado; el objetivo de unicidad sí quedó
comprobado mediante las lecturas. No se probó reinicio del servidor entre captura
y sincronización en Atlas: ese caso solo tiene evidencia aislada Django/SQLite.

Resultado agregado local: `evidencias/ensayo-offline-persistente-2026-12-06/resultado.json`,
excluido de Git. No contiene UUID, firma, QR, cookies, credenciales o documentos.
Conservar evidencia con etiquetas U/H, sin publicar firmas o cuerpos. No eliminar
datos ni pendientes sin autorización. Validar en ensayo no acredita producción.

Fuentes: [offline_views.py](../administracion/offline_views.py), [jornada_offline.js](../administracion/static/administracion/js/jornada_offline.js), [tests_offline.py](../administracion/tests/tests_offline.py) y [probar_migraciones_atlas.py](../probar_migraciones_atlas.py). El reintento conserva controles de sesión, rol, CSRF, firma y coincidencia del envío.
