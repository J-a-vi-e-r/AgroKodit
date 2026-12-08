# Corrección acotada de esquema web

Preparada y **aplicada/verificada en agrokodit_db el 7 de diciembre de 2026**, con autorización expresa. No es una
migración ni modifica código funcional, configuración, permisos o el default de cargo.

## Alcance exacto

Ejecutor: `herramientas/locales/corregir_esquema_web.py`.

| Etapa | Única escritura prevista | Verificación inmediata |
|---|---|---|
| 1 | Crear `django_session.__primary_key__`: `{session_key:1}`, `unique:true`. | Definición exacta; conserva `_id_` y documentos. |
| 2 | Crear `django_session_expire_date_idx`: `{expire_date:1}`, no único. | Sin TTL, sparse, filtro parcial ni otras opciones. |
| 3 | Añadir una entrada en `__schema__` para `django_session`: `session_key:string`, `session_data:string`, `expire_date:date`. | Identidad de metadatos fijada en la referencia, tres campos exactos, sin `auto` ni contador. |
| 4 | Añadir `fields.estado_cosecha:{type_code:'string'}` a Huerto. | Conserva todos los demás descriptores, identidad y contador. |
| 5 | Cambiar únicamente `Huerto.fields.tipo_unidad.type_code` de NULL a `string`. | Conserva documentos, índices y demás metadatos. |
| 6 | Cambiar únicamente `RegistroCosecha.fields.trabajador_id.type_code` de `long` a `string`. | No convierte valores ni referencias; ya deben ser cadenas. |

No se toca el historial `django_migrations`, se repiten migraciones, se usa
`--fake`, se añaden TTL o se cambian identificadores/descriptores numéricos históricos.

## Barreras y referencia

- Sin `--conectar` no se abre un cliente. Los modos de captura/aplicación/recuperación
  exigen `--escritores-detenidos`. **La bandera no detiene procesos ni demuestra
  que otro equipo no escriba:** hay que comprobar la pausa de todos los escritores.
- Carga los settings habituales sin abrir un cliente Djongo; comprueba copia,
  único alias, ausencia de routers, motor Djongo y **NAME efectivo `agrokodit_db`**.
  La base predeterminada de la URI no se confunde con la base de trabajo ni con `admin`.
- Reutiliza `verificar_integracion_0020.validar_identidad`: usuario autenticado
  esperado en `admin`, rol `readWrite` exclusivo de `agrokodit_db`, privilegios
  solo de esa base; comprueba además acciones para índices/metadatos y MongoDB 8.0.
- Exige las versiones instaladas ensayadas: Django 3.1.12, Djongo 1.3.7,
  PyMongo 3.11.4. No lee el entorno del servidor ni cambia sus opciones.
- Rechaza metadatos históricos distintos de los observados: Huerto con cinco
  descriptores previos e IDs `long`; RegistroCosecha con sus doce descriptores
  previos, incluido trabajador `long`; contadores `auto` existentes conservados.
  Sesiones inicialmente sin metadatos y con solo `_id_`.
- Vuelve a comprobar tipos BSON de los cinco campos relevantes y duplicados de
  `session_key` antes de cada escritura. Missing y NULL se rechazan cuando se espera
  string/date. Exige historial 0001–0021 y sessions.0001 sin duplicaciones.
- Captura los metadatos completos **solo de las tres colecciones afectadas** y
  los índices de sesiones. Para comprobar conservación, guarda exclusivamente
  cantidades y huellas de documentos, otros metadatos, índices/opciones e historial.
  No guarda documentos personales, claves/contenido de sesión, credenciales o URI.
  El límite de inspección es 100.000 documentos por colección; si se supera, se detiene.
- Referencia nueva, sin sobrescritura, en
  `%LOCALAPPDATA%/AgroKODIT/correcciones_esquema_web/<fecha_UTC>_<aleatorio>/referencia.json`.
  Carpeta Windows con herencia retirada y acceso para usuario local/SYSTEM.
  Rechaza rutas en el repositorio/TEMP o mediante enlaces/reparse points.
- La referencia queda vinculada por huella al destino/identidad y al ejecutor.
  Su sello detecta alteración accidental; no es una firma contra manipulación maliciosa.
  Las comparaciones canónicas distinguen BSON `int` y `long`, incluso a igual valor.

## Procedimiento aplicado tras autorización

Desde la raíz del proyecto y su terminal habitual, sin volver a introducir ni
publicar credenciales. Los comandos de escritura se ejecutaron con **autorización expresa**;
no deben repetirse como mantenimiento rutinario ni capturarse otra referencia para ocultar diferencias.

1. Comprobar y pausar todos los escritores de esa base, incluido el otro equipo
   si la comparte. Conservar sus terminales/configuración; no terminar procesos ajenos.
2. Capturar referencia y comprobar el estado completo antes de escribir:

```powershell
$salidaEsquema = & .\.venv\Scripts\python.exe -B herramientas\locales\corregir_esquema_web.py --capturar --conectar --escritores-detenidos
$salidaEsquema
if ($LASTEXITCODE -ne 0) { throw 'Detenido: no aplicar.' }
$referenciaEsquema = ($salidaEsquema | Where-Object { $_ -like 'REFERENCIA PRIVADA: *' }).Replace('REFERENCIA PRIVADA: ', '')
```

3. Aplicar solo las seis etapas, verificadas una a una:

```powershell
.\.venv\Scripts\python.exe -B herramientas\locales\corregir_esquema_web.py --aplicar --conectar --escritores-detenidos --referencia "$referenciaEsquema"
if ($LASTEXITCODE -ne 0) { throw 'Detenido: conservar la referencia y revisar la última etapa; no reiniciar escritores.' }
```

4. Verificación lectora separada, con escritores aún pausados:

```powershell
.\.venv\Scripts\python.exe -B herramientas\locales\corregir_esquema_web.py --verificar --conectar --referencia "$referenciaEsquema"
if ($LASTEXITCODE -ne 0) { throw 'Detenido: no reiniciar escritores.' }
```

Debe indicar `ETAPA VERIFICADA: registro_trabajador`. Solo entonces reanudar
los comandos anteriores de los escritores con su misma configuración. No hay
registros de negocio de prueba previstos ni escrituras en `agrokodit_ensayo`.

## Fallos y recuperación

No hay atomicidad global de seis cambios DDL/metadatos. Los filtros condicionales,
huellas y verificaciones detectan diferencias; **no bloquean escritores externos**.
No se promete continuar frente a actividad concurrente: la pausa sigue siendo necesaria.

| Fallo | Estado que se puede conservar | Recuperación explícita |
|---|---|---|
| Antes de la primera escritura | Estructura original. | No necesita reversión; resolver la causa sin cambiar datos. |
| Tras un índice o metadato, incluida respuesta perdida | Cualquiera de las seis etapas prefijadas. | `--verificar` con referencia original identifica la etapa si conserva todos los invariantes. Repetir `--aplicar` completa solo lo pendiente; no vuelve a escribir etapas confirmadas. |
| Tras completar | Estructura final exacta. | Repetir `--aplicar` emite cero escrituras. |
| Tipo, documento, referencia, contador, índice o metadato inesperado | Puede haber una etapa parcial; el ejecutor no la modifica más. | Detener y revisar. No recapturar para absorber la diferencia ni continuar a ciegas. |

Si se decide **retirar la corrección**, existe este modo separado, nunca invocado
automáticamente. Solo funciona sin actividad posterior desde la referencia:

```powershell
.\.venv\Scripts\python.exe -B herramientas\locales\corregir_esquema_web.py --restaurar-estructura --conectar --escritores-detenidos --referencia "$referenciaEsquema"
if ($LASTEXITCODE -ne 0) { throw 'Recuperación detenida: inspeccionar; no forzar.' }
.\.venv\Scripts\python.exe -B herramientas\locales\corregir_esquema_web.py --verificar --conectar --referencia "$referenciaEsquema"
```

Deshace en orden inverso exclusivamente los tres descriptores, la entrada nueva
de metadatos y los dos índices nuevos comprobados. No borra sesiones ni restaura
documentos, ubicaciones, cuentas, entregas, referencias o contadores. Debe acabar
en `previa`. Se ensayó desde cada etapa y se pudo reaplicar con la misma referencia.

**Después de admitir nuevas escrituras**, tanto reintento como recuperación con
esa referencia se detienen: los documentos/huellas ya no coinciden. Se requiere
otra revisión específica; nunca eliminar sesiones/datos nuevos para forzar la vuelta.

## Verificación realizada

```powershell
.\.venv\Scripts\python.exe -B pruebas\ensayo_correccion_esquema_web.py --ejecutar --mongod "$env:LOCALAPPDATA\AgroKODIT\detalle_personal\2026-12-06_431d73c4\bin\mongod.exe"
```

- **20 pruebas, 0 fallos, 0 errores**, 43,603 s, MongoDB 8.0.38 propio de localhost.
- Red limitada al puerto del mongod recién creado; PID, carpeta y bases comprobados
  con MongoTemporal existente; settings privados bloqueados. No Atlas ni migraciones.
- Estado relevante reproducido: 32 sesiones ficticias sin metadatos/índices,
  4 huertos con ambos valores string y 28 entregas con referencia trabajador string;
  descriptores antiguos y contadores representativos. No se copiaron datos reales.
- Seis subcasos de fallo **después de que MongoDB confirme cada escritura** simulan
  respuesta perdida; detención, verificación parcial y reanudación sin duplicados.
  Fallo antes de la primera escritura y cambio entre etapas también comprobados.
- Recuperación explícita desde las seis etapas, reaplicación y rechazo tras una
  nueva sesión. Unicidad física probada mediante inserción ficticia duplicada rechazada.
- Tipos ausentes/nulos, duplicados previos, TTL/sparse, metadatos extra, contador
  modificado y cambio BSON int→long al mismo valor: rechazados, sin nuevas escrituras.
- CLI completo de captura/aplicación/verificación/reintento/recuperación sobre el
  Mongo propio y referencia privada. El CLI del ensayo inyecta exclusivamente su
  conexión local: no abre la configuración habitual.
- Inicialización real de `conectar()` en cinco subprocesos sin red, con settings
  ficticios: NAME efectivo frente a otra base en URI, destino incorrecto,
  configuración incompleta, identidad y permisos. La autenticación Atlas no se ha
  repetido; sus respuestas se simulan en esos cinco subcasos, sin relajar el CLI real.
- Regresión BSON registrada: falló antes del cambio de igualdad a huella canónica
  y pasó después; no se debilitó la expectativa.

Evidencia local final:
`%LOCALAPPDATA%/AgroKODIT/correcciones_esquema_web/ensayo_041b2c1e/`:
`casos.log`, `resultado.json` con hashes de las fuentes. Resultados preliminares
y fallo de regresión se conservan en `ensayo_a586a0b2` y `ensayo_ed424a8b`.
Esta suite local no mide rendimiento de Atlas. La aplicación remota posterior
se documenta por separado a continuación.

Los tres mongod propios terminaron y sus logs se copiaron y comprobaron por SHA256
en las carpetas de evidencia. La primera limpieza fue rechazada por faltar
autorización expresa; no se intentó eludir ese rechazo. **Tras autorización nueva
del usuario se retiraron solo sus tres directorios `datos`: 637.510.509 bytes**,
revalidando rutas, pertenencia, ausencia de procesos y enlaces, y logs preservados.
No se tocó ningún perfil de navegador, pendiente, respaldo ni otra carpeta.

Rutas concretas retiradas, exclusivamente de este bloque (sus padres/logs permanecen):

- `%TEMP%/agrokodit-wsgi-mongo-ihpmr1i6/datos`
- `%TEMP%/agrokodit-wsgi-mongo-go9sv8pm/datos`
- `%TEMP%/agrokodit-wsgi-mongo-kqmie9_r/datos`

## Resultado real — 7 de diciembre de 2026

- Ejecutor y ensayo idénticos por SHA256 a las 20 pruebas correctas; no se repitieron suites ni se modificó el código para aplicar.
- `--inspeccionar --conectar`: PREVIA CORRECTA en `agrokodit_db`, identidad/permisos exclusivos y versión 8.0 comprobados; tipos, duplicados e historial coincidentes.
- Sin procesos Python/Node escritores locales ni listeners en 8000; el usuario confirmó los demás equipos detenidos hasta finalizar. No hubo procesos locales que terminar ni configuración que reconstruir.
- Referencia nueva con ACL usuario/SYSTEM, fuera de TEMP/Git:
  `%LOCALAPPDATA%/AgroKODIT/correcciones_esquema_web/20261207T061756Z_087c2fbd/referencia.json`.
- `--aplicar`: seis etapas nuevas, cada una con PREPARANDO/VERIFICADO; final CORRECTO. Solo dos índices de sesión, una entrada nueva de metadatos y los tres descriptores aprobados.
- `--verificar` independiente: `ETAPA VERIFICADA: registro_trabajador`; conservación de todos los documentos/referencias/contadores, índices ajenos, opciones e historial contra la referencia.
- Fuentes privadas/settings/datos, modelos, 0021, ejecutor y verificador sin cambios por SHA256. Cero migraciones; default de cargo intacto. Sin usuarios, entregas o sesiones creadas para probar; sin commit/push.
- Evidencia privada junto a la referencia: `aplicacion.log`, `verificacion_posterior.log`, `fuentes_previa.json`, `resultado_aplicacion.json`.
- Servidor local detenido desde el inicio y al terminar; no se inició uno nuevo ni se extrajo ningún entorno. Los demás equipos pueden reanudarse tras esta verificación. No se declara realizado un recorrido autenticado de navegador.
- Limpieza: `%LOCALAPPDATA%/AgroKODIT/correcciones_esquema_web/limpieza_autorizada_20261207_031611_18796535.json`.
