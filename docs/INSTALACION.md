# Instalación local

Utiliza un directorio de trabajo independiente y datos ficticios. Los ejemplos de terminal usan PowerShell. Se necesita Python 3.11 con pip y venv, MongoDB Community 8.0 y acceso a `mongod`. Node.js se usa para comprobar el QR y los recursos web. El despliegue fija la revisión de Python en `.python-version`.

## 1. Preparar Python

Desde la carpeta que contiene `manage.py`, abre una terminal sin `DJANGO_SETTINGS_MODULE` definido. Comprueba que el puerto 27162 esté libre y reserva una carpeta nueva fuera del repositorio para MongoDB.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip check
$env:AGROKODIT_LOCAL_SECRET_KEY = python -c "import secrets; print(secrets.token_urlsafe(60))"
$env:AGROKODIT_LOCAL_PORT = "27162"
```

Si la activación está restringida, usa `.\.venv\Scripts\python.exe` en lugar de `python`. Mantén la misma clave privada en las sesiones de trabajo que deban validar firmas anteriores. Generar otra invalida sesiones y puede impedir recuperar pendientes firmados. Conserva la clave fuera del proyecto. `.env.example` es una referencia y Django no carga archivos .env automáticamente.

## 2. Preparar la réplica

Las transacciones requieren una réplica, incluso en un solo equipo. En otra terminal, solo para la primera instalación, crea el directorio. No reutilices una carpeta con datos.

```powershell
$datos = Join-Path $env:LOCALAPPDATA "AgroKODIT-local-mongo"
New-Item -ItemType Directory -Path $datos -ErrorAction Stop
mongod --dbpath "$datos" --bind_ip 127.0.0.1 --port 27162 --replSet agrolocal
```

Deja el proceso activo. En la terminal de Python, inicializa una sola vez el nodo nuevo con PyMongo. Si cambias el puerto, ajústalo también en el comando de arranque.

```powershell
python manage.py shell -i python
```

```python
import os
from pymongo import MongoClient
puerto = int(os.environ["AGROKODIT_LOCAL_PORT"])
cliente = MongoClient("127.0.0.1", puerto, directConnection=True)
cliente.admin.command("replSetInitiate", {"_id": "agrolocal", "members": [{"_id": 0, "host": f"127.0.0.1:{puerto}"}]})
cliente.admin.command("hello").get("isWritablePrimary")
cliente.close()
exit()
```

Espera a que la consulta `hello` devuelva `True` antes de cerrar el cliente. Si el nodo ya está iniciado, omite la inicialización. El servidor solo escucha en el equipo local. Este entorno sin autenticación de MongoDB requiere un equipo de confianza.

## 3. Crear el esquema y la primera cuenta

```powershell
python manage.py check
python manage.py migrate --noinput
python manage.py migrate --check
python manage.py makemigrations --check --dry-run
python manage.py shell -i python
```

La configuración local usa `agrokodit_local`. En una base recién creada, escribe las siguientes instrucciones en la consola de Python. Si hay errores de validación, detente antes de guardar.

```python
from getpass import getpass
from django.contrib.auth.models import User, Group
from django.contrib.auth.password_validation import validate_password
from administracion.permisos import GRUPO_ADMINISTRADOR, es_administrador
u = User(username=input("Usuario nuevo: ").strip())
clave = getpass("Clave privada: ")
validate_password(clave, u)
u.set_password(clave)
u.full_clean()
u.save(force_insert=True)
u.groups.add(Group.objects.get_or_create(name=GRUPO_ADMINISTRADOR)[0])
assert es_administrador(u)
exit()
```

La autorización depende del grupo **Administrador AgroKODIT** y de una cuenta activa. No requiere privilegios de superusuario. No repitas el alta al reiniciar.

## 4. Iniciar y comprobar

Ejecuta `python manage.py runserver` y abre http://127.0.0.1:8000/. Comprueba el inicio de sesión, la navegación administrativa y el cierre. Para las funciones opcionales, sigue la [tabla de activación](DESPLIEGUE.md) con el prefijo `AGROKODIT_LOCAL_` y reinicia Django.

Para detener los dos procesos usa Ctrl+C en cada terminal. Al volver, arranca el mismo directorio con `mongod`, recupera las variables locales y ejecuta Django. Si no hay primario, revisa el puerto y el nombre de réplica. Si falta una opción, comprueba tanto el rol como sus dependencias. Las pruebas del [README](../README.md) crean una base aleatoria con prefijo `test_agro_` y la retiran al finalizar. Usa una instancia de desarrollo independiente.
