"""Configuracion alojada con valores ficticios. Prohibido conectar a cualquier base."""
from contextlib import ExitStack
import gzip
from importlib.util import find_spec
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
FICTICIOS = {
    'AGROKODIT_HTTPS_SECRET_KEY': 'SOLO-FICTICIO-sin-uso-real-0123456789-abcdefghijklmnopqrstuvwxyz-ABCDEFG',
    'AGROKODIT_HTTPS_MONGODB_URI': 'mongodb+srv://ensayo_ficticio:CLAVE_FICTICIA@cluster-ficticio.abcde.mongodb.net/?retryWrites=true&w=majority',
    'AGROKODIT_HTTPS_ATLAS_HOST': 'cluster-ficticio.abcde.mongodb.net',
    'AGROKODIT_HTTPS_DB_NAME': 'agrokodit_https_ensayo',
    'AGROKODIT_HTTPS_HOST': 'agrokodit-ficticio.onrender.com',
}


def sonda():
    from pruebas.ensayo_historial_temporero import SinConfiguracionReal
    sys.meta_path.insert(0, SinConfiguracionReal())
    intentos = []

    def prohibido(*args, **kwargs):
        intentos.append('bloqueado')
        raise AssertionError('Red o cliente MongoDB prohibidos durante esta prueba.')

    resultado = {}
    with ExitStack() as barreras:
        for nombre in ('connect', 'connect_ex'):
            barreras.enter_context(patch.object(socket.socket, nombre, prohibido))
        barreras.enter_context(patch.object(socket, 'getaddrinfo', prohibido))
        barreras.enter_context(patch('pymongo.mongo_client.MongoClient', prohibido))
        try:
            from django.conf import settings
            resultado.update(debug=settings.DEBUG, base=settings.DATABASES['default']['NAME'],
                engine=settings.DATABASES['default']['ENGINE'], hosts=settings.ALLOWED_HOSTS,
                csrf=settings.CSRF_TRUSTED_ORIGINS, storage=settings.STORAGES['staticfiles']['BACKEND'],
                invitaciones=settings.INVITACIONES_ACTIVAS, autorregistro=settings.AUTORREGISTRO_ACTIVO,
                diagnostico=settings.AGROKODIT_DIAGNOSTICO_TIEMPOS,
                ssl=settings.SECURE_SSL_REDIRECT, cookie_segura=settings.SESSION_COOKIE_SECURE,
                csrf_segura=settings.CSRF_COOKIE_SECURE, authsource=settings.DATABASES['default']['OPTIONS']['authSource'],
                migraciones=settings.MIGRATION_MODULES, middleware=settings.MIDDLEWARE)
            if os.environ.get('PRUEBA_HTTP') == '1':
                import django
                django.setup()
                from django.core.checks import ERROR, run_checks
                from django.core.management import call_command
                from django.db.migrations.loader import MigrationLoader
                from django.test import Client, override_settings
                from django.urls import resolve
                from agrokodit.wsgi import application
                resultado['wsgi_carga'] = callable(application)

                with tempfile.TemporaryDirectory(prefix='agrokodit-https-static-') as carpeta, \
                        override_settings(STATIC_ROOT=carpeta):
                    call_command('collectstatic', interactive=False, verbosity=0, stdout=io.StringIO())
                    cliente = Client(enforce_csrf_checks=True, HTTP_HOST=settings.ALLOWED_HOSTS[0])

                    def get(ruta, **opciones):
                        respuesta = cliente.get(ruta, **opciones)
                        try:
                            contenido = b''.join(respuesta.streaming_content) if respuesta.streaming else respuesta.content
                            return respuesta.status_code, dict(respuesta.headers), contenido, respuesta.cookies
                        finally:
                            respuesta.close()

                    estado, _, contenido, cookies = get('/accounts/login/', secure=True)
                    resultado['login'] = estado == 200 and b'registrarmeLogin' in contenido
                    resultado['csrf_cookie'] = bool(cookies[settings.CSRF_COOKIE_NAME]['secure'])
                    resultado['proxy_https'] = get('/accounts/login/', HTTP_X_FORWARDED_PROTO='https')[0] == 200
                    resultado['http_redirige'] = get('/accounts/login/')[0] == 301
                    resultado['host_ajeno'] = get('/accounts/login/', secure=True, HTTP_HOST='ajeno.invalid')[0] == 400
                    resultado['forwarded_host_ignorado'] = get('/accounts/login/', secure=True,
                        HTTP_X_FORWARDED_HOST='ajeno.invalid')[0] == 200

                    estado, cabeceras, contenido, _ = get('/static/administracion/css/estilos.css?v=tema-neutro-2', secure=True)
                    resultado['css'] = estado == 200 and cabeceras['Content-Type'].startswith('text/css') \
                        and contenido == (Path(carpeta) / 'administracion/css/estilos.css').read_bytes()
                    estado, cabeceras, comprimido, _ = get('/static/administracion/css/estilos.css?v=tema-neutro-2',
                        secure=True, HTTP_ACCEPT_ENCODING='gzip')
                    resultado['css_gzip'] = estado == 200 and cabeceras.get('Content-Encoding') == 'gzip' \
                        and gzip.decompress(comprimido) == contenido
                    estado, cabeceras, contenido, _ = get('/service-worker.js', secure=True)
                    resultado['worker'] = estado == 200 and cabeceras['Content-Type'].startswith('application/javascript') \
                        and cabeceras.get('Service-Worker-Allowed') == '/' and 'no-store' in cabeceras.get('Cache-Control', '') \
                        and contenido == (RAIZ / 'administracion/static/administracion/pwa/service-worker.js').read_text(encoding='utf-8').encode('utf-8')
                    resultado['worker_vista'] = resolve('/service-worker.js').url_name == 'pwa_service_worker'
                    estado, cabeceras, _, _ = get('/sesion/estado/', secure=True)
                    resultado['sesion_anonima'] = estado == 401 and 'no-store' in cabeceras.get('Cache-Control', '')
                    resultado['privado_requiere_login'] = get('/trabajadores/', secure=True)[0] == 302
                    resultado['codigo_no_estatico'] = get('/static/agrokodit/settings_atlas_ensayo.py', secure=True)[0] == 404
                    resultado['sin_metricas'] = not any(k.lower() in ('server-timing', 'x-agro-diagnostico') for k in cabeceras)

                    origen = 'https://' + settings.ALLOWED_HOSTS[0]
                    resultado['sin_csrf'] = cliente.post('/accounts/logout/', secure=True).status_code == 403
                    token = cliente.cookies[settings.CSRF_COOKIE_NAME].value
                    resultado['origen_ajeno'] = cliente.post('/accounts/logout/', secure=True,
                        HTTP_X_CSRFTOKEN=token, HTTP_ORIGIN='https://ajeno.invalid').status_code == 403
                    resultado['csrf_correcto'] = cliente.post('/accounts/logout/', secure=True,
                        HTTP_X_CSRFTOKEN=token, HTTP_ORIGIN=origen).status_code == 302
                    grafo = MigrationLoader(None)
                    resultado['iniciales'] = sorted(grafo.graph.leaf_nodes())
                    checks = run_checks(include_deployment_checks=True)
                    resultado['errores_check'] = [c.id for c in checks if c.level >= ERROR]
                    resultado['avisos_check'] = [c.id for c in checks if c.level < ERROR]
        except Exception as error:
            resultado = {'clase': type(error).__name__, 'error': str(error)}
    resultado['intentos_red'] = len(intentos)
    print(json.dumps(resultado))


class ConfiguracionAtlasEnsayo(unittest.TestCase):
    def ejecutar(self, cambios=None, omitir=(), web=False):
        env = {k: os.environ[k] for k in ('PATH', 'SystemRoot', 'WINDIR', 'TEMP', 'TMP', 'TMPDIR') if k in os.environ}
        env.update(FICTICIOS)
        env.update(cambios or {})
        for nombre in omitir:
            env.pop(nombre, None)
        env['DJANGO_SETTINGS_MODULE'] = 'agrokodit.settings_atlas_ensayo'
        rutas = [str(RAIZ)]
        paquete = find_spec('whitenoise')
        if paquete is not None:
            rutas.append(str(Path(paquete.origin).parents[1]))
        env['PYTHONPATH'] = os.pathsep.join(rutas)
        env['PRUEBA_HTTP'] = '1' if web else '0'
        p = subprocess.run([sys.executable, '-B', str(Path(__file__).resolve()), '--sonda'],
                           cwd=RAIZ, env=env, capture_output=True, text=True, timeout=40)
        self.assertEqual(p.returncode, 0, p.stderr)
        datos = json.loads(p.stdout)
        self.assertEqual(datos['intentos_red'], 0)
        return datos

    def rechazo(self, cambios=None, omitir=()):
        datos = self.ejecutar(cambios, omitir)
        self.assertEqual(datos.get('clase'), 'ImproperlyConfigured', datos)
        self.assertNotIn('CLAVE_FICTICIA', datos['error'])
        self.assertNotIn(FICTICIOS['AGROKODIT_HTTPS_SECRET_KEY'], datos['error'])
        self.assertNotIn('mongodb+srv://', datos['error'])
        return datos['error']

    def test_faltan_variables_explicitas(self):
        mensaje = self.rechazo(omitir=FICTICIOS)
        for nombre in FICTICIOS:
            self.assertIn(nombre, mensaje)

    def test_cada_variable_es_obligatoria(self):
        for nombre in FICTICIOS:
            with self.subTest(variable=nombre):
                self.assertIn(nombre, self.rechazo(omitir=(nombre,)))

    def test_solo_base_nueva(self):
        for base in ('agrokodit_db', 'agrokodit_ensayo', 'otra_base'):
            with self.subTest(base=base):
                self.rechazo({'AGROKODIT_HTTPS_DB_NAME': base})

    def test_uri_y_host_no_permiten_otro_destino(self):
        uris = ('mongodb://127.0.0.1:27017/',
                FICTICIOS['AGROKODIT_HTTPS_MONGODB_URI'].replace('/?', '/agrokodit_db?'),
                FICTICIOS['AGROKODIT_HTTPS_MONGODB_URI'].replace('abcde.mongodb.net', 'otro.mongodb.net'),
                'mongodb+srv://cluster-ficticio.abcde.mongodb.net/',
                'mongodb+srv://[INVALIDO/CLAVE_FICTICIA')
        for uri in uris:
            with self.subTest(tipo=uris.index(uri)):
                self.rechazo({'AGROKODIT_HTTPS_MONGODB_URI': uri})

    def test_tls_y_opciones_ambiguas_rechazadas(self):
        for extra in ('tls=false', 'ssl=false', 'tlsInsecure=true', 'tlsAllowInvalidCertificates=true',
                      'authSource=agrokodit_db', 'w=1', 'retryWrites=true&retryWrites=false'):
            with self.subTest(opcion=extra):
                self.rechazo({'AGROKODIT_HTTPS_MONGODB_URI': FICTICIOS['AGROKODIT_HTTPS_MONGODB_URI'] + '&' + extra})

    def test_hosts_no_aceptan_url_comodin_o_loopback(self):
        for host in ('*', '127.0.0.1', 'https://ejemplo.onrender.com', 'ejemplo.onrender.com/otra'):
            with self.subTest(host=host):
                self.rechazo({'AGROKODIT_HTTPS_HOST': host})

    def test_clave_debil_rechazada(self):
        self.rechazo({'AGROKODIT_HTTPS_SECRET_KEY': 'ficticia'})

    def test_acepta_destino_y_authsource_admin_separados(self):
        uri = FICTICIOS['AGROKODIT_HTTPS_MONGODB_URI'].replace('/?', '/agrokodit_https_ensayo?') + '&authSource=admin'
        datos = self.ejecutar({'AGROKODIT_HTTPS_MONGODB_URI': uri, 'DEBUG': 'true', 'INVITACIONES_ACTIVAS': 'true'})
        self.assertNotIn('error', datos)
        self.assertIs(datos['debug'], False)
        self.assertEqual(datos['base'], 'agrokodit_https_ensayo')
        self.assertEqual(datos['authsource'], 'admin')
        self.assertEqual(datos['engine'], 'django_mongodb_backend')
        self.assertEqual(datos['hosts'], [FICTICIOS['AGROKODIT_HTTPS_HOST']])
        self.assertEqual(datos['csrf'], ['https://' + FICTICIOS['AGROKODIT_HTTPS_HOST']])
        self.assertIs(datos['invitaciones'], False)
        self.assertIs(datos['autorregistro'], False)
        self.assertIs(datos['diagnostico'], False)
        self.assertTrue(datos['ssl'] and datos['cookie_segura'] and datos['csrf_segura'])
        self.assertEqual(datos['middleware'][:2], ['django.middleware.security.SecurityMiddleware', 'whitenoise.middleware.WhiteNoiseMiddleware'])
        self.assertEqual(datos['storage'], 'whitenoise.storage.CompressedStaticFilesStorage')

    def test_http_estaticos_worker_seguridad_y_grafo_sin_base(self):
        datos = self.ejecutar(web=True)
        self.assertNotIn('error', datos)
        for caso in ('wsgi_carga', 'login', 'csrf_cookie', 'proxy_https', 'http_redirige', 'host_ajeno',
                     'forwarded_host_ignorado', 'css', 'css_gzip', 'worker', 'worker_vista', 'sesion_anonima',
                     'privado_requiere_login', 'codigo_no_estatico', 'sin_metricas', 'sin_csrf',
                     'origen_ajeno', 'csrf_correcto'):
            with self.subTest(caso=caso):
                self.assertIs(datos[caso], True)
        self.assertEqual(datos['errores_check'], [])
        self.assertEqual(datos['avisos_check'], ['security.W004'])
        self.assertEqual(datos['iniciales'], [[app, '0001_initial'] for app in (
            'admin', 'administracion', 'auth', 'contenttypes', 'sessions')])


if __name__ == '__main__':
    if '--sonda' in sys.argv:
        sonda()
    else:
        unittest.main()
