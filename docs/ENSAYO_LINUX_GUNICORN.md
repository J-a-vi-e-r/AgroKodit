# Arranque Linux preparado: Django 5.2 + MongoDB oficial

Fecha: 8 de diciembre de 2026. Rama `ensayo/django52-base-vacia`.

## Resultado posterior: VM temporal autorizada, ya retirada

Se reutilizo VirtualBox **7.2.8** existente, sin instalar WSL/Docker, cambiar
Windows ni reiniciar el equipo. La VM propia Debian **12.15**, kernel
**6.1.0-57-amd64**, Python **3.11.2**, arranco con 2 CPU, 2 GiB RAM y un VDI
limitado a **8 GiB**. Se verificaron los checksums de Debian y MongoDB.
La copia de codigo incluyo los cambios sin commit de esta rama, sin secretos,
configuracion privada, bases ni historial Git; se inicializo una rama local
homonima en el invitado y se conservaron hashes de los 173 archivos exportados.

| Comprobacion | Resultado actual |
|---|---|
| Rama aislada y cambios anteriores conservados | Comprobado en Git; main sigue en 2db4798b021446d160a6365f511f650a592e3c91 |
| Venv Linux nuevo, todos los pins incluidos Gunicorn 27.0.1 | Instalacion aprobada; pip check sin conflictos |
| Barreras del ejecutor | 9 pruebas Linux aprobadas, 0.563 s; comprobacion final Windows 9/9, 1.128 s |
| Ejecutor integral real | Salida 1 en comprobar_entorno: CalledProcessError al ejecutar mongod --version |
| MongoDB y esquema desde cero | Bloqueado por SIGILL, salida de shell 132; no se ejecutaron migraciones |
| Gunicorn con DEBUG=False | Aprobado en comprobacion HTTP parcial, sin base de datos |
| GET login anonimo | 200, 8483 bytes; no acredita autenticacion |
| Login de cuenta ficticia y rol | No ejecutado: requiere MongoDB operativo |
| CSS por Nginx | 200, text/css, 4824 bytes, contenido exacto de STATIC_ROOT |
| Worker por Django en /service-worker.js | 200, application/javascript, 9070 bytes, scope / y no-store |

El invitado no expone **AVX/XSAVE**. VBox.log muestra host AVX=1 y guest AVX=0,
AMD-V no disponible y backend **NEM/Windows Hypervisor Platform**. MongoDB
8.0.38 termina con Illegal instruction incluso con --version; la documentacion
[exige AVX](https://www.mongodb.com/docs/v8.0/administration/production-notes/).
No se forzaron capacidades ni se modificaron Hyper-V, VBS o BIOS. No se afirma
que exista un arreglo de configuracion concreto sin otra investigacion.
Conviene continuar el ensayo integral en un alojamiento Linux que exponga AVX.

Las comprobaciones HTTP parciales reutilizan los settings y las rutas reales;
no crean una base, no sustituyen MongoDB ni eluden el bloqueo del ejecutor.
No hubo POST de login ni cuentas AgroKODIT creadas en ese recorrido parcial.

Se encontro una expectativa incorrecta del ensayo: comparaba los bytes CRLF
del archivo Windows con el contenido LF de read_text usado por la vista del
worker. Se reprodujo con 9200 frente a 9070 bytes y 130 CRLF; los contenidos
eran identicos al normalizar esos saltos. Se ajusto solamente la expectativa
textual de pruebas/ensayo_linux_gunicorn.py a read_text UTF-8 y encode UTF-8.
Se conservaron la comparacion completa, las cabeceras y la fuente previa. Las
cuatro comprobaciones finales HTTP pasaron sin cambiar la vista ni el worker.

### Evidencia y limpieza verificadas

Informe y logs fuera de la VM:
`artefactos/linux_gunicorn_2026-12-08_1a2588e4e44/INFORME.md`.
Incluye comandos, fuentes_sha256.json, preparacion.log, pruebas.log/exit,
ensayo.log/exit, resultados HTTP, logs Nginx/Gunicorn, VBox.log y mediciones de
espacio. No contiene claves SSH privadas, cookies ni respuestas privadas.

- Mayor tamano registrado durante conversion: **4.69 GiB**; no es una
  monitorizacion continua. El raw de 3 GiB se retiro antes del arranque Linux.
- Limpieza final: **2833995026 bytes de archivos retirados**, **2.64 GiB**;
  aumento de espacio libre observado: **2834022400 bytes**, tambien 2.64 GiB.
- No se alcanzo el limite autorizado de **12 GiB**. La VM se apago de forma
  ordenada y se eliminaron registro, VDI, seed, claves efimeras, descargas,
  venv y temporales propios. No quedan medios propios registrados ni su carpeta.
- Se conservaron VirtualBox 7.2.8, los repositorios, la rama y las instalaciones
  previas. La evidencia retenida ocupa aproximadamente **0.3 MiB**.
- No se accedio a Atlas, publico nada, inicio el servidor habitual ni hizo commit.

Antes de esta ejecucion no habia Linux utilizable: WSL no estaba instalado y no
habia maquinas VirtualBox registradas. Tras la limpieza tampoco queda la VM.

Los ensayos Windows anteriores siguen documentados por separado. No sustituyen
las comprobaciones Linux pendientes de esquema y autenticacion.

## Preparacion

Archivos nuevos, sin cambiar logica funcional:

- `requirements.linux-ensayo.txt`: incluye todos los pins de
  `requirements.backend-oficial.txt` y fija Gunicorn 27.0.1. **No** combinar con
  el `requirements.txt` antiguo de Djongo.
- `pruebas/settings_linux_ensayo.py`: reutiliza los settings aislados del backend
  oficial; anade solo STATIC_ROOT temporal. DEBUG=False, base aleatoria
  `agrokodit_wsgi_<16 hex>`, MongoDB 127.0.0.1, invitaciones/diagnostico apagados.
  No importa settings.py/datos.py privados.
- `pruebas/ensayo_linux_gunicorn.py`: crea instancia MongoDB propia, verifica
  PID/dbPath/interfaz/base inexistente **antes de escribir**, inicia replica set,
  aplica las cinco iniciales reales, comprueba grafo sin pendientes ni cambios
  de modelo y ejecuta collectstatic. No aplica el historial Djongo 0001-0021.
  Crea un Administrador ficticio por ORM/grupo; no pretende probar aqui el alta
  desde la interfaz, ya ensayada por separado.
- `pruebas/tests_linux_gunicorn.py`: comprobaciones sin red del aislamiento.

El ejecutor limpia las opciones heredadas de configuracion para sus hijos:
no reutiliza proxies, URI privadas ni GUNICORN_CMD_ARGS. La clave ficticia es
aleatoria y solo vive en memoria/entorno del ensayo; no se exportan cookies,
contrasenas ni respuestas. No requiere credenciales ni acceso a Atlas.

## Requisitos para ejecutar lo pendiente

Una distribucion Linux accesible (WSL2, VM o equipo Linux local), con Git,
Python **3.11** + venv/pip, binario **Linux** de MongoDB **8.0.38**, Nginx y las
bibliotecas del sistema requeridas por esos binarios. Ejecutar sin root/sudo.
Gunicorn es para UNIX: no se sustituye este ensayo por runserver en Windows.

Usar **esta copia de trabajo completa**, incluidos los archivos todavia sin
commit. Clonar solamente main o el HEAD actual no contiene la candidata.
No copiar el venv Windows ni configuracion privada. En WSL, una vez instalado,
la copia actual estaria en:

```bash
cd '/mnt/c/Users/javie/OneDrive/Escritorio/Archivos/clases/Poyecto Integrado/Evaluacion 2/agrokodit-django52-base-vacia'
```

En otro equipo Linux, entrar en la carpeta que contenga esa misma copia
completa y su rama de ensayo. Las rutas de binarios se resuelven con command -v;
MongoDB debe ser la version fijada o el ejecutor se detiene.

## Comandos reproducibles del recorrido integral

Desde la raiz de la rama:

```bash
( set -eu
git branch --show-current  # debe decir ensayo/django52-base-vacia
MONGOD="$(command -v mongod)"
NGINX="$(command -v nginx || echo /usr/sbin/nginx)"
test -x "$MONGOD" && test -x "$NGINX" || exit 1
ENSAYO_ENV="$(mktemp -d /tmp/agrokodit-linux-venv-XXXXXXXX)"
python3.11 -m venv "$ENSAYO_ENV/venv"
"$ENSAYO_ENV/venv/bin/python" -m pip install --only-binary=:all: -r requirements.linux-ensayo.txt
"$ENSAYO_ENV/venv/bin/python" -m pip check
"$ENSAYO_ENV/venv/bin/python" -B -m unittest pruebas.tests_linux_gunicorn -v
"$ENSAYO_ENV/venv/bin/python" -B pruebas/ensayo_linux_gunicorn.py --mongod "$MONGOD" --nginx "$NGINX" --ejecutar
)
```

Si los binarios no estan en PATH, usar sus rutas absolutas en MONGOD/NGINX.
No usar servicios MongoDB preexistentes: el ejecutor arranca su propio PID y
puerto libre. Ni la base ni sus puertos pueden apuntarse a Atlas por argumentos.

Cadena HTTP preparada:

```text
cliente propio -> Nginx (127.0.0.1:puerto libre)
                 /static/ -> STATIC_ROOT generado por collectstatic
                 resto -> Gunicorn (otro puerto loopback)
                          agrokodit.wsgi:application
                          DJANGO_SETTINGS_MODULE=pruebas.settings_linux_ensayo
                          -> MongoDB propio (tercer puerto loopback)
```

El ejecutor consume las respuestas completas, comprueba POST login con CSRF,
redireccion interna, identidad de la fixture en `/sesion/estado/` y panel 200.
Compara los bytes del CSS `/static/administracion/css/estilos.css?v=ensayo` con
STATIC_ROOT y los de `/service-worker.js` con su fuente. Exige MIME correcto,
`Service-Worker-Allowed: /` y `no-store` en el worker. No usa StaticFilesHandler.
Las cookies y las respuestas se mantienen solo en memoria del cliente propio.

El resultado esperado, todavia no obtenido de forma integral, es salida 0,
diez casos APROBADO y `resultado.json` en
una carpeta nueva `/tmp/agrokodit-linux-XXXXXXXX/` (o TMPDIR del usuario).
Solo contiene versiones y estados de casos. Los logs y datos sinteticos se
conservan alli para diagnosticar fallos; no se versionan. Si falla, salida 1,
etapa/categoria en JSON y se cierran solo los procesos propios. Ctrl+C tambien
ejecuta el cierre. No se eliminan perfiles ni datos de otros ensayos.

## Verificacion anterior, antes de crear la VM (Windows)

```powershell
.\.venv\Scripts\python.exe -B -m unittest pruebas.tests_linux_gunicorn -v
# Ran 9 tests, OK (1,046 s en la ejecucion registrada).
.\.venv\Scripts\python.exe -B pruebas\ensayo_linux_gunicorn.py --mongod /opt/mongodb/bin/mongod --ejecutar
# salida 1: Falta Linux utilizable. No se inicio MongoDB/Django/Gunicorn/Nginx.
```

Inicialmente tres casos del montaje Windows fallaron: el entorno reducido no
incluia SystemRoot para Winsock ni la ruta temporal del usuario. Se reprodujo
la diferencia con `import asyncio`; se corrigio solo el montaje Windows de las
pruebas. No se debilitaron sus assertions ni se cambiaron los settings base.

## Limites y continuidad hacia HTTPS

Esto prepara HTTP loopback y un proxy de estaticos, **no publica una URL HTTPS**.
La instalacion limpia Linux y el HTTP publico ya se ejecutaron como se indica
arriba; el esquema y el login autenticado siguen pendientes por el bloqueo AVX.
La configuracion Nginx es exclusiva del
ensayo: no es un archivo final de alojamiento ni una configuracion completa de
MIME/TLS/seguridad. No acredita instalacion/control de PWA en navegador, offline
sobre HTTPS, concurrencia, transacciones de todas las operaciones ni despliegue
de la aplicacion completa. No se accedio a Atlas ni se modifico main.

Siguiente paso: ejecutar los comandos en Linux con AVX y conservar resultado.json mas
versiones/logs de fallo, antes de decidir ajustes de alojamiento/TLS. No cambiar
la base habitual ni intentar las nuevas migraciones iniciales sobre sus datos.

Referencias consultadas: [Gunicorn 27.0.1 en PyPI](https://pypi.org/project/gunicorn/27.0.1/)
y [despliegue de estaticos Django 5.2](https://docs.djangoproject.com/en/5.2/howto/static-files/deployment/).
