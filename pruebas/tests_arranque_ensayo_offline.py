"""Protecciones y arranque Django/Djongo reales, con transporte y navegador simulados."""
from contextlib import ExitStack, redirect_stdout
from copy import deepcopy
import importlib.util
import json
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


RAIZ = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    'web_ensayo', RAIZ / 'herramientas/locales/iniciar_ensayo_offline.py')
web = importlib.util.module_from_spec(spec)
spec.loader.exec_module(web)
FICTICIOS = {'AGROKODIT_ENSAYO_HOST': 'ficticio.aislado.mongodb.net',
             'AGROKODIT_ENSAYO_USER': 'usuario_ficticio_ensayo',
             'AGROKODIT_ENSAYO_PASSWORD': 'clave-ficticia-solo-pruebas'}
SISTEMA = {k: os.environ[k] for k in ('SystemRoot', 'WINDIR', 'PATH', 'TEMP', 'TMP') if k in os.environ}


class ArranqueEnsayoTests(unittest.TestCase):
    def setUp(self):
        self.patches = ExitStack()
        self.addCleanup(self.patches.close)
        self.patches.enter_context(patch.dict(os.environ, {**SISTEMA, **FICTICIOS}, clear=True))
        for nombre in ('socket.socket.connect', 'socket.create_connection', 'socket.getaddrinfo',
                       'pymongo.MongoClient'):
            self.patches.enter_context(patch(nombre, side_effect=AssertionError('Red prohibida')))

    def configurar(self):
        return web.configuracion(*web.ensayo.leer_variables())

    def persistente(self):
        return web.entorno_persistente(*web.ensayo.leer_variables()[:2])

    def test_destino_fijo_sin_settings_privados_ni_opciones_de_la_terminal(self):
        with patch.dict(os.environ, {'INVITACIONES_ACTIVAS': '1', 'AUTORREGISTRO_ACTIVO': '1',
                                    'AGROKODIT_CONN_MAX_AGE': '60',
                                    'AGROKODIT_DIAGNOSTICO_TIEMPOS': '1',
                                    'AGROKODIT_COMPARAR_CONEXIONES': '1'}):
            datos = self.configurar()
        self.assertEqual(set(datos['DATABASES']), {'default'})
        destino = datos['DATABASES']['default']
        self.assertEqual(destino['NAME'], 'agrokodit_ensayo')
        self.assertEqual(destino['CLIENT']['authSource'], 'admin')
        self.assertNotIn('connect', destino['CLIENT'])  # Djongo ya pasa connect=False.
        self.assertFalse(datos['DEBUG'])
        self.assertEqual(datos['DATABASE_ROUTERS'], [])
        self.assertEqual(datos['ALLOWED_HOSTS'], ['127.0.0.1'])
        self.assertEqual(datos['ROOT_URLCONF'], 'agrokodit.urls')
        self.assertIn('django.middleware.csrf.CsrfViewMiddleware', datos['MIDDLEWARE'])
        self.assertIn('administracion.sesion_views.RespuestaPrivadaMiddleware', datos['MIDDLEWARE'])
        for bandera in ('INVITACIONES_ACTIVAS', 'AUTORREGISTRO_ACTIVO', 'COSECHA_REPORTES_ACTIVOS',
                        'COSECHA_TRAZABILIDAD_ACTIVA', 'AGROKODIT_DIAGNOSTICO_TIEMPOS'):
            self.assertIs(datos[bandera], False)

    def test_otras_bases_rechazadas_sin_caer_en_la_habitual(self):
        for base in ('agrokodit_db', 'agrokodit_pruebas', ''):
            with self.subTest(base=base), patch.dict(os.environ, {'AGROKODIT_ENSAYO_DB': base}):
                with self.assertRaises(web.ensayo.ErrorEjecucion):
                    self.configurar()
        original = self.configurar()
        for campo, valor in (('NAME', 'agrokodit_db'), ('ENGINE', 'sqlite3')):
            destino = deepcopy(original['DATABASES']['default'])
            destino[campo] = valor
            with self.assertRaises(web.ensayo.ErrorEjecucion):
                web.ensayo.revisar_destino(destino, FICTICIOS['AGROKODIT_ENSAYO_HOST'],
                                         FICTICIOS['AGROKODIT_ENSAYO_USER'])

    def test_sin_credenciales_no_usa_configuracion_habitual(self):
        for clave in FICTICIOS:
            with self.subTest(clave=clave), patch.dict(os.environ, {clave: ''}):
                with self.assertRaises(web.ensayo.ErrorEjecucion):
                    web.ensayo.leer_variables()

    def test_no_reutiliza_un_settings_module_previo(self):
        with patch.dict(os.environ, {'DJANGO_SETTINGS_MODULE': 'agrokodit.settings'}), \
                patch.object(web, 'buscar_navegador') as buscar, redirect_stdout(StringIO()):
            self.assertEqual(web.main(), 2)
        buscar.assert_not_called()

    def test_clave_y_perfil_persistentes_sin_heredar_credenciales(self):
        with tempfile.TemporaryDirectory() as carpeta, patch.dict(os.environ, {'LOCALAPPDATA': carpeta}), \
                patch.object(web.subprocess, 'Popen') as abrir:
            original = dict(os.environ)
            clave, perfil = self.persistente()
            perfiles = [web.abrir_navegador(Path('Edge-ficticio.exe'), perfil)]
            marcador = perfil / 'pendiente-ficticio.txt'
            marcador.write_text('conservar', encoding='utf-8')
            otra_clave, otro_perfil = self.persistente()
            perfiles.append(web.abrir_navegador(Path('Edge-ficticio.exe'), otro_perfil))
            self.assertEqual(clave, otra_clave)
            self.assertEqual(*perfiles)
            self.assertEqual(marcador.read_text(encoding='utf-8'), 'conservar')
            archivo = Path(carpeta) / 'AgroKODIT/ensayo_offline/clave-web-v1.dpapi'
            self.assertNotIn(clave.encode(), archivo.read_bytes())
            for perfil, llamada in zip(perfiles, abrir.call_args_list):
                self.assertTrue(perfil.is_dir())
                self.assertTrue(perfil.is_relative_to(Path(carpeta)))
                self.assertEqual(llamada.args[0][-1], web.URL)
                self.assertIn('--user-data-dir=' + str(perfil), llamada.args[0])
                self.assertNotIn('--incognito', llamada.args[0])
                self.assertEqual(llamada.kwargs['env'], {**SISTEMA, 'LOCALAPPDATA': carpeta})
            self.assertEqual(dict(os.environ), original)

    def test_sin_localappdata_no_hay_fallback_a_temp(self):
        with patch.dict(os.environ, {'LOCALAPPDATA': ''}):
            with self.assertRaises(web.ensayo.ErrorEjecucion):
                self.persistente()

    def test_no_reutiliza_estado_privado_con_otro_destino_o_identidad(self):
        with tempfile.TemporaryDirectory() as carpeta, patch.dict(os.environ, {'LOCALAPPDATA': carpeta}):
            self.persistente()
            archivo = Path(carpeta) / 'AgroKODIT/ensayo_offline/clave-web-v1.dpapi'
            original = archivo.read_bytes()
            for variable, otro in (('AGROKODIT_ENSAYO_HOST', 'otro.aislado.mongodb.net'),
                                   ('AGROKODIT_ENSAYO_USER', 'otro_usuario_ficticio')):
                with self.subTest(variable=variable), patch.dict(os.environ, {variable: otro}):
                    with self.assertRaises(web.ensayo.ErrorEjecucion):
                        self.persistente()
                self.assertEqual(archivo.read_bytes(), original)

    def test_estado_privado_no_puede_quedar_en_el_proyecto(self):
        with patch.dict(os.environ, {'LOCALAPPDATA': str(RAIZ)}):
            with self.assertRaises(web.ensayo.ErrorEjecucion):
                self.persistente()

    def test_clave_ausente_o_corrupta_no_se_regenera_sobre_un_perfil(self):
        for caso in ('ausente', 'corrupta'):
            with self.subTest(caso=caso), tempfile.TemporaryDirectory() as carpeta, \
                    patch.dict(os.environ, {'LOCALAPPDATA': carpeta}):
                _, perfil = self.persistente()
                perfil.mkdir(parents=True)
                archivo = Path(carpeta) / 'AgroKODIT/ensayo_offline/clave-web-v1.dpapi'
                if caso == 'ausente':
                    archivo.unlink()
                else:
                    archivo.write_bytes(b'cifrado-ficticio-corrupto')
                with self.assertRaises(web.ensayo.ErrorEjecucion):
                    self.persistente()
                self.assertTrue(perfil.is_dir())
                self.assertEqual(archivo.exists(), caso == 'corrupta')
                if archivo.exists():
                    self.assertEqual(archivo.read_bytes(), b'cifrado-ficticio-corrupto')

    def test_navegador_ausente_no_abre_perfil_habitual(self):
        with patch.object(Path, 'is_file', return_value=False), self.assertRaises(web.ensayo.ErrorEjecucion):
            web.buscar_navegador()

    def proceso(self, caso):
        with tempfile.TemporaryDirectory() as carpeta:
            entorno = {**SISTEMA, **FICTICIOS, 'CASO': caso, 'LOCALAPPDATA': carpeta}
            resultado = subprocess.run([sys.executable, '-B', '-c', RECORRIDO], cwd=RAIZ, env=entorno,
                                       capture_output=True, text=True, timeout=30)
        self.assertEqual(resultado.returncode, 0, resultado.stdout + resultado.stderr)
        self.assertNotIn(FICTICIOS['AGROKODIT_ENSAYO_PASSWORD'], resultado.stdout + resultado.stderr)
        self.assertNotIn(FICTICIOS['AGROKODIT_ENSAYO_HOST'], resultado.stdout + resultado.stderr)
        self.assertNotIn(FICTICIOS['AGROKODIT_ENSAYO_USER'], resultado.stdout + resultado.stderr)
        self.assertIn('RECORRIDO VERIFICADO', resultado.stdout)

    def test_inicializacion_real_django_djongo_wsgi_solo_lectura_y_sin_red(self):
        self.proceso('correcto')

    def test_puerto_ocupado_detiene_antes_de_conectar(self):
        self.proceso('puerto')

    def test_db_fisica_incorrecta_no_abre_navegador(self):
        self.proceso('base')

    def test_destino_incorrecto_no_crea_estado_privado(self):
        self.proceso('destino')

    def test_permisos_sobre_otras_bases_no_abren_navegador(self):
        self.proceso('permisos')

    def test_error_de_conexion_no_expone_secretos_ni_abre_navegador(self):
        self.proceso('conexion')

    def test_identidad_no_verificada_no_abre_navegador(self):
        self.proceso('identidad')

    def test_django_preconfigurado_se_rechaza_antes_de_conectar(self):
        self.proceso('preconfigurado')

    def test_ctrl_c_cierra_servidor_y_cliente_sin_borrar_perfil(self):
        self.proceso('interrumpido')

    def test_entrega_y_firma_sobreviven_a_dos_procesos_con_csrf_y_reintento(self):
        with tempfile.TemporaryDirectory() as carpeta:
            for fase in ('preparar', 'sincronizar'):
                entorno = {**SISTEMA, **FICTICIOS, 'LOCALAPPDATA': carpeta, 'FASE': fase}
                resultado = subprocess.run([sys.executable, '-B', '-c', REINICIO], cwd=RAIZ,
                                           env=entorno, capture_output=True, text=True, timeout=45)
                self.assertEqual(resultado.returncode, 0, resultado.stdout + resultado.stderr)
                self.assertIn('REINICIO VERIFICADO: ' + fase, resultado.stdout)
            salida = json.loads((Path(carpeta) / 'resultado.json').read_text())
            self.assertEqual(salida, {'antes': 0, 'firma_alterada': 400,
                                      'primero_creado': True, 'reintento_creado': False, 'despues': 1})


RECORRIDO = r'''
import importlib.abc, io, os, sys
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from herramientas.locales import iniciar_ensayo_offline as web
caso = os.environ['CASO']
eventos = []
class SinSettingsPrivados(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in ('agrokodit.settings', 'agrokodit.datos', 'agrokodit.settings_pruebas',
                        'agrokodit.settings_demostracion'):
            raise AssertionError('Importacion privada o configuracion ajena')
sys.meta_path.insert(0, SinSettingsPrivados())
class Base:
    name = 'agrokodit_db' if caso == 'base' else web.BASE
    def __getitem__(self, nombre):
        raise AssertionError('No consultar colecciones ni crear datos al arrancar')
class Admin:
    def command(self, comando, **opciones):
        assert comando == 'connectionStatus' and opciones == {'showPrivileges': True}
        eventos.append('identidad')
        if caso == 'conexion':
            raise RuntimeError(os.environ['AGROKODIT_ENSAYO_PASSWORD'])
        return {'authInfo': {
            'authenticatedUsers': [{'user': 'otra-identidad-ficticia' if caso == 'identidad' else os.environ['AGROKODIT_ENSAYO_USER'], 'db': 'admin'}],
            'authenticatedUserRoles': [{'role': 'readWrite', 'db': 'agrokodit_db' if caso == 'permisos' else web.BASE}],
            'authenticatedUserPrivileges': [{'resource': {'db': web.BASE, 'collection': ''},
                'actions': ['find', 'insert', 'update', 'createCollection', 'createIndex', 'listCollections', 'listIndexes']}],
        }}
class Cliente:
    admin = Admin()
    def __getitem__(self, nombre):
        assert nombre == web.BASE
        base = Base()
        base.client = self
        return base
    def close(self): eventos.append('cerrar_cliente')
def mongo(**opciones):
    assert opciones['connect'] is False
    assert opciones['host'].endswith('/' + web.BASE)
    assert opciones['username'] == os.environ['AGROKODIT_ENSAYO_USER']
    eventos.append('cliente')
    return Cliente()
class Servidor:
    def __init__(self, direccion, manejador, **opciones):
        assert direccion == ('127.0.0.1', 8011)
        assert opciones == {'allow_reuse_address': False}
        eventos.append('bind')
        if caso == 'puerto': raise OSError('ocupado')
    def set_app(self, app): self.app = app
    def serve_forever(self):
        eventos.append('servir')
        from django.conf import settings
        clave, perfil = web.entorno_persistente(*web.ensayo.leer_variables()[:2])
        assert settings.SECRET_KEY == clave
        assert abrir.call_args.args == (Path('Edge-ficticio.exe'), perfil)
        if caso == 'interrumpido': raise KeyboardInterrupt
        for ruta, esperado, metodo in (('/accounts/login/', 200, 'GET'), ('/planillera/', 302, 'GET'),
                                       ('/manifest.webmanifest', 200, 'GET'),
                                       ('/service-worker.js', 200, 'GET'),
                                       ('/static/administracion/css/tema.css', 200, 'GET'),
                                       ('/planillera/offline/sincronizar/', 403, 'POST')):
            estados = []
            entorno = {'REQUEST_METHOD': metodo, 'PATH_INFO': ruta, 'QUERY_STRING': '',
                       'SERVER_NAME': '127.0.0.1', 'SERVER_PORT': '8011',
                       'SERVER_PROTOCOL': 'HTTP/1.1', 'HTTP_HOST': '127.0.0.1:8011',
                       'REMOTE_ADDR': '127.0.0.1', 'wsgi.url_scheme': 'http',
                       'wsgi.input': io.BytesIO(), 'wsgi.errors': io.StringIO(),
                       'wsgi.version': (1, 0), 'wsgi.multithread': True,
                       'wsgi.multiprocess': False, 'wsgi.run_once': False}
            respuesta = self.app(entorno, lambda estado, cabeceras: estados.append(int(estado.split()[0])))
            contenido = b''.join(respuesta)
            respuesta.close()
            assert estados == [esperado], (ruta, estados)
            if ruta == '/accounts/login/': assert b'csrfmiddlewaretoken' in contenido
        assert eventos.count('cliente') == 1 and eventos.count('identidad') == 1
    def server_close(self): eventos.append('cerrar_servidor')
with ExitStack() as stack:
    # Django 3.1 consulta is_running(); evitar que Python 3.11 cree su socketpair local.
    stack.enter_context(patch('asyncio.get_event_loop', return_value=SimpleNamespace(is_running=lambda: False)))
    for nombre in ('socket.socket.connect', 'socket.socket.connect_ex', 'socket.create_connection', 'socket.getaddrinfo'):
        stack.enter_context(patch(nombre, side_effect=AssertionError('Red prohibida')))
    stack.enter_context(patch('djongo.database.MongoClient', side_effect=mongo))
    stack.enter_context(patch('pymongo.MongoClient', side_effect=AssertionError('Cliente adicional prohibido')))
    stack.enter_context(patch('django.core.servers.basehttp.ThreadedWSGIServer', Servidor))
    stack.enter_context(patch.object(web, 'buscar_navegador', return_value=Path('Edge-ficticio.exe')))
    abrir = stack.enter_context(patch.object(web, 'abrir_navegador', return_value=Path('perfil-ficticio')))
    if caso == 'preconfigurado':
        from django.conf import settings
        settings.configure(DATABASES={'default': {'ENGINE': 'djongo', 'NAME': 'agrokodit_db'}})
    if caso == 'destino':
        os.environ['AGROKODIT_ENSAYO_DB'] = 'agrokodit_db'
    codigo = web.main()
    if caso in ('correcto', 'interrumpido'):
        assert codigo == (130 if caso == 'interrumpido' else 0), (codigo, eventos)
        abrir.assert_called_once()
        assert eventos.index('bind') < eventos.index('cliente') < eventos.index('identidad') < eventos.index('servir')
        assert 'cerrar_servidor' in eventos and 'cerrar_cliente' in eventos
    else:
        assert codigo == 2, (codigo, eventos)
        abrir.assert_not_called()
        assert 'servir' not in eventos
        if caso in ('puerto', 'preconfigurado', 'destino'): assert 'cliente' not in eventos
        else: assert 'cerrar_servidor' in eventos and 'cerrar_cliente' in eventos
        if caso == 'destino': assert not (Path(os.environ['LOCALAPPDATA']) / 'AgroKODIT').exists()
    assert not any(m in sys.modules for m in ('agrokodit.settings', 'agrokodit.datos', 'agrokodit.settings_demostracion'))
print('RECORRIDO VERIFICADO')
'''


REINICIO = r'''
import importlib.abc, json, logging, os, sys, uuid
from contextlib import ExitStack
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from herramientas.locales import iniciar_ensayo_offline as web
class SinSettingsPrivados(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in ('agrokodit.settings', 'agrokodit.datos', 'agrokodit.settings_pruebas'):
            raise AssertionError('Configuracion real bloqueada')
sys.meta_path.insert(0, SinSettingsPrivados())
with ExitStack() as stack:
    for nombre in ('socket.socket.connect', 'socket.create_connection', 'socket.getaddrinfo',
                   'pymongo.MongoClient', 'djongo.database.MongoClient'):
        stack.enter_context(patch(nombre, side_effect=AssertionError('Sin red ni MongoDB')))
    stack.enter_context(patch('asyncio.get_event_loop', return_value=SimpleNamespace(is_running=lambda: False)))
    carpeta = Path(os.environ['LOCALAPPDATA'])
    clave, perfil = web.entorno_persistente(*web.ensayo.leer_variables()[:2])
    cfg = web.configuracion(*web.ensayo.leer_variables())
    cfg['SECRET_KEY'] = clave
    cfg['DATABASES'] = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': str(carpeta / 'ficticios.sqlite3')}}
    cfg['MIGRATION_MODULES'] = {'administracion': None}
    from django.conf import settings
    settings.configure(**cfg)
    import django
    django.setup()
    from django.contrib.auth.models import User
    from django.core.management import call_command
    from django.test import Client
    from django.utils import timezone
    from administracion.models import RegistroCosecha
    logging.getLogger('django.request').setLevel(logging.CRITICAL)
    fase = os.environ['FASE']
    cliente = Client(enforce_csrf_checks=True, HTTP_HOST='127.0.0.1:8011')
    archivo = carpeta / 'entrega-ficticia.json'
    if fase == 'preparar':
        call_command('migrate', run_syncdb=True, verbosity=0)
        from administracion.tests.tests_planillera import PlanilleraTests
        datos = SimpleNamespace()
        PlanilleraTests.setUp(datos)
        datos.huerto.tipo_unidad = 'CAPACHO'
        datos.huerto.save()
        usuario = datos.usuario
    else:
        usuario = User.objects.get(username='11111111-1')
    cliente.force_login(usuario)
    estado = cliente.get('/planillera/offline/estado/')
    assert estado.status_code == 200
    token = estado.json()['csrf']
    if fase == 'preparar':
        captura = timezone.now() - timedelta(hours=1)
        with patch('administracion.offline_views.timezone.now', return_value=captura):
            respuesta = cliente.post('/planillera/offline/preparar/', HTTP_X_CSRFTOKEN=token)
        assert respuesta.status_code == 200
        entrega = {'firma': respuesta.json()['firma'], 'qr': str(datos.cosechador.qr_uuid),
                   'uuid': str(uuid.uuid4()), 'cantidad': 1, 'fecha': (captura + timedelta(minutes=1)).isoformat()}
        archivo.write_text(json.dumps(entrega))
        perfil.mkdir(parents=True)
        (perfil / 'marcador-ficticio').write_text('conservar')
        assert RegistroCosecha.objects.count() == 0
    else:
        assert (perfil / 'marcador-ficticio').read_text() == 'conservar'
        original = archivo.read_bytes()
        entrega = json.loads(original)
        url = '/planillera/offline/sincronizar/'
        antes = RegistroCosecha.objects.count()
        assert cliente.post(url, json.dumps(entrega), content_type='application/json').status_code == 403
        alterada = dict(entrega, firma=entrega['firma'] + '!')
        rechazada = cliente.post(url, json.dumps(alterada), content_type='application/json', HTTP_X_CSRFTOKEN=token)
        assert rechazada.status_code == 400 and RegistroCosecha.objects.count() == 0
        primero = cliente.post(url, json.dumps(entrega), content_type='application/json', HTTP_X_CSRFTOKEN=token)
        assert primero.status_code == 200, 'No se confirmo la entrega ficticia'
        assert primero.json()['confirmado'] == entrega['uuid']
        registro = RegistroCosecha.objects.get()
        assert str(registro.entrega_uuid) == entrega['uuid'] and registro.cantidad == entrega['cantidad']
        assert registro.registrada_en.isoformat() == entrega['fecha']
        assert registro.unidad_aplicada == 'CAPACHO' and registro.tarifa_aplicada == 500
        guardado = RegistroCosecha.objects.values().get()
        repetido = cliente.post(url, json.dumps(entrega), content_type='application/json', HTTP_X_CSRFTOKEN=token)
        assert repetido.status_code == 200 and repetido.json()['confirmado'] == entrega['uuid']
        assert RegistroCosecha.objects.values().get() == guardado
        assert archivo.read_bytes() == original
        salida = {'antes': antes, 'firma_alterada': rechazada.status_code,
                  'primero_creado': primero.json()['creado'], 'reintento_creado': repetido.json()['creado'],
                  'despues': RegistroCosecha.objects.count()}
        (carpeta / 'resultado.json').write_text(json.dumps(salida))
    from django.db import connections
    connections.close_all()
print('REINICIO VERIFICADO: ' + fase)
'''


if __name__ == '__main__':
    unittest.main()
