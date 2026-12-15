# Despliegue en Render

El servicio web recibe HTTPS en el proxy de Render y ejecuta Django con Gunicorn. WhiteNoise sirve los estáticos recopilados. MongoDB Atlas aloja datos y sesiones en una base con transacciones. Los PDF se generan bajo demanda. No guardes respaldos en el sistema de archivos del servicio.

## Configuración del servicio

Utiliza el directorio que contiene `manage.py`. Verifica la versión de `.python-version` en Linux y conserva el servicio existente para mantener su dominio. Configura en el panel las variables privadas. `.env.example` solo enumera los nombres.

| Variable | Finalidad |
|---|---|
| `AGROKODIT_HTTPS_SECRET_KEY` | Clave privada estable de al menos 50 caracteres. Conservar la que firma sesiones y operaciones pendientes. |
| `AGROKODIT_HTTPS_MONGODB_URI` | URI SRV privada autenticada, con TLS y autenticación sobre admin. |
| `AGROKODIT_HTTPS_ATLAS_HOST` | Nombre exacto del clúster aprobado, sin esquema ni puerto. |
| `AGROKODIT_HTTPS_DB_NAME` | Base autorizada por la configuración de producción. |
| `AGROKODIT_HTTPS_HOST` | Dominio del servicio, derivado de `RENDER_EXTERNAL_HOSTNAME`. |
| `PORT` | Puerto asignado por Render. |

**Build Command**

```bash
export AGROKODIT_HTTPS_HOST="$RENDER_EXTERNAL_HOSTNAME" && bash build_render.sh
```

**Start Command**

```bash
export AGROKODIT_HTTPS_HOST="$RENDER_EXTERNAL_HOSTNAME" && python -m gunicorn --env DJANGO_SETTINGS_MODULE=agrokodit.settings_produccion agrokodit.wsgi:application --bind "0.0.0.0:$PORT" --workers 1
```

La construcción instala `requirements-produccion.txt`, comprueba dependencias, ejecuta `collectstatic` y revisa la configuración con `check --deploy`. No migra la base. El módulo `agrokodit.settings_produccion` desactiva DEBUG, exige HTTPS y cookies seguras y valida ambos hosts. El proxy de confianza debe establecer la cabecera de protocolo. Si aparece W004, confirma antes la continuidad de HTTPS y la posibilidad de recuperación. Evalúa HSTS con un plazo corto inicialmente, sin precarga ni extensión automática a subdominios.

## Activación de módulos

Añade a cada sufijo el prefijo `AGROKODIT_HTTPS_`. En el entorno local usa `AGROKODIT_LOCAL_`. Los interruptores admiten `0` y `1`. Ausentes equivalen a desactivados. Configura primero las dependencias y valida los permisos con datos ficticios.

| Sufijo | Condición previa |
|---|---|
| `ASISTENCIA` | Esquema de asistencia e índice único |
| `ESTADISTICAS` | Asistencia activa |
| `TRAZABILIDAD` | Migración de trazas |
| `REPORTES` | Trazabilidad activa |
| `PDF` | Reportes y asistencia activos |
| `PANEL_REPORTES` | PDF activo |
| `ACTIVIDAD` | Esquema de actividad administrativa |
| `OBSERVACIONES` | Esquema de observaciones |
| `INVITACIONES` | Esquema inicial y emisión autorizada |
| `POLITICA_REVISADA` | Revisar la política y definir los textos `RESPONSABLE` y `CONTACTO` |
| `AUTORREGISTRO` | Invitaciones y política revisada. Siempre exige una invitación válida |

El vencimiento absoluto de 8 horas o 24 horas con la sesión recordada se aplica sin interruptor. Verifica que los dispositivos puedan recuperar sus operaciones pendientes con la cuenta correcta.

## Actualización y recuperación

1. Valida primero en una réplica aislada y revisa los cambios de esquema e índices. Restringe las escrituras durante el cambio y comprueba que no haya operaciones pendientes en los equipos participantes.
2. Prepara un respaldo actualizado, comprueba su integridad y restaura una copia aislada. Conserva la versión anterior del servicio y sus ajustes en un entorno privado.
3. En una tarea controlada con la misma versión y variables de producción, exporta `AGROKODIT_HTTPS_HOST` y `DJANGO_SETTINGS_MODULE=agrokodit.settings_produccion`. Revisa `python manage.py migrate --plan`. Solo después de aprobarlo, ejecuta `python manage.py migrate --noinput` una vez y `python manage.py migrate --check`.
4. Valida índices, recuentos, administrador activo y grupo antes de reabrir el servicio. Prueba acceso, protección por rol, CSS, `/manifest.webmanifest`, `/service-worker.js` y un PDF autorizado.
5. Con conexión, permite que la PWA actualice el worker. No borres el almacenamiento del navegador. Verifica una entrega sin conexión y su confirmación única en un entorno aislado.
6. Si hay un fallo, mantén las escrituras suspendidas. Vuelve al código y comandos anteriores solo si son compatibles con el esquema. Para recuperar datos, restaura en aislamiento y valida primero. Concilia las escrituras posteriores al respaldo antes de sustituir datos.
