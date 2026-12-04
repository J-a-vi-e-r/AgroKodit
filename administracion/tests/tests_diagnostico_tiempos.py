"""Sondeo local: relojes controlados, concurrencia y GET ficticios aislados."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
from threading import Barrier
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils.functional import SimpleLazyObject

from .. import diagnostico_tiempos as diag
from ..models import Cuartel, Huerto, Predio, Trabajador
from .apoyo_administrador import administrador_ficticio


def metricas(respuesta):
    return {nombre: float(ms) for nombre, ms in re.findall(
        r'(diag_\w+);dur=([\d.]+)', respuesta['Server-Timing'])}


def observador_ficticio():
    # No se registra en PyMongo ni se construye cliente alguno.
    with patch.object(diag, '_observador_instalado', False), patch('pymongo.monitoring.register') as registrar:
        diag.instalar_observador()
        diag.instalar_observador()
        registrar.assert_called_once()
        return registrar.call_args[0][0]


@override_settings(DEBUG=True, AGROKODIT_DIAGNOSTICO_TIEMPOS=True)
class IntervalosTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_intervalos_excluyentes_y_medidas_incluidas(self):
        reloj = [0.]
        observador = observador_ficticio()
        def vista(request):
            reloj[0] += .01
            diag.marcar_fase('datos')
            reloj[0] += .02
            def ejecutar(*args):
                reloj[0] += .03
                observador.succeeded(SimpleNamespace(duration_micros=20000, command_name='find'))
            diag._actual.get().ejecutar(ejecutar, 'NO REGISTRAR', ['secreto'], False, {})
            diag.marcar_fase('respuesta')
            reloj[0] += .04
            respuesta = HttpResponse('sin cambios')
            respuesta['Server-Timing'] = 'app;dur=90.00,orm;desc="1 consultas"'
            return respuesta
        with patch.object(diag, 'perf_counter', side_effect=lambda: reloj[0]):
            respuesta = diag.DiagnosticoTiemposMiddleware(vista)(self.factory.get('/trabajadores/'))
        datos = metricas(respuesta)
        self.assertEqual(datos['diag_total'], 100.)
        self.assertEqual(datos['diag_entrada'], 10.)
        self.assertEqual(datos['diag_datos'], 50.)
        self.assertEqual(datos['diag_respuesta'], 40.)
        self.assertEqual(datos['diag_execute'], 30.)
        self.assertEqual(datos['diag_mongo_datos'], 20.)
        self.assertEqual(datos['diag_no_atribuido'], 0.)
        self.assertTrue(respuesta['Server-Timing'].startswith('app;dur=90.00,orm;desc="1 consultas",'))
        self.assertEqual(respuesta.content, b'sin cambios')
        self.assertRegex(respuesta['X-Agro-Diagnostico'], r'^[0-9a-f]{16}$')
        self.assertIsNone(diag._actual.get())

    def test_no_adelanta_usuario_diferido(self):
        peticion = self.factory.get('/trabajadores/')
        def resolver():
            self.fail('La instrumentacion no debe resolver el usuario')
        peticion.user = SimpleLazyObject(resolver)
        respuesta = diag.DiagnosticoTiemposMiddleware(lambda r: HttpResponse('ok'))(peticion)
        self.assertEqual(respuesta.status_code, 200)

    def test_puertas_locales_rutas_y_metodo(self):
        for direccion in ('127.0.0.1', '::1'):
            for ruta in ('/', '/huertos/', '/trabajadores/', '/trabajadores/ficticio/detalles/'):
                self.assertTrue(diag.seleccionada(self.factory.get(ruta, REMOTE_ADDR=direccion)))
        for direccion in ('', '192.0.2.1', 'localhost', '127.0.0.1:8000'):
            self.assertFalse(diag.seleccionada(self.factory.get('/trabajadores/', REMOTE_ADDR=direccion,
                                                                       HTTP_X_FORWARDED_FOR='127.0.0.1')))
        for ruta in ('/recursos-humanos/', '/planillera/', '/trabajadores/ficticio/estado/', '/admin/'):
            self.assertFalse(diag.seleccionada(self.factory.get(ruta)))
        self.assertFalse(diag.seleccionada(self.factory.post('/trabajadores/')))
        with override_settings(DEBUG=False):
            self.assertFalse(diag.seleccionada(self.factory.get('/trabajadores/')))

    def test_apagado_no_contexto_cabeceras_ni_lecturas(self):
        with override_settings(AGROKODIT_DIAGNOSTICO_TIEMPOS=False), patch.object(diag, '_Medicion') as crear:
            respuesta = diag.DiagnosticoTiemposMiddleware(lambda r: HttpResponse('ok'))(self.factory.get('/'))
        crear.assert_not_called()
        self.assertNotIn('Server-Timing', respuesta)
        self.assertNotIn('X-Agro-Diagnostico', respuesta)

    def test_contexto_limpio_despues_de_error_y_peticion_posterior(self):
        def fallo(request):
            diag.marcar_fase('datos')
            raise ValueError('NO PUBLICAR')
        with self.assertRaises(ValueError):
            diag.DiagnosticoTiemposMiddleware(fallo)(self.factory.get('/'))
        self.assertIsNone(diag._actual.get())
        respuesta = diag.DiagnosticoTiemposMiddleware(lambda r: HttpResponse('ok'))(self.factory.get('/'))
        self.assertIn('0 ejecuciones', respuesta['Server-Timing'])
        self.assertIsNone(diag._actual.get())

    def test_error_convertido_en_respuesta_no_publica_la_excepcion(self):
        @diag.vista_medida
        def fallo(request):
            diag.marcar_fase('datos')
            raise ValueError('NO PUBLICAR')
        def cadena(request):
            try:
                return fallo(request)
            except ValueError:
                return HttpResponse('error', status=500)
        respuesta = diag.DiagnosticoTiemposMiddleware(cadena)(self.factory.get('/'))
        self.assertEqual(respuesta.status_code, 500)
        self.assertNotIn('NO PUBLICAR', respuesta['Server-Timing'])
        self.assertIsNone(diag._actual.get())

    def test_peticiones_simultaneas_no_comparten_contadores(self):
        barrera = Barrier(2)
        observador = observador_ficticio()
        def vista(request):
            diag.marcar_fase('datos')
            barrera.wait(timeout=10)
            for _ in range(request.numero):
                observador.succeeded(SimpleNamespace(duration_micros=1000, command_name='getMore'))
            barrera.wait(timeout=10)
            return HttpResponse('ok')
        def ejecutar(numero):
            peticion = self.factory.get('/trabajadores/')
            peticion.numero = numero
            respuesta = diag.DiagnosticoTiemposMiddleware(vista)(peticion)
            self.assertIsNone(diag._actual.get())
            return respuesta
        with ThreadPoolExecutor(max_workers=2) as ejecutor:
            respuestas = list(ejecutor.map(ejecutar, (1, 3)))
        self.assertEqual(metricas(respuestas[0])['diag_mongo_datos'], 1.)
        self.assertEqual(metricas(respuestas[1])['diag_mongo_datos'], 3.)
        self.assertIn('1 comandos 0 fallos 1 getMore', respuestas[0]['Server-Timing'])
        self.assertIn('3 comandos 0 fallos 3 getMore', respuestas[1]['Server-Timing'])
        self.assertNotEqual(respuestas[0]['X-Agro-Diagnostico'], respuestas[1]['X-Agro-Diagnostico'])

    def test_eventos_no_inspeccionan_contenidos_ni_fallos(self):
        class Evento:
            duration_micros = 1000
            command_name = 'find'
            def __getattr__(self, nombre):
                raise AssertionError('No inspeccionar contenido de eventos')
            def __repr__(self):
                raise AssertionError('No representar eventos')
        observador = observador_ficticio()
        observador.started(Evento())
        observador.succeeded(Evento())  # Fuera de una peticion: ignorado.
        def vista(request):
            diag.marcar_fase('datos')
            observador.failed(Evento())
            return HttpResponse('ok')
        respuesta = diag.DiagnosticoTiemposMiddleware(vista)(self.factory.get('/trabajadores/'))
        self.assertIn('1 comandos 1 fallos 0 getMore', respuesta['Server-Timing'])

    def test_arranque_y_reinicio_sin_importar_configuracion_real(self):
        raiz = Path(__file__).resolve().parents[2]
        # Solo los tres nodos del interruptor, no se ejecutan settings ni datos.py.
        programa = '''import ast, os, pathlib, socket, sys
from unittest.mock import patch
fuente=ast.parse(pathlib.Path('agrokodit/settings.py').read_text(encoding='utf-8'))
nodos=[n for n in fuente.body if (isinstance(n,ast.FunctionDef) and n.name=='_bandera_entorno')
    or (isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='AGROKODIT_DIAGNOSTICO_TIEMPOS' for t in n.targets))
    or (isinstance(n,ast.If) and isinstance(n.test,ast.BoolOp) and any(isinstance(v,ast.Name) and v.id=='AGROKODIT_DIAGNOSTICO_TIEMPOS' for v in n.test.values))]
assert len(nodos)==3
os.environ.pop('AGROKODIT_DIAGNOSTICO_TIEMPOS',None)
if sys.argv[1]!='ausente': os.environ['AGROKODIT_DIAGNOSTICO_TIEMPOS']=sys.argv[1]
ambito={'os':os,'DEBUG':sys.argv[2]=='1','MIDDLEWARE':[]}
with patch('socket.socket.connect',side_effect=AssertionError('Sin red')), patch('pymongo.MongoClient',side_effect=AssertionError('Sin clientes')), patch('pymongo.monitoring.register') as registro:
    exec(compile(ast.Module(body=nodos,type_ignores=[]),'interruptor','exec'),ambito)
    assert registro.call_count==int(sys.argv[3])
    assert len(ambito['MIDDLEWARE'])==int(sys.argv[3])
    assert 'agrokodit.settings' not in sys.modules and 'agrokodit.datos' not in sys.modules
print('OK')
'''
        for bandera, debug, esperado in (('1','1','1'), ('ausente','1','0'), ('false','1','0'), ('1','0','0')):
            with self.subTest(bandera=bandera, debug=debug):
                resultado = subprocess.run([sys.executable, '-B', '-c', programa, bandera, debug, esperado],
                                           cwd=raiz, capture_output=True, text=True, timeout=30)
                self.assertEqual(resultado.returncode, 0, resultado.stderr)
                self.assertEqual(resultado.stdout.strip(), 'OK')

    def test_coste_del_componente_sin_io(self):
        middleware = diag.DiagnosticoTiemposMiddleware(lambda r: HttpResponse('ok'))
        peticion = self.factory.get('/trabajadores/')
        tiempos = {False: [], True: []}
        for vuelta in range(6):
            for activo in ((False, True) if vuelta % 2 == 0 else (True, False)):
                with override_settings(AGROKODIT_DIAGNOSTICO_TIEMPOS=activo):
                    inicio = perf_counter()
                    for _ in range(500):
                        middleware(peticion)
                    tiempos[activo].append((perf_counter() - inicio) * 1000 / 500)
        self.assertIsNone(diag._actual.get())
        print('COSTE_COMPONENTE_SIN_IO_MS_POR_GET=' + json.dumps(
            {str(activo): round(median(datos), 4) for activo, datos in tiempos.items()}))


_MIDDLEWARE = [
    'administracion.diagnostico_tiempos.DiagnosticoTiemposMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'administracion.sesion_views.RespuestaPrivadaMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
]


@override_settings(DEBUG=True, MIDDLEWARE=_MIDDLEWARE)
class EquivalenciaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = administrador_ficticio(User.objects.create_user(username='admin-ficticio-diag'))
        predio = Predio.objects.create(nombre='Ficticio', ubicacion='Prueba')
        huerto = Huerto.objects.create(nombre='Ficticio', predio=predio, tipo_unidad='CAPACHO', tarifa_pago=500)
        cuartel = Cuartel.objects.create(nombre='Ficticio', huerto=huerto, hectareas=1)
        for numero in range(31):
            cuenta = User.objects.create_user(username='ficticio-diag-' + str(numero), first_name='Ficticio')
            Trabajador.objects.create(rut=str(10000000 + numero) + '-1', usuario=cuenta,
                                      cargo='Temporero/a', cuartel_asignado=cuartel)
        cls.rutas = ('/', '/huertos/', '/trabajadores/', '/trabajadores/10000000-1/detalles/')

    def setUp(self):
        self.client.force_login(self.admin)

    def obtener(self, ruta, activo):
        with override_settings(AGROKODIT_DIAGNOSTICO_TIEMPOS=activo), CaptureQueriesContext(connection) as consultas:
            respuesta = self.client.get(ruta)
        self.assertEqual(respuesta.status_code, 200)
        return respuesta, len(consultas)

    def test_respuestas_y_consultas_equivalentes_con_privacidad(self):
        for ruta in self.rutas:
            with self.subTest(ruta=ruta):
                apagada, n_antes = self.obtener(ruta, False)
                encendida, n_despues = self.obtener(ruta, True)
                limpiar = lambda texto: re.sub(rb'(name="csrfmiddlewaretoken" value=")[^"]+', rb'\1TOKEN', texto)
                self.assertEqual(limpiar(apagada.content), limpiar(encendida.content))
                self.assertEqual(n_antes, n_despues)
                self.assertIn(f'{n_despues} ejecuciones', encendida['Server-Timing'])
                self.assertNotIn('X-Agro-Diagnostico', apagada)
                self.assertNotIn('diag_', apagada.get('Server-Timing', ''))
                for secreto in ('ficticio-diag', '10000000', 'SELECT', 'csrfmiddlewaretoken', 'sessionid'):
                    self.assertNotIn(secreto, encendida['Server-Timing'] + encendida['X-Agro-Diagnostico'])
                self.assertTrue(encendida['Server-Timing'].startswith('app;dur='))
                if ruta in ('/', '/trabajadores/'):
                    self.assertRegex(apagada['Server-Timing'], r'^app;dur=\d+\.\d+,orm;desc="\d+ consultas"$')
                else:
                    self.assertNotIn('Server-Timing', apagada)

    def test_coste_local_sin_promesa_de_rendimiento_atlas(self):
        informe = {}
        for ruta in self.rutas:
            muestras = {False: [], True: []}
            for _ in range(2):
                for activo in (False, True):
                    self.obtener(ruta, activo)
            for numero in range(12):
                for activo in ((False, True) if numero % 2 == 0 else (True, False)):
                    inicio = perf_counter()
                    self.obtener(ruta, activo)
                    muestras[activo].append((perf_counter() - inicio) * 1000)
            etiqueta = 'detalles' if '/detalles/' in ruta else ruta
            informe[etiqueta] = {str(activo): round(median(datos), 3) for activo, datos in muestras.items()}
        print('COSTE_SQLITE_LOCAL_12_MEDIANAS=' + json.dumps(informe, sort_keys=True))
