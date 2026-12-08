"""Web de ensayo exclusiva; no migra, no prepara datos y no carga settings privados."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys


RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
import probar_migraciones_atlas as ensayo

BASE = 'agrokodit_ensayo'
DIRECCION = ('127.0.0.1', 8011)
URL = 'http://127.0.0.1:8011/accounts/login/'


def configuracion(host, usuario, clave):
    ensayo.exigir(ensayo.BASE == BASE, 'La base del ejecutor no coincide con el ensayo autorizado.')
    ensayo.exigir(os.environ.get('AGROKODIT_ENSAYO_DB', BASE) == BASE,
                  'AGROKODIT_ENSAYO_DB debe ser agrokodit_ensayo o estar ausente.')
    datos = ensayo.preparar_configuracion_django(host, usuario, clave)
    ensayo.revisar_destino(datos['DATABASES']['default'], host, usuario)
    datos.update({
        'BASE_DIR': RAIZ, 'ALLOWED_HOSTS': ['127.0.0.1'],
        'ROOT_URLCONF': 'agrokodit.urls', 'DATABASE_ROUTERS': [],
        'INSTALLED_APPS': [
            'django.contrib.admin', 'django.contrib.auth', 'django.contrib.contenttypes',
            'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles',
            'administracion',
        ],
        'MIDDLEWARE': [
            'django.middleware.security.SecurityMiddleware',
            'django.contrib.sessions.middleware.SessionMiddleware',
            'django.middleware.common.CommonMiddleware',
            'django.middleware.csrf.CsrfViewMiddleware',
            'django.contrib.auth.middleware.AuthenticationMiddleware',
            'administracion.sesion_views.RespuestaPrivadaMiddleware',
            'django.contrib.messages.middleware.MessageMiddleware',
            'django.middleware.clickjacking.XFrameOptionsMiddleware',
        ],
        'TEMPLATES': [{
            'BACKEND': 'django.template.backends.django.DjangoTemplates',
            'APP_DIRS': True, 'DIRS': [],
            'OPTIONS': {'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ]},
        }],
        'LANGUAGE_CODE': 'es', 'USE_I18N': True, 'USE_L10N': True,
        'STATIC_URL': '/static/', 'LOGIN_URL': 'login',
        'LOGIN_REDIRECT_URL': 'inicio', 'LOGOUT_REDIRECT_URL': 'login',
        # Los puertos no separan cookies: nombres propios, además del perfil nuevo.
        'SESSION_COOKIE_NAME': 'agrokodit_ensayo_sessionid',
        'CSRF_COOKIE_NAME': 'agrokodit_ensayo_csrftoken',
        'SESSION_COOKIE_HTTPONLY': True, 'SESSION_COOKIE_SAMESITE': 'Lax',
        'CSRF_COOKIE_SAMESITE': 'Lax', 'SESSION_COOKIE_AGE': 86400,
        'AUTH_PASSWORD_VALIDATORS': [{'NAME': 'django.contrib.auth.password_validation.' + nombre}
                                     for nombre in (
                                         'UserAttributeSimilarityValidator', 'MinimumLengthValidator',
                                         'CommonPasswordValidator', 'NumericPasswordValidator')],
        'INVITACIONES_ACTIVAS': False, 'AUTORREGISTRO_ACTIVO': False,
        'COSECHA_REPORTES_ACTIVOS': False, 'COSECHA_TRAZABILIDAD_ACTIVA': False,
        'AGROKODIT_DIAGNOSTICO_TIEMPOS': False,
    })
    return datos


def buscar_navegador():
    for variable in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA'):
        carpeta = os.environ.get(variable)
        if carpeta:
            archivo = Path(carpeta) / 'Microsoft/Edge/Application/msedge.exe'
            if archivo.is_file():
                return archivo
    raise ensayo.ErrorEjecucion('Se requiere Microsoft Edge; no se abrirá el navegador habitual.')


def _dpapi(datos, descifrar=False):
    """Protección Windows ligada al usuario actual; sin secretos en argumentos o logs."""
    ensayo.exigir(sys.platform == 'win32', 'Este arranque privado requiere Windows DPAPI.')
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_ubyte))]

    buffer = ctypes.create_string_buffer(datos)
    entrada = Blob(len(datos), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    salida = Blob()
    funcion = getattr(ctypes.windll.crypt32, 'CryptUnprotectData' if descifrar else 'CryptProtectData')
    funcion.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    funcion.restype = wintypes.BOOL
    ensayo.exigir(funcion(ctypes.byref(entrada), None, None, None, None, 1, ctypes.byref(salida)),
                  'No se pudo proteger o abrir la clave privada del ensayo; no se regenerará.')
    liberar = ctypes.windll.kernel32.LocalFree
    liberar.argtypes = [ctypes.c_void_p]
    liberar.restype = ctypes.c_void_p
    try:
        return ctypes.string_at(salida.pbData, salida.cbData)
    finally:
        liberar(salida.pbData)


def entorno_persistente(host, usuario):
    ensayo.exigir(bool(os.environ.get('LOCALAPPDATA')), 'Falta LOCALAPPDATA; no se usará TEMP.')
    carpeta = (Path(os.environ['LOCALAPPDATA']) / 'AgroKODIT/ensayo_offline').resolve()
    ensayo.exigir(not carpeta.is_relative_to(RAIZ), 'El estado privado debe quedar fuera del proyecto.')
    archivo = carpeta / 'clave-web-v1.dpapi'
    perfil = carpeta / 'perfiles/web-v1'
    ensayo.exigir(not archivo.is_symlink() and perfil.resolve().is_relative_to(carpeta),
                  'Ruta privada o perfil inesperados.')
    destino = hashlib.sha256((host + '\0' + usuario + '\0' + BASE).encode()).hexdigest()
    if archivo.exists():
        ensayo.exigir(0 < archivo.stat().st_size <= 4096, 'Archivo privado inválido; no se regenerará.')
        datos = json.loads(_dpapi(archivo.read_bytes(), descifrar=True))
    else:
        ensayo.exigir(not perfil.exists(), 'Falta la clave del perfil existente; no se generará otra.')
        datos = {'version': 1, 'destino': destino, 'clave': secrets.token_urlsafe(48)}
        protegidos = _dpapi(json.dumps(datos).encode())
        carpeta.mkdir(parents=True, exist_ok=True)
        with archivo.open('xb') as privado:
            privado.write(protegidos)
    ensayo.exigir(set(datos) == {'version', 'destino', 'clave'} and datos['version'] == 1
                  and datos['destino'] == destino and isinstance(datos['clave'], str)
                  and re.fullmatch(r'[A-Za-z0-9_-]{64}', datos['clave']),
                  'Estado privado incompatible con este destino; no se reemplazará.')
    return datos['clave'], perfil


def abrir_navegador(ejecutable, perfil):
    # Siempre el mismo perfil exclusivo; conservar también los perfiles anteriores.
    perfil.mkdir(parents=True, exist_ok=True)
    entorno_navegador = {nombre: os.environ[nombre] for nombre in (
        'SystemRoot', 'WINDIR', 'PATH', 'TEMP', 'TMP', 'LOCALAPPDATA', 'APPDATA',
        'USERPROFILE', 'ProgramFiles', 'ProgramFiles(x86)') if nombre in os.environ}
    subprocess.Popen([str(ejecutable), '--user-data-dir=' + str(perfil),
                      '--no-first-run', '--no-default-browser-check', '--disable-sync', URL],
                     env=entorno_navegador)
    return perfil


def main():
    servidor = None
    conexiones = None
    etapa = 'entorno y credenciales exclusivas'
    try:
        ensayo.revisar_entorno()
        from django.conf import settings
        ensayo.exigir(not settings.configured, 'Django ya está configurado; se rechaza reutilizar este proceso.')
        host, usuario, clave = ensayo.leer_variables()
        navegador = buscar_navegador()
        datos = configuracion(host, usuario, clave)
        etapa = 'clave y perfil privados persistentes del ensayo'
        clave_web, perfil = entorno_persistente(host, usuario)
        datos['SECRET_KEY'] = clave_web
        settings.configure(**datos)
        import django
        django.setup()
        from django.db import connections
        from django.core.handlers.wsgi import WSGIHandler
        from django.core.servers.basehttp import ThreadedWSGIServer, WSGIRequestHandler
        from django.contrib.staticfiles.handlers import StaticFilesHandler
        conexiones = connections
        etapa = 'puerto exclusivo 127.0.0.1:8011 (debe estar libre)'
        # Reservar antes de contactar MongoDB. Sin recarga, sondeo HTTP ni puertos alternativos.
        servidor = ThreadedWSGIServer(DIRECCION, WSGIRequestHandler, allow_reuse_address=False)
        etapa = 'destino, identidad y permisos exclusivos de ensayo'
        ensayo.revisar_conexion(connections['default'], host, usuario)
        # Las mismas pantallas y controles; estáticos servidos localmente con DEBUG=False.
        servidor.set_app(StaticFilesHandler(WSGIHandler()))
        etapa = 'perfil independiente del navegador'
        perfil = abrir_navegador(navegador, perfil)
        print('Ensayo exclusivo en ' + URL + ' — detener con Ctrl+C.')
        print('Perfil independiente conservado en: ' + str(perfil))
        print('No se migró ni se prepararon datos. Cierra esta ventana de Edge al terminar.')
        etapa = 'servicio web de ensayo'
        servidor.serve_forever()
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception:
        # Nunca imprimir excepciones de conexión, URI, usuario o contraseña.
        print('NO INICIADO / DETENIDO: revisar ' + etapa + '. Sin retorno a otra configuración.')
        return 2
    finally:
        if servidor is not None:
            servidor.server_close()
        if conexiones is not None:
            conexiones.close_all()


if __name__ == '__main__':
    raise SystemExit(main())
