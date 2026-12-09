# Catálogo firmado y recorrido offline con backend oficial

8/12/2026. Rama `ensayo/django52-base-vacia`, copia aislada. Django 5.2.20,
django-mongodb-backend 5.2.4, PyMongo 4.20.2, Python 3.11.9 y MongoDB 8.0.38 local.
Sin Atlas, main, commit o push. Es un ensayo de base vacía, no una actualización
de los documentos ni del historial de migraciones de agrokodit_db.

**Resultado final: recorrido local completo, 25 comprobaciones aprobadas,
0 → 1 → 1, documento íntegro idéntico tras el reintento e Historial con $500.**

## Causa reproducida antes del cambio

El endpoint real `/planillera/offline/preparar/` falló en signing.dumps con
`TypeError: Object of type ObjectId is not JSON serializable`.
Un observador del ensayo llamó al firmador original, sin sustituir su resultado,
y registró únicamente estas rutas de tipos, nunca sus valores o las firmas:

| Campo del paquete | Tipo previo | Representación preparada |
|---|---|---|
| trabajadores[0].cuartel_id | ObjectId | texto hexadecimal de ese ObjectId |
| trabajadores[0].huerto_id | ObjectId | texto hexadecimal de ese ObjectId |
| trabajadores[0].predio_id | ObjectId | texto hexadecimal de ese ObjectId |
| cuadrillas[0].cuartel_id | ObjectId | texto hexadecimal de ese ObjectId |
| cuarteles_autorizados[0] | ObjectId | texto hexadecimal de ese ObjectId |

Los índices [0] corresponden a la fixture de un trabajador/grupo. La misma
normalización se aplica a todos los elementos de esas listas.

## Cambio funcional mínimo

- `administracion/services.py`: identificador_offline convierte solo ObjectId,
  conserva el tipo de los demás valores y se aplica a los IDs territoriales
  releídos al validar una instantánea offline.
- `administracion/offline_views.py`: aplica ese contrato a los cinco lugares
  anteriores y a la comparación del predio al sincronizar. asignacion reutiliza
  la representación para preparar y para contrastar el estado actual.
- No se usa default=str, un serializador genérico o conversión de todo el paquete.
  No se convierten cantidades, tarifas, fechas, firmas, propietarios o UUID.
- La firma se verifica antes de usar el contenido. Se conserva la comprobación
  de Planillera, propietario, QR, fechas, cuartel/cuadrilla, modalidad y tarifa.
  Los identificadores recibidos no sustituyen las consultas de autorización.

## Evidencia final: navegador y base

Cada ejecución usa otra instancia MongoDB con PID/dbpath/topología comprobados,
replica set en 127.0.0.1 y base nueva. El servidor web de ensayo escucha solo en
127.0.0.1:8012. Edge usa perfil nuevo y CDP real, sin sesiones habituales.
Se conservan los datos ficticios del montaje: tarifa 500, huerto CAPACHO,
cuadrilla individual y Temporero asignado mediante el POST real de RR. HH.

| Paso | Observado en Edge | Comprobación directa / servidor |
|---|---|---|
| Preparación | «Listo para trabajar sin conexión», worker controlando el origen. | POST preparar 200; firma verificada y paquete sin ObjectId residuales. Precio sigue siendo entero 500. |
| Captura offline | Red emulada desconectada; carcasa PWA; formulario real guarda 1 capacho y muestra 1 pendiente. | Lectura de IndexedDB en modo readonly conserva payload y UUID U en memoria. Consulta BSON por el UUID original: **0**. |
| Reconexión | La aplicación sincroniza automáticamente; acuse HTTP 200, creado=true y confirmado=U; después contador 0. | Consulta BSON: **1**. Cantidad=1, unidad_aplicada=CAPACHO, tarifa_aplicada=500. Se conserva el BSON completo para comparar. |
| Reintento | POST desde la misma sesión con exactamente firma, UUID, QR, cantidad y fecha originales; HTTP 200, creado=false y confirmado=U. No se registra otra captura. | Consulta BSON: **1**. Comparación binaria del documento completo idéntica, incluidos _id, UUID, referencias, fecha y tarifa. Se guarda solo su huella en la evidencia consolidada. |
| Historial | Logout POST de Planillera, login real del Temporero y GET /historial/ 200. «1 capacho», «Ganancia confirmada $500», fila con tarifa histórica y ganancia $500. | Importe esperado de este caso: 1 × 500. El documento físico sigue con los mismos valores. Confirmado no significa pagado. |

El payload original se conserva en memoria de Node durante el recorrido, también
si la página cambia al reconectar. No se modifica la cola para fabricar el
reintento ni se exportan su firma, cookies o contraseña a las evidencias.
Se leen completamente los cuerpos de los acuses; no se confunde un contador
reinicializado al cargar otra página con una confirmación de guardado.

## Casos de rechazo

Antes de la captura válida se ejercitaron estas peticiones sobre el endpoint real,
con CSRF y la sesión ficticia de Planillera:

| Caso | Resultado esperado y obtenido | Escritura de entrega |
|---|---|---|
| Cambiar cuartel_id dentro del paquete conservando el MAC anterior | 400, firma no válida. | Ninguna. |
| Catálogo firmado por el propio arnés con otro cuartel_id | 409, asignación actual no coincide. Este caso prueba la validación adicional aunque la firma sea válida. | Ninguna. |
| Catálogo firmado por el arnés con otro propietario | 403. | Ninguna. |

Se verificó count_documents=0 después de esos rechazos. Firmar las variantes
es exclusivamente una acción del arnés con la clave sintética de esa instancia;
no se proporciona un mecanismo de firma al navegador ni se relajan validaciones.

## Montaje y verificación

Archivos de ensayo ampliados: `pruebas/ensayo_offline_backend_oficial.py` y `.cjs`.
`pruebas/settings_backend_oficial.py` fija explícitamente el intervalo vigente
de 60 segundos y las extensiones opcionales de trazabilidad/reportes apagadas,
para no heredar valores de la terminal. No cambia los settings habituales.

El primer ensayo después de corregir el catálogo guardó un pendiente, pero el
arnés interpretó el contador 0 de una navegación nueva como sincronización. No
hubo acuse ni escritura; esa ejecución quedó fallida. Se corrigió **el ensayo**:
ahora espera Network.loadingFinished y verifica el cuerpo del acuse real antes
de leer el contador. No se añadieron pausas ni reintentos para ocultar fallos.
Los perfiles de esos casos se conservaron y no se importaron a otras instancias.

Tras ese ajuste se completaron dos recorridos nuevos en bases/perfiles nuevos.
La ejecución final contiene 25 comprobaciones aprobadas, sin errores del servidor,
conteos [0,1,1] y los dos acuses completos esperados. No hay evidencia de daño
o bloqueo adicional en este recorrido acotado.

Desde la copia aislada y su entorno ya instalado:

```powershell
$mongod = 'C:\Users\javie\AppData\Local\AgroKODIT\detalle_personal\2026-12-06_431d73c4\bin\mongod.exe'
.\.venv\Scripts\python.exe -B pruebas\ensayo_offline_backend_oficial.py --mongod $mongod --ejecutar
```

Comando final: salida **0**. No reinstalar dependencias ni usar el requirements
de Djongo para reproducirlo. Requiere el binario portable 8.0.38 indicado, Node,
Edge y puerto 8012 libre; nunca detiene un servidor ajeno. Los datos sintéticos
y todos los recursos de la PWA se preparan para ese origen de ensayo.

## Evidencias y límites

Carpeta local excluida de Git:
`artefactos/catalogo_offline_backend_oficial_2026-12-08/`:
- `01_reproduccion.json`: fallo original y rutas ObjectId.
- `02_carrera_ensayo.json`: ejecución interrumpida del arnés conservada.
- `03_recorrido_completo.json` y `04_verificacion_final.json`: recorridos nuevos.
- `lista-offline.png`, `un-pendiente.png`, `sincronizada.png`, `historial-500.png`.

Se conservaron los perfiles y evidencias anteriores, sin borrar/importar
pendientes. Las instancias y el servidor propio se cierran al terminar. Una
cola de un caso fallido no debe reutilizarse contra otra instancia/clave.

Este resultado no verifica Atlas, HTTPS publicado, Android, concurrencia, cierres
colectivos, todos los perfiles o recuperación de fallos intermedios. En particular,
services.py todavía usa el atomic estándar en el guardado de cosecha: el recorrido
feliz y el reintento no prueban rollback multidocumento. No se amplió ese ajuste
transaccional en esta tarea ni se certifica la aplicación completa para desplegar.
La tarifa corregida en el ensayo anterior se mantuvo; no se cambiaron fórmulas,
permisos, modelos, migraciones o dependencias en esta continuación.
