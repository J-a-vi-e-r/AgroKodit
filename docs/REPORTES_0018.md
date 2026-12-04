# Reportes de jornada: preparación de 0018

> Los comandos se ejecutan desde la raíz del proyecto, donde está `manage.py`, no desde `docs/`. Los enlaces Markdown son relativos a este documento.

- Producción permanece desactivada: `COSECHA_REPORTES_ACTIVOS` vale `False` si no se configura. No se modificó `settings.py`.
- `0018_reporte_jornada` solo crea una colección. Depende de 0017; no modifica ni rellena cosechas, usuarios, cuadrillas o cierres anteriores.
- La clave primaria `jornada_id` evita dos reportes de una misma cuadrilla y fecha. Las relaciones ORM conservan `PROTECT`; se omiten constraints e índices automáticos de relaciones que Djongo genera con `ALTER`.
- El reporte guarda una instantánea JSON y su huella. El PDF se obtiene de esa instantánea: reintentar el PDF no vuelve a cerrar ni recalcula el reparto. El PDF básico admite caracteres españoles; otros alfabetos pueden requerir ampliar las fuentes, sin perder la instantánea.
- La ubicación se identifica como conocida al cierre; las tarifas, unidades y horas históricas desconocidas permanecen nulas.

## Pruebas locales, sin Atlas

```powershell
.\.venv\Scripts\python.exe -B herramientas/locales/previsualizar_planillera.py --test
.\.venv\Scripts\python.exe -B herramientas/locales/previsualizar_planillera.py --reportes
```

La vista previa usa `127.0.0.1:8001` y SQLite en memoria con datos ficticios; no importa la configuración principal. No es una validación de almacenamiento MongoDB real.

## Comprobaciones pendientes antes de activar

1. El usuario confirmó que el ensayo en `agrokodit_ensayo` terminó correctamente, incluidos PDF, permisos, reintentos y conservación de datos. Este resultado no sustituye la revisión independiente de producción ni autoriza aplicarla allí.
2. Ensayar únicamente 0018 con `probar_migraciones_atlas.py --solo-0018` sobre un estado verificado posterior a 0017. No repite migraciones previas, usa `--fake` ni inventa historial.
3. Comparar datos e índices anteriores; verificar metadatos Djongo y el índice único completo `{jornada_id: 1}` de `administracion_reportejornada`.
4. Verificar con datos ficticios: instantánea, duplicados, permisos, fallo de PDF y conservación de cosechas, UUID, tarifas y trazabilidades. Un fallo parcial se diagnostica antes de reintentar o limpiar.
5. Revisar el PDF en un lector habitual y con los nombres previstos. Conservar el cierre actual por cuadrilla/día, solo para hoy y con al menos un bin; las jornadas anteriores requieren revisión.
6. Solo después, autorizar aplicación y verificación en producción y la activación independiente. No reconstruir reportes de cierres antiguos automáticamente.

El cierre nuevo comprueba los pendientes de la cuenta en este dispositivo y pide confirmar la revisión de otros equipos. El servidor no puede certificar que otros celulares no tengan registros sin enviar. Un registro tardío rechazado al sincronizar se conserva para revisión.

## Ejecutor protegido para el ensayo real

Desde la raíz del proyecto, en PowerShell, configurar localmente `AGROKODIT_ENSAYO_HOST` (solo el host Atlas, sin URI), `AGROKODIT_ENSAYO_USER` y `AGROKODIT_ENSAYO_PASSWORD`. No compartir sus valores. El usuario debe tener únicamente `readWrite` sobre `agrokodit_ensayo`; el ejecutor compara su identidad autenticada con la variable y rechaza privilegios sobre cualquier otra base, globales o de clúster. `DJANGO_SETTINGS_MODULE` debe estar vacío. No se importa configuración de producción.

```powershell
# Solo lectura: conexión, identidad y privilegios efectivos.
.\.venv\Scripts\python.exe -B probar_migraciones_atlas.py --verificar-conexion

# Solo lectura: comprobar estado equivalente a 0017 y conflictos antes del ensayo.
.\.venv\Scripts\python.exe -B probar_migraciones_atlas.py --revisar-0018

# Escribe exclusivamente en ensayo, después de todas las verificaciones.
.\.venv\Scripts\python.exe -B probar_migraciones_atlas.py --solo-0018
```

La revisión `--revisar-0018` comprueba campos, relaciones, UUID, metadatos, contadores e índices del estado equivalente a 0017. Rechaza `django_migrations` y cualquier colección o metadato previo de ReporteJornada, incluso incompleto. Recopila el SQL de creación en memoria, sin ejecutarlo, y vuelve a leer los datos y permisos para detectar cambios durante la revisión. No aplica migraciones, crea ficticios, activa reportes ni inicia automáticamente el ensayo.

Sus resultados y códigos de salida son: `LISTO PARA ENSAYO` (0), requisitos de lectura comprobados; `NO LISTO` (1), incompatibilidad comprobada, con su motivo; `NO SE PUDO VERIFICAR` (2), faltan variables o no se pudo completar la revisión por configuración, permisos, conexión, formato inesperado o cambios simultáneos. Los mensajes pueden indicar tablas y claves esperadas por los modelos, pero no imprimen documentos, identidades, contraseñas ni URI. No repara conflictos. Un resultado listo no comprueba la aplicación real de 0018, el cierre ni el PDF: esas operaciones requieren el ensayo autorizado por separado.

El último comando, `--solo-0018`, repite las verificaciones antes de escribir. No ejecutar mientras otro ensayo esté en curso; una revisión previa no bloquea modificaciones posteriores.

Solo crea la colección de reportes y sus metadatos/índice único mediante 0018. Después añade cuentas inutilizables y asignaciones ficticias nuevas, tres aportes, un bin y un reporte confirmado; avanzan únicamente sus contadores necesarios. Comprueba cierre, reparto, PDF preliminar y definitivo, permisos, reintentos y rechazo real de un segundo reporte con la misma jornada. Compara los documentos e índices anteriores, sin alterarlos ni borrar nada.

La activación de reportes y el intervalo cero para crear los tres aportes ficticios son temporales y exclusivos del proceso de ensayo. No cambia el servidor principal ni su configuración. Si falla, se detiene sin reparar, limpiar o repetir: pueden quedar la colección y los ficticios parcialmente creados. Revisar la fase indicada antes de otro intento. No ejecutar el ensayo simultáneamente desde otra terminal.

Las pruebas locales del ejecutor se ejecutan con `.\.venv\Scripts\python.exe -B -m unittest tests_ejecutor_migraciones.Revision0018Tests tests_ejecutor_migraciones.Ensayo0018Tests`; bloquean red/DNS y utilizan MongoDB simulado y SQLite en memoria para los flujos funcionales. La revisión usa además una base simulada que solo permite lecturas para comprobar que no intenta escribir. No repetir el ensayo ya informado como exitoso sin revisar antes su estado existente.

## Verificador de producción para 0018: solo lectura

Se amplió `verificar_integracion_0016.py` con `--etapa 18`; los controles de 0016 y 0017 conservan su comportamiento. No utilizar el ejecutor de ensayo para producción. Esta sección prepara comandos futuros: no autoriza migraciones, conexiones ni activación.

Usar Python de `.venv`, Django 3.1.12 y Djongo 1.3.7. El verificador de esta etapa importa únicamente la configuración principal, exige una sola conexión Djongo con destino `agrokodit_db`, verifica su identidad autenticada y rechaza roles o privilegios sobre otras bases. Rechaza otra configuración mediante `DJANGO_SETTINGS_MODULE`, routers, versiones diferentes o reportes activados en los ajustes inspeccionados. No modifica variables ni configuración; este control no demuestra qué ajustes tiene un servidor iniciado en otro proceso.

Antes de integrar, pausar nuevas escrituras, sincronizaciones y cambios administrativos. Conservar los pendientes de todos los dispositivos. Tener el respaldo y la recuperación acordados: la referencia solo contiene conteos, huellas de documentos/índices, contadores y huellas de migraciones; no es una copia restaurable ni incluye documentos, RUT, nombres, UUID, usuarios de conexión, contraseñas ni URI en claro.

```powershell
# Lee MongoDB; no crea ni siquiera una referencia local.
.\.venv\Scripts\python.exe -B verificar_integracion_0016.py --etapa 18 --antes

# Lee MongoDB y guarda explícitamente un JSON local NUEVO. No sobrescribe archivos.
.\.venv\Scripts\python.exe -B verificar_integracion_0016.py --etapa 18 --antes --guardar-referencia referencia_pre0018_actual.json --plan

# Solo después de aplicar 0018 con autorización separada: lee MongoDB y compara.
.\.venv\Scripts\python.exe -B verificar_integracion_0016.py --etapa 18 --despues --referencia referencia_pre0018_actual.json
```

`--plan` muestra el único cambio esperado validado localmente, sin ejecutar comandos Django de migración. No ofrece opciones para aplicar, reparar, eliminar ni crear índices. Antes exige historial exacto hasta 0017, dependencia de usuarios, UUID/QR lógicos únicos, relaciones e índices previos completos, metadatos de cuadrillas, trazas y jefes, y ausencia de ReporteJornada parcial o de permisos anticipados. Admite jefes asignados y producción anterior, sin exigir contadores históricos fijos ni reinterpretar pagos.

En `administracion_bincuadrilla`, `tarifa_aplicada` debe tener `type_code: long`: Djongo 1.3.7 traduce así el `PositiveIntegerField` creado por 0015, y 0016/0017 no lo modifican. Se corrigió la expectativa anterior `int` del verificador, no la base. La regresión obtiene los metadatos desde los tres estados de migraciones con el backend Djongo instalado y comprueba que sigan rechazándose tipos incorrectos, campos ausentes/adicionales y contadores inesperados. No flexibilizar la validación ni convertir tarifas para superar el control.

Un fallo `NO LISTO` durante la auditoría de metadatos ocurre antes de abrir el archivo de referencia: ese intento no crea `referencia_pre0018_actual.json`. Si ya existe por otro intento o proceso, conservarlo sin editar ni borrar; comprobar su procedencia y usar un nombre nuevo para la próxima referencia. El modo exclusivo de guardado también impide sobrescribir si otro proceso crea el archivo durante la revisión.

Después exige 0018 registrada una sola vez, colección de reportes vacía, metadatos completos sin contador propio e índices `_id` y único completo `jornada_id`. Compara todos los documentos e índices anteriores, incluidos usuarios, tarifas, unidades, datos que sustentan los pagos, asignaciones y trazabilidades. Solo admite un metadato de ReporteJornada, un registro de migración, un tipo de contenido y sus cuatro permisos normales; únicamente sus contadores pueden avanzar en las cantidades correspondientes. No concede permisos a usuarios o grupos. Un documento, índice, colección o contador adicional bloquea la verificación.

La referencia se vincula mediante huella al origen y al código de migraciones; no usarla en otra base, con otro clúster o después de modificar migraciones. Se vuelven a leer datos y permisos antes de guardar o confirmar. Una lectura doble detecta cambios, pero no bloquea escrituras concurrentes: mantener la pausa hasta completar la comparación posterior. La referencia no es una firma autenticada; conservarla protegida y sin editar. Si falla su guardado, puede quedar un archivo incompleto: no utilizarlo ni sobrescribirlo automáticamente.

Resultados: **CORRECTO** (salida 0), controles de la etapa superados; **NO LISTO** (1), incompatibilidad o cambio detectado; **NO SE PUDO VERIFICAR** (2), lectura incompleta, configuración, conexión, formato o permisos no verificables. Los errores no reproducen mensajes del servidor ni documentos. Ante un fallo parcial, mantener reportes apagados, conservar la referencia y el respaldo y diagnosticar antes de autorizar cualquier reparación. No repetir migraciones ni utilizar `--fake`.

Pruebas locales, con clientes simulados que rechazan escrituras y sin cargar credenciales principales:

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests_integracion_0016 tests_indice_jornada_produccion
```

Estas pruebas no consultan Atlas. La comprobación real de producción y la activación posterior siguen pendientes de autorización.

## Archivos de esta etapa

- Backend: `administracion/models.py`, `migrations/0018_reporte_jornada.py`, `reportes_jornada.py`, `reportes_views.py`, `servicios_cuadrillas.py`, `qr_views.py`, `views.py`, `offline_views.py` y `urls.py`.
- Plantillas de administración: `planillera.html`, `cuadrillas_planillera.html`, `indicadores_cuadrilla.html`, `detalle_cuadrilla.html`, `reportes_jornada.html`, `jornada_offline.html` e `inicio.html`.
- Recursos: `css/planillera.css`, `js/planillera.js`, `js/cuadrillas.js`, `js/jornada_offline.js`, `js/reportes_jornada.js` y `pwa/service-worker.js` dentro de `administracion/static/administracion/`.
- Pruebas: `administracion/tests/tests_qr.py`, `administracion/tests/tests_modalidades_pago.py`, `administracion/tests/tests_cuadrillas.py`, `administracion/tests/tests_reportes_jornada.py`, `tests_cuadrillas.js`, `tests_responsivo.js` y el ejecutor aislado `herramientas/locales/previsualizar_planillera.py`.
- Esta guía. No se modificaron `settings.py`, `datos.py`, dependencias ni migraciones anteriores.
