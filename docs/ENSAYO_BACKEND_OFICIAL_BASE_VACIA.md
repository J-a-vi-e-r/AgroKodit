# Ensayo acotado: Django 5.2 con MongoDB oficial y base vacía

Fecha local: 8 de diciembre de 2026. Rama `ensayo/django52-base-vacia`, worktree
`../agrokodit-django52-base-vacia`, desde `2db4798b021446d160a6365f511f650a592e3c91`.
Sin commits ni integración en main. No se accedió a Atlas ni se inició/reinició
el servidor habitual. No se copiaron configuración privada, sesiones o datos.

## Resultado comprobado

**27 comprobaciones del ejecutor final aprobadas**, en una instancia MongoDB
8.0.38 nueva, localhost, replica set dedicado, base inicialmente inexistente.
No es una migración de una base Djongo existente.

Entorno independiente instalado:

| Paquete | Versión |
|---|---|
| Python | 3.11.9, Windows |
| Django | 5.2.20 LTS |
| django-mongodb-backend | 5.2.4 |
| PyMongo | 4.20.2 |
| asgiref / sqlparse | 3.13.0 / 0.6.1 |
| dnspython / pytz / tzdata | 2.9.2 / 2026.6 / 2026.6 |

`pip check`: **No broken requirements found.** Djongo no se instaló en este venv.
Los requisitos están fijados en `requirements.backend-oficial.txt`; no combinar
ese archivo con el requirements.txt antiguo, que conserva Djongo.

### Qué se ejecutó realmente

- `check` con el backend oficial: cero incidencias silenciadas.
- Cinco migraciones reales: iniciales de contenttypes, auth, admin,
  administracion y sessions. Sin --fake, sin reproducir 0001–0021.
- `makemigrations --check --dry-run` equivalente mediante call_command:
  **No changes detected**.
- GET del login mediante WSGIHandler, consumiendo/cerrando la respuesta completa:
  200 y enlace Registrarme presente. No se abrió un servidor público.
- Administrador de arranque creado directamente mediante ORM y grupo explícito;
  **esa única cuenta es una fixture, no un alta desde la interfaz**.
- Login real del Administrador, después POST `/registros/` con CSRF para crear
  RR. HH. User y Trabajador activos, contraseña verificable, QR y cargo correctos,
  sin staff/superusuario. No se usó el autorregistro por invitaciones.
- Logout POST y login RR. HH.: redirección a `/recursos-humanos/`, panel 200.
- RR. HH. crea Temporero mediante el mismo POST real; User y Trabajador correctos,
  sin cuartel ni privilegios. Logout/login Temporero y pantalla de inicio 200.
- RR. HH. no puede crear otro RR. HH.; Temporero recibe 403 en Personal de Admin
  y RR. HH.; anónimo vuelve al login. POST sin CSRF rechazado.
- Repetir el RUT del alta devuelve 400 y conserva una sola cuenta y un Trabajador.
- Fallo controlado después de crear cuenta y antes de crear Trabajador: rollback
  sin cuenta huérfana con la API transaccional oficial.

Las interacciones autenticadas usan Django Client con comprobación CSRF real,
middleware/vistas/servicios reales y MongoDB real. No hubo inspección visual de
navegador, Android ni prueba de red/pintado. No hay contraseñas en las evidencias:
son aleatorias por ejecución y no se muestran ni guardan como texto.

## Bloqueos encontrados y ajustes mínimos

| Ejecución | Fallo observado | Corrección en la rama | Verificación posterior |
|---|---|---|---|
| 1 | Migración inicial de Tarifa: `NotSupportedError`, isnull no admitido en índices. | Retirar la condición isnull de UniqueConstraint en el modelo y en la nueva inicial. El backend genera el filtro parcial por tipo. | Migración real exitosa e inspección física: `{clave_automatica:1}`, unique=true, partialFilterExpression=`{clave_automatica:{$type:'string'}}`. No se retiró la unicidad. |
| 2 | Inyección de fallo deja una cuenta al usar transaction.atomic de django.db. | Solo el alta de Personal selecciona atomic de django_mongodb_backend para vendor mongodb. | La misma inyección deja cero cuentas para ese alta. |
| 3 | Inicio del Temporero: AttributeError por django.utils.timezone.utc. | Reemplazar el alias retirado por datetime.timezone.utc en resumen_temporero. | Inicio del Temporero 200; sin cambios en fórmulas. |
| 4 y 5 | Recorrido acotado completo. | Ampliada la verificación final a WSGI, CSRF y alta repetida. | Ejecución 5: 27 comprobaciones aprobadas, salida 0. |

Solo cuatro archivos funcionales existentes cambiaron: `administracion/apps.py`
(ObjectIdAutoField), `models.py` (condición del índice), `personal.py` (atomic
oficial del alta) y `resumen_temporero.py` (alias UTC).

Archivos nuevos: configuración aislada y ejecutor en pruebas; AppConfigs de
contrib; tres migraciones iniciales de contrib y una de los 15 modelos propios,
con sus __init__.py; requisitos fijados y este documento.
Las migraciones antiguas 0001–0021 y su __init__.py conservan el mismo contenido.
Diez archivos tienen distinto final de línea por el checkout Git de Windows;
la comparación textual y el diff no muestran cambios lógicos en ellas.

## Reproducir

Desde la carpeta de la copia aislada, con Python 3.11 disponible:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.backend-oficial.txt
.\.venv\Scripts\python.exe -m pip check
$mongod = 'C:\Users\javie\AppData\Local\AgroKODIT\detalle_personal\2026-12-06_431d73c4\bin\mongod.exe'
.\.venv\Scripts\python.exe -B pruebas\ensayo_backend_oficial.py --mongod $mongod --ejecutar
```

No es necesario recrear un venv que ya contiene esas versiones. La ruta mongod
corresponde al binario 8.0.38 comprobado en este equipo, no se distribuye en Git;
en otro equipo indicar su binario equivalente. El ejecutor rechaza otra versión.
`--generar-migraciones` se utilizó una vez para generar las nuevas iniciales;
no es necesario con los archivos ya preparados en esta rama.

El comando crea su propia instancia/base aleatorias, valida PID, dbpath, puerto
y topología antes de escribir, bloquea conexiones externas y termina únicamente
su mongod al salir. No necesita URI ni credenciales de Atlas. Cada repetición
empieza desde una base vacía. Conserva resultado.json y mongo.log bajo la ruta
TEMP que imprime; no elimina bases/perfiles de otras ejecuciones.

`pruebas.settings_backend_oficial` no importa settings.py/datos.py privados;
rechaza entorno ausente, base agrokodit_db y un puerto que no sea entero local
válido. Se comprobaron esos tres rechazos sin red. No usar manage.py normal en
esta rama sin seleccionar explícitamente la configuración de ensayo.

Evidencia consolidada local, excluida de Git:
`artefactos/backend_oficial_base_vacia_2026-12-08/` conserva los cinco resultados
y un resumen. Las rutas TEMP originales y los fallos se conservan en esos JSON.

## Lo que todavía no está adaptado ni aprobado

- **Sincronización offline fuera de este ensayo.** Tarifas automáticas todavía
  exigen huerto/id numéricos, incompatibles con nuevos ObjectIds; otros atomic,
  guardas de Djongo y accesos directos aún requieren revisión. No llamarlos seguros
  por haber adaptado únicamente el alta de Personal.
- No se ensayaron entrega, invitaciones, edición de Mi perfil, cierre, reparto,
  creación de territorio/cuadrillas, otros perfiles ni compatibilidad de PWA.
- El panel RR. HH. se comprobó con dos trabajadores y catálogos geográficos vacíos.
  El éxito de esas consultas no certifica todos los prefetch ni poblaciones grandes.
- No se probó concurrencia de altas. El rechazo de alta repetida es secuencial.
- Las iniciales nuevas sirven para **una base nueva**. No deben ejecutarse sobre
  agrokodit_db ni usarse para reemplazar su historial aplicado.
- No se preservaron/adoptaron IDs, documentos ni firmas históricas: ese requisito
  fue retirado para este ensayo. No se limpió o recreó ninguna base habitual.

Siguiente ensayo: adaptar y verificar solamente tarifas/control de entrega y el
doble envío del mismo UUID sobre esta base desechable, manteniendo firma, rol,
CSRF y reglas originales. No ejecutar ese trabajo en esta etapa.

**Continuación autorizada del 8/12:** véase
[ensayo offline del backend oficial](ENSAYO_OFFLINE_BACKEND_OFICIAL.md). La tarifa
ya admite ObjectId y se reutiliza sin duplicar en el caso ensayado; apareció otro
bloqueo al serializar el catálogo firmado. El recorrido offline sigue pendiente.

**Continuación posterior del 8/12:** catálogo normalizado y recorrido local
0 → 1 → 1 e Historial $500 comprobados; véase el
[resultado vigente](ENSAYO_CATALOGO_OFFLINE_BACKEND_OFICIAL.md). Esto no valida
la adopción de la base habitual ni todos los servicios de la aplicación.
