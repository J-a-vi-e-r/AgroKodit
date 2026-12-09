# Configuracion preparada para Render: solo Atlas nuevo

Rama `ensayo/django52-base-vacia`. Esta etapa no publica ni conecta a Atlas.
No utilizar estos settings con las bases de la instalacion habitual.

## Archivos

- `agrokodit/settings_atlas_ensayo.py`: settings independientes; no importan
  settings.py/datos.py privados ni settings de pruebas localhost.
- `requirements.despliegue-oficial.txt`: incluye los pins anteriores y fija
  WhiteNoise **6.12.0**. No combinar con requirements.txt de Djongo.
- `.python-version`: **3.11.18**. PYTHON_VERSION de Render tiene precedencia:
  dejarla ausente o fijarla tambien a 3.11.18.
- `build_render.sh`: instalacion, pip check, collectstatic y check --deploy.
  No ejecuta migraciones, seeds ni inicializa datos/cuentas.
- `pruebas/tests_settings_atlas_ensayo.py`: casos ficticios sin red ni clientes
  MongoDB; collectstatic solo escribe en una carpeta temporal propia.

## Variables obligatorias, solo en Environment de Render

| Nombre | Contenido que se cargara privadamente |
|---|---|
| AGROKODIT_HTTPS_SECRET_KEY | Clave aleatoria nueva, al menos 50 caracteres; conservarla entre arranques |
| AGROKODIT_HTTPS_MONGODB_URI | URI mongodb+srv con usuario/clave de ensayo, credenciales codificadas como exige MongoDB |
| AGROKODIT_HTTPS_ATLAS_HOST | Hostname exacto del cluster aprobado, sin esquema ni puerto |
| AGROKODIT_HTTPS_DB_NAME | Exclusivamente agrokodit_https_ensayo |
| AGROKODIT_HTTPS_HOST | Hostname asignado por Render, sin https:// ni ruta |

No colocar valores secretos en Git, este documento, comandos, logs o capturas.
La ausencia se informa por nombre de variable; los rechazos no incluyen valores.
No hay valores predeterminados para secretos ni retorno a la configuracion habitual.
La clave no se genera automaticamente al iniciar: cambiarla invalida sesiones y
firmas offline pendientes. No reutilizar la clave habitual.

La URI admite ruta vacia o /agrokodit_https_ensayo; otra base en la ruta se
rechaza por la politica exclusiva de este ensayo. NAME se fija explicitamente
a agrokodit_https_ensayo. authSource=admin identifica la base de autenticacion
de Atlas y NO cambia el destino de trabajo. La URI se valida sin resolver DNS.

Opciones admitidas: retryWrites=true, w=majority, authSource=admin, tls=true,
ssl=true y appName no vacio. Duplicados, opciones desconocidas o TLS inseguro
se rechazan, sin corregirlos silenciosamente. El host debe coincidir con el
hostname aprobado. Esto verifica la configuracion, **no la identidad ni los
permisos reales**: su lectura protegida queda para la etapa Atlas autorizada.

## Comandos para el formulario Render (no ejecutarlos para publicar aun)

Language: Python 3. Branch: ensayo/django52-base-vacia. Root Directory: raiz.

Build Command:

```bash
bash build_render.sh
```

Start Command:

```bash
python -m gunicorn --env DJANGO_SETTINGS_MODULE=agrokodit.settings_atlas_ensayo agrokodit.wsgi:application --bind "0.0.0.0:$PORT" --workers 1
```

El script de build selecciona estos settings explicitamente. El comando de
inicio tambien los impone con --env, sin depender del fallback de wsgi.py.
PORT lo entrega Render. No usar runserver, settings_demostracion, el lanzador
local o el requirements.txt antiguo. No activar GUNICORN_CMD_ARGS ni precargas
adicionales durante el primer ensayo. El build no publica por si solo desde
esta copia local: el despliegue remoto y el push requieren otra autorizacion.

## HTTPS y recursos

DEBUG=False, host concreto, CSRF_TRUSTED_ORIGINS HTTPS, cookies Secure y
redireccion HTTPS. Se reconoce X-Forwarded-Proto del proxy; no se activa
USE_X_FORWARDED_HOST. La limpieza de cabeceras y TLS del proxy real aun se
deben comprobar desde la URL alojada.

HSTS no se habilita antes de comprobar la URL/proxy reales. check --deploy
conserva **security.W004**, sin silenciarlo; no es una certificacion completa
de despliegue. No cambia la duracion de sesion ni la opcion recordar sesion.

WhiteNoise sirve solo /static/ desde STATIC_ROOT (staticfiles/), con gzip y
nombres originales, sin manifest ni renombrado de URLs versionadas. No cachea
paginas privadas. /service-worker.js sigue en la vista Django, con JavaScript,
Service-Worker-Allowed: / y no-store. No se altero ningun recurso PWA/cola.

Invitaciones/autorregistro, diagnostico ampliado y extensiones opcionales de
cosecha quedan apagados, independientemente de variables ajenas de la terminal.
No se carga el mecanismo de comparacion de manage.py. Sesiones y CSRF tienen
nombres de cookie exclusivos de este ensayo y sin dominio compartido.

## Verificacion y limites

Comando de pruebas, en un entorno con los requisitos instalados:

```powershell
.\.venv\Scripts\python.exe -B -m unittest pruebas.tests_settings_atlas_ensayo -v
```

El entorno de desarrollo de esta rama no se modifica automaticamente. Para
esta verificacion WhiteNoise se carga desde una carpeta temporal separada que
se retira al terminar. No instalar Gunicorn en Windows para intentar certificar
su arranque Linux. El pin Python 3.11.18 debe comprobarse efectivamente en Render;
la prueba local usa el Python 3.11.9 ya instalado.

Casos: variables ausentes y clave debil, destinos/hosts ajenos, TLS/opciones
ambiguas, configuracion valida con authSource=admin, carga WSGI, login anonimo,
redireccion HTTPS/proxy, CSRF, CSS normal/gzip, worker raiz, sesion anonima 401,
acceso privado sin sesion y grafo de las cinco iniciales sin leer base.

Pendiente cuando exista URL: version efectiva, build Linux y Gunicorn con estos
settings, TLS/proxy real, identidad/permisos y esquema de Atlas nuevo, login
autenticado/roles, instalacion/control del worker y capacho offline 0 -> 1 -> 1.
No se sustituyen estas comprobaciones por la prueba local ni se crea ningun
dato de negocio en esta etapa. El lector remoto del plan sigue pendiente;
no se ha construido ni ejecutado un acceso a Atlas.

Referencias: [Render y Python](https://render.com/docs/python-version),
[Python 3.11.18](https://www.python.org/downloads/release/python-31118/),
[WhiteNoise 6.12.0](https://pypi.org/project/whitenoise/6.12.0/).

### Resultado local registrado

- Python 3.11.9 Windows, Django 5.2.20 y WhiteNoise 6.12.0 temporal.
- python -B -m unittest pruebas.tests_settings_atlas_ensayo -v:
  9 casos aprobados, 16.608 s, con subcasos de rechazo y HTTP; cero intentos
  de DNS, socket o MongoClient.
- python -B -m unittest pruebas.tests_linux_gunicorn -v:
  9 regresiones aprobadas, 1.093 s.
- Git Bash --noprofile --norc -n build_render.sh: salida 0.
- check --deploy mediante las comprobaciones Django: cero errores, W004 no
  silenciado. No se ejecuto el build completo con pip/Gunicorn en Windows.
- El caso inicial de variables ausentes fallo antes de crear el modulo y paso
  despues; las comprobaciones no sustituyen los checks alojados pendientes.

Los archivos funcionales anteriores, configuracion privada, modelos y
migraciones no cambiaron durante este paso. No hay commit, push ni acceso Atlas.