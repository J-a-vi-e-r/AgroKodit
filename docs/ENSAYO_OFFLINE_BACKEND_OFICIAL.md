# Ensayo CAPACHO con backend oficial: bloqueo antes de la captura

> Antecedente conservado. La continuación corrigió el catálogo y completó el
> recorrido local: [resultado actual](ENSAYO_CATALOGO_OFFLINE_BACKEND_OFICIAL.md).
> Los estados y la salida 1 descritos abajo pertenecen al ensayo anterior;
> el ejecutor actual incluye captura, reintento y consulta del Historial.

8/12/2026, rama `ensayo/django52-base-vacia`. Python 3.11.9, Django 5.2.20,
django-mongodb-backend 5.2.4, PyMongo 4.20.2 y MongoDB 8.0.38 localhost.
Datos y cuentas sintéticos; configuración del ensayo anterior, base nueva y
replica set propios en cada ejecución. Sin Atlas, main, commits ni push.

## Resultado

**Recorrido completo bloqueado. No se demostró 0 → 1 → 1 ni el importe de una
entrega en Historial.** La base contiene cero entregas y no se creó ningún
pendiente offline: el fallo ocurre antes de descargar el catálogo firmado.

| Paso | Cómo se comprobó | Resultado |
|---|---|---|
| Preparación | Fixture ORM: Administrador por grupo, RRHH, Planillera y Temporero mediante servicio real de alta; territorio CAPACHO, precio 500 y cuadrilla individual. | Base vacía inicial y destino verificados. No reutiliza cuentas ni asignaciones reales. |
| Asignación | Login RRHH y POST real de asignación, con sesión/CSRF y validaciones existentes. | 302; cuartel del Temporero y MiembroCuadrilla coherentes. Lecturas BSON directas confirman ambas referencias. |
| Tarifa antes del cambio | obtener_tarifa_automatica con el ObjectId real del Huerto sintético. | ValidationError en datos_tarifa: esperaba un ID entero. |
| Tarifa después | Mismo servicio con 500 y 500.00. | Primera creada, segunda reutilizada, mismo PK; lectura directa: una tarifa y precio 500. No se invocó una implementación alternativa ni se insertó la tarifa manualmente. |
| Protección de tarifa | Intento de editar precio mediante save y lectura posterior. | Rechazado; precio físico sigue en 500. Formato v1 para IDs numéricos también conserva su salida anterior. |
| Navegador | Edge headless real, perfil independiente, http://127.0.0.1:8012; login de Planillera con preparación solicitada. | Login 302 y GET Planillera 200. Recursos y carcasa pública 200; POST offline/preparar 500. |
| Interfaz | Captura PNG y lectura del estado visible en Edge. | «No se pudo preparar el modo sin conexión», con opción de reintentar. Nunca indicó Listo en este recorrido. |
| Captura / sincronización / reintento / Historial | No ejecutados debido al bloqueo anterior. | No hay UUID de entrega nuevo ni importe de cosecha para verificar. El precio de tarifa 500 no es evidencia de ganancia mostrada. |

La tarifa se probó llamando directamente al **servicio habitual** que utiliza el
registro de cosechas. No se alcanzó su invocación desde una sincronización ni
se dio por completado un registro de cosecha.

## Causa del bloqueo actual

`administracion/offline_views.py`, función preparar, línea 148 del estado
ensayado: `signing.dumps(paquete, salt=SAL, compress=True)`.

```text
TypeError: Object of type ObjectId is not JSON serializable
```

El paquete incluye IDs del territorio como ObjectId: asignacion devuelve
cuartel_id/huerto_id; se añade predio_id, grupos y cuarteles_autorizados con
identificadores del mismo tipo. El serializador JSON del firmador no los admite.
Se capturó la traza del servidor y el 500 correspondiente en el navegador.
No se atribuye el fallo al service worker, a caché ni a Atlas.

**No se corrigió este segundo bloqueo.** El siguiente ajuste debe definir una
representación explícita y consistente para esos identificadores en el catálogo,
su firma y las comparaciones con asignaciones actuales al sincronizar. No basta
convertir cualquier objeto a string indiscriminadamente: preservar propietario,
CSRF, alcance, tarifa y validación de la firma. Después debe probarse el recorrido
restante; aquí no se presupone que no aparezcan otras incompatibilidades.

## Cambios de esta continuación

- `administracion/tarifas_automaticas.py`: admite ObjectId, clave interna
  `v2:o<hex>:u<unidad>:p<precio>:a0`, conservando v1 para enteros. Lee el PK desde
  la columna real del modelo (`_id` en esta rama), valida el índice físico oficial
  y utiliza atomic del backend oficial en su rama ORM. Conserva precios enteros,
  normalización, inmutabilidad y controles de unicidad.
- `pruebas/ensayo_offline_backend_oficial.py`: reproducción acotada hasta el
  bloqueo, con nueve comprobaciones aprobadas, captura de errores y lecturas BSON.
- `pruebas/ensayo_offline_backend_oficial.cjs`: Edge/CDP reutilizado; cuenta por
  stdin, perfil nuevo y captura del estado/HTTP. No extrae la sesión habitual.
- Este documento y referencia en el informe del ensayo inicial.

No se tocaron offline_views.py, reglas de autorización, PWA, modelos, migraciones
o dependencias en esta continuación. El auditor antiguo de catálogo y los otros
servicios no se certifican compatibles con la clave v2 por este ensayo.

## Reproducir el bloqueo

Desde la copia `agrokodit-django52-base-vacia`, con el venv ya preparado:

```powershell
$mongod = 'C:\Users\javie\AppData\Local\AgroKODIT\detalle_personal\2026-12-06_431d73c4\bin\mongod.exe'
.\.venv\Scripts\python.exe -B pruebas\ensayo_offline_backend_oficial.py --mongod $mongod --ejecutar
```

Requiere Node y Edge ya instalados, puerto 8012 libre y el MongoDB portable indicado.
No termina procesos que ocupen el puerto. Se espera **salida 1** por el bloqueo
de preparación, no un ensayo aprobado. El tramo de captura y sincronización aún
no está implementado en el ejecutor porque no se ha superado esa precondición.

Evidencias locales excluidas de Git:
`artefactos/offline_backend_oficial_2026-12-08/`: resultados antes/después,
traza exacta, estados HTTP y `planillera-preparacion.png`. Los logs/dbpaths y
perfiles desechables originales se conservan en TEMP; no se borró almacenamiento
habitual ni pendientes. El runner cierra únicamente su servidor y MongoDB.

La primera ejecución falló en la fixture porque se reutilizó el objeto User que
el servicio había activado mediante UPDATE en base pero que seguía inactivo en
memoria. Se corrigió el montaje releyendo la cuenta, igual que una petición real;
no se cambió la autorización del producto. Los resultados distinguen ese error
del fallo de tarifa y del bloqueo actual del catálogo.

**Verificación final:** nueve comprobaciones aprobadas antes del bloqueo;
preparación 500 reproducida en dos bases nuevas/perfiles nuevos, misma causa;
conteo BSON directo de entregas=0. No pruebas de concurrencia, Android, Atlas,
sincronización o Historial de esa entrega. Sin integración en main.
