"""Ensayo local Linux + Gunicorn + Nginx + MongoDB propio. Nunca Atlas."""
import argparse
from contextlib import ExitStack
from http.cookiejar import CookieJar
from html.parser import HTMLParser
from importlib.metadata import version
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import (HTTPCookieProcessor, HTTPRedirectHandler, ProxyHandler,
                            Request, build_opener)

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))


class EnsayoDetenido(RuntimeError):
    pass


def exigir(condicion, mensaje):
    if not condicion:
        raise EnsayoDetenido(mensaje)


def comprobar_entorno(mongod, nginx):
    # Antes de importar Django/PyMongo, abrir sockets o crear archivos/procesos.
    exigir(sys.platform == 'linux', 'Falta Linux utilizable; no se ejecuta en Windows.')
    exigir(sys.version_info[:2] == (3, 11), 'Usar Python 3.11 en el ensayo.')
    exigir(sys.prefix != sys.base_prefix, 'Usar un entorno virtual nuevo.')
    exigir(os.geteuid() != 0, 'Ejecutar sin root/sudo, con los permisos del usuario del ensayo.')
    rama = subprocess.check_output(['git', 'branch', '--show-current'], cwd=RAIZ, text=True).strip()
    exigir(rama == 'ensayo/django52-base-vacia', 'Rama de ensayo incorrecta.')
    for nombre in (mongod, nginx):
        exigir(Path(nombre).is_file() and os.access(nombre, os.X_OK), 'Falta binario Linux ejecutable.')
    mongo_version = subprocess.check_output([mongod, '--version'], text=True, timeout=10)
    exigir('v8.0.38' in mongo_version, 'Se requiere MongoDB 8.0.38, igual al ensayo anterior.')
    paquetes = []
    for archivo in ('requirements.backend-oficial.txt', 'requirements.linux-ensayo.txt'):
        for linea in (RAIZ / archivo).read_text(encoding='utf-8').splitlines():
            if '==' in linea and not linea.startswith('#'):
                nombre, fijada = linea.strip().split('==')
                exigir(version(nombre) == fijada, 'Version instalada diferente: ' + nombre)
                paquetes.append(nombre)
    versiones = {nombre: version(nombre) for nombre in paquetes}
    versiones.update(Python=sys.version.split()[0], MongoDB='8.0.38',
        Nginx=subprocess.check_output([nginx, '-v'], stderr=subprocess.STDOUT, text=True, timeout=10).strip())
    return versiones


def entorno_hijo(carpeta, puerto, nombre):
    # No heredar configuracion privada, proxies, PYTHONPATH ni GUNICORN_CMD_ARGS.
    entorno = {k: os.environ[k] for k in ('PATH', 'HOME', 'LANG', 'LC_ALL', 'TMPDIR') if k in os.environ}
    entorno.update(DJANGO_SETTINGS_MODULE='pruebas.settings_linux_ensayo',
        PYTHONPATH=str(RAIZ), PYTHONDONTWRITEBYTECODE='1',
        AGROKODIT_OFICIAL_BASE=nombre, AGROKODIT_OFICIAL_PUERTO=str(puerto),
        AGROKODIT_OFICIAL_CLAVE=secrets.token_urlsafe(48), AGROKODIT_LINUX_CARPETA=str(carpeta))
    return entorno


def puerto_libre():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def esperar(comprobacion, procesos):
    limite = time.monotonic() + 35
    while time.monotonic() < limite:
        exigir(all(p.poll() is None for p in procesos), 'Un proceso propio termino; revisar logs locales.')
        try:
            if comprobacion():
                return
        except (OSError, URLError):
            pass
        # Sondeo de disponibilidad, no una pausa dentro de la aplicacion.
        time.sleep(.1)
    raise EnsayoDetenido('Agotado el plazo de arranque; revisar logs locales.')


def detener(proceso):
    if proceso.poll() is None:
        proceso.terminate()
        try:
            proceso.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proceso.kill()  # Solo el PID creado por este ejecutor, nunca procesos ajenos.
            proceso.wait(timeout=5)


class SinRedireccion(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class TokenCSRF(HTMLParser):
    def __init__(self):
        super().__init__()
        self.token = None

    def handle_starttag(self, tag, attrs):
        datos = dict(attrs)
        if tag == 'input' and datos.get('name') == 'csrfmiddlewaretoken':
            self.token = datos.get('value')


def configuracion_nginx(carpeta, publico, wsgi):
    # Prefijo temporal controlado por tempfile, sin nombres/valores del usuario.
    return f'''worker_processes 1;
pid "{carpeta}/nginx.pid";
error_log "{carpeta}/nginx-error.log";
events {{ worker_connections 64; }}
http {{
    access_log off;
    client_body_temp_path "{carpeta}/body";
    proxy_temp_path "{carpeta}/proxy";
    types {{ text/css css; application/javascript js; }}
    server {{
        listen 127.0.0.1:{publico};
        server_name 127.0.0.1;
        location /static/ {{ alias "{carpeta}/static/"; }}
        location / {{
            proxy_set_header Host $http_host;
            proxy_pass http://127.0.0.1:{wsgi};
        }}
    }}
}}
'''


def ejecutar(mongod, nginx, versiones):
    from pymongo import MongoClient
    from pymongo.errors import PyMongoError
    from pruebas.ensayo_historial_temporero import SinConfiguracionReal
    from pruebas.ensayo_entrada_wsgi import red_local

    carpeta = Path(tempfile.mkdtemp(prefix='agrokodit-linux-')).resolve()
    carpeta.chmod(0o700)
    (carpeta / 'datos').mkdir()
    mongo_puerto, wsgi_puerto, publico = puerto_libre(), puerto_libre(), puerto_libre()
    exigir(len({mongo_puerto, wsgi_puerto, publico}) == 3, 'Puertos repetidos; no arrancar.')
    nombre = 'agrokodit_wsgi_' + secrets.token_hex(8)
    entorno = entorno_hijo(carpeta, mongo_puerto, nombre)
    os.environ.update(entorno)
    sys.meta_path.insert(0, SinConfiguracionReal())
    resultados = {'versiones': versiones, 'casos': [], 'entorno': 'Linux-loopback-base-nueva'}
    etapa = 'inicio'

    def aprobado(caso, condicion):
        exigir(condicion, 'Fallo: ' + caso)
        resultados['casos'].append({'caso': caso, 'resultado': 'APROBADO'})
        print('APROBADO:', caso)

    with ExitStack() as recursos:
        recursos.enter_context(red_local({mongo_puerto, wsgi_puerto, publico}))
        def iniciar(comando, log):
            salida = recursos.enter_context((carpeta / log).open('wb'))
            p = subprocess.Popen(comando, cwd=RAIZ, env=entorno, stdin=subprocess.DEVNULL,
                                 stdout=salida, stderr=subprocess.STDOUT)
            recursos.callback(detener, p)
            return p
        try:
            etapa = 'MongoDB propio'
            mongo = iniciar([mongod, '--dbpath', str(carpeta / 'datos'), '--bind_ip', '127.0.0.1',
                '--port', str(mongo_puerto), '--replSet', 'linux_ensayo', '--oplogSize', '64',
                '--wiredTigerCacheSizeGB', '0.25', '--setParameter',
                'diagnosticDataCollectionEnabled=false'], 'mongo.log')
            cliente = MongoClient('127.0.0.1', mongo_puerto, directConnection=True,
                serverSelectionTimeoutMS=500, connectTimeoutMS=500, socketTimeoutMS=1500)
            recursos.callback(cliente.close)
            def conectado():
                try:
                    return cliente.admin.command('ping')['ok']
                except PyMongoError:
                    return False
            esperar(conectado, [mongo])
            opciones = cliente.admin.command('getCmdLineOpts')['parsed']
            # Comprobar propiedad ANTES de replSetInitiate, migrate o crear fixtures.
            aprobado('MongoDB exclusivo y base inexistente',
                cliente.admin.command('serverStatus')['pid'] == mongo.pid
                and Path(opciones['storage']['dbPath']).resolve() == carpeta / 'datos'
                and opciones['net']['bindIp'] == '127.0.0.1' and opciones['net']['port'] == mongo_puerto
                and not (set(cliente.list_database_names()) - {'admin', 'local', 'config'}))
            cliente.admin.command('replSetInitiate', {'_id': 'linux_ensayo', 'members': [
                {'_id': 0, 'host': '127.0.0.1:' + str(mongo_puerto)}]})
            def primario():
                try:
                    return cliente.admin.command('hello').get('isWritablePrimary')
                except PyMongoError:
                    return False
            esperar(primario, [mongo])

            etapa = 'esquema desde cero'
            import django
            django.setup()
            from django.conf import settings
            from django.core.management import call_command
            from django.db import connection, connections
            from django.db.migrations.executor import MigrationExecutor
            recursos.callback(connections.close_all)
            aprobado('Configuracion efectiva aislada DEBUG=False', settings.DEBUG is False
                and settings.DATABASES['default']['NAME'] == nombre
                and settings.DATABASES['default']['HOST'] == 'mongodb://127.0.0.1:' + str(mongo_puerto)
                and not settings.INVITACIONES_ACTIVAS and not settings.AUTORREGISTRO_ACTIVO
                and not settings.AGROKODIT_DIAGNOSTICO_TIEMPOS)
            call_command('check')
            call_command('migrate', interactive=False, verbosity=0)
            executor = MigrationExecutor(connection)
            esperado = {('administracion', '0001_initial'), ('auth', '0001_initial'),
                        ('contenttypes', '0001_initial'), ('admin', '0001_initial'), ('sessions', '0001_initial')}
            aprobado('Cinco migraciones nuevas aplicadas sin pendientes',
                set(executor.loader.applied_migrations) == esperado
                and not executor.migration_plan(executor.loader.graph.leaf_nodes()))
            call_command('makemigrations', check=True, dry_run=True, verbosity=0)
            call_command('collectstatic', interactive=False, verbosity=0)

            etapa = 'fixture ficticia'
            from django.contrib.auth.models import Group, User
            from administracion.permisos import es_administrador
            clave = secrets.token_urlsafe(30)
            cuenta = User.objects.create_user(username='admin-ficticio-linux', password=clave)
            cuenta.groups.add(Group.objects.create(name='Administrador AgroKODIT'))
            aprobado('Cuenta ficticia con rol explicito', es_administrador(cuenta)
                      and not cuenta.is_staff and not cuenta.is_superuser)
            connections.close_all()  # Gunicorn abrira sus propias conexiones, sin preload.

            etapa = 'Gunicorn y Nginx'
            gunicorn = iniciar([sys.executable, '-B', '-m', 'gunicorn', '--config', '/dev/null',
                '--bind', '127.0.0.1:' + str(wsgi_puerto), '--workers', '1', '--worker-class', 'sync',
                '--timeout', '30', '--graceful-timeout', '5', 'agrokodit.wsgi:application'], 'gunicorn.log')
            conf = carpeta / 'nginx.conf'
            conf.write_text(configuracion_nginx(carpeta, publico, wsgi_puerto), encoding='utf-8')
            subprocess.run([nginx, '-t', '-p', str(carpeta) + '/', '-c', str(conf)],
                           check=True, capture_output=True, timeout=10, env=entorno)
            proxy = iniciar([nginx, '-p', str(carpeta) + '/', '-c', str(conf), '-g', 'daemon off;'], 'proxy.log')
            origen = 'http://127.0.0.1:' + str(publico)
            navegador = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()), SinRedireccion())
            def pedir(ruta, datos=None, **cabeceras):
                peticion = Request(origen + ruta,
                    data=urlencode(datos).encode() if datos is not None else None, headers=cabeceras)
                try:
                    respuesta = navegador.open(peticion, timeout=5)
                except HTTPError as error:
                    respuesta = error
                with respuesta:
                    return respuesta.status, respuesta.headers, respuesta.read()
            esperar(lambda: pedir('/accounts/login/')[0] == 200, [mongo, gunicorn, proxy])
            estado, _, cuerpo = pedir('/accounts/login/')
            parser = TokenCSRF()
            parser.feed(cuerpo.decode('utf-8'))
            aprobado('Login HTTP servido por Gunicorn', estado == 200 and parser.token is not None)

            etapa = 'login real HTTP con CSRF'
            estado, cabeceras, _ = pedir('/accounts/login/', {'username': cuenta.username,
                'password': clave, 'csrfmiddlewaretoken': parser.token}, Referer=origen + '/accounts/login/')
            aprobado('POST login aceptado sin desviar destino', estado == 302 and cabeceras.get('Location') == '/')
            estado, _, cuerpo = pedir('/sesion/estado/')
            sesion = json.loads(cuerpo)
            aprobado('Sesion autenticada de la fixture', estado == 200 and sesion.get('autenticado') is True
                      and sesion.get('cuenta') == str(cuenta.pk) and sesion.get('destino') == '/')
            aprobado('Panel autorizado renderizado', pedir('/')[0] == 200)

            etapa = 'estatico y service worker'
            css = 'administracion/css/estilos.css'
            estado, cabeceras, cuerpo = pedir('/static/' + css + '?v=ensayo')
            aprobado('CSS completo desde STATIC_ROOT por Nginx', estado == 200
                and 'text/css' in cabeceras.get('Content-Type', '')
                and cuerpo == (settings.STATIC_ROOT / css).read_bytes())
            estado, cabeceras, cuerpo = pedir('/service-worker.js')
            aprobado('Worker raiz desde Django, scope y no-cache', estado == 200
                and 'application/javascript' in cabeceras.get('Content-Type', '')
                and cabeceras.get('Service-Worker-Allowed') == '/'
                and 'no-store' in cabeceras.get('Cache-Control', '')
                and cuerpo == (RAIZ / 'administracion/static/administracion/pwa/service-worker.js').read_text(encoding='utf-8').encode('utf-8'))
            resultados['resultado'] = 'APROBADO'
        except BaseException as error:
            resultados.update(resultado='DETENIDO', etapa=etapa, categoria=type(error).__name__)
            raise
        finally:
            (carpeta / 'resultado.json').write_text(json.dumps(resultados, indent=2), encoding='utf-8')
            print('Evidencia local (sin contrasenas ni cookies):', carpeta / 'resultado.json')
    # Se conservan datos sinteticos y logs propios; no se borra almacenamiento ajeno.


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mongod', required=True)
    parser.add_argument('--nginx', default=shutil.which('nginx') or '/usr/sbin/nginx')
    parser.add_argument('--ejecutar', action='store_true')
    args = parser.parse_args()
    try:
        exigir(args.ejecutar, 'Falta --ejecutar para preparar exclusivamente MongoDB desechable.')
        versiones = comprobar_entorno(args.mongod, args.nginx)
        ejecutar(args.mongod, args.nginx, versiones)
    except Exception as error:
        # No imprimir excepciones potencialmente portadoras de configuracion.
        print('NO EJECUTADO / DETENIDO:', str(error) if isinstance(error, EnsayoDetenido) else type(error).__name__)
        if sys.platform != 'linux':
            print('Falta Linux utilizable. No se inicio MongoDB, Django, Gunicorn ni Nginx.')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
