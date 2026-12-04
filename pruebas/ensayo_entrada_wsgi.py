"""Comparacion protegida 0/60: procesos y MongoDB nuevos, nunca settings habituales.

Ejecutar con .venv y --ejecutar --mongod RUTA_AL_PORTABLE_LOCAL.
--autopruebas comprueba barreras sin arrancar MongoDB. Los resultados contienen
solo cantidades, duraciones, estados y hashes; los intervalos son inclusivos.
No aplicar sus parches de observacion privados de PyMongo fuera de este ensayo.
"""
import argparse
import ast
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from contextvars import ContextVar
import hashlib
import http.client
from importlib.metadata import version
import json
import logging
import os
from pathlib import Path
import re
import secrets
import socket
from statistics import median
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch
import uuid


RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
_actual = ContextVar('ensayo_wsgi', default=None)
_etapa = 'inicio'


class EnsayoDetenido(RuntimeError):
    pass


def exigir(condicion, motivo):
    if not condicion:
        raise EnsayoDetenido(motivo)


def destino_local(direccion, puertos):
    return (isinstance(direccion, tuple) and len(direccion) == 2
            and direccion[0] == '127.0.0.1' and direccion[1] in puertos)


@contextmanager
def red_local(puertos):
    conectar, conectar_ex, resolver = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo
    def connect(sock, direccion):
        exigir(destino_local(direccion, puertos), 'Destino fuera del ensayo bloqueado')
        return conectar(sock, direccion)
    def connect_ex(sock, direccion):
        exigir(destino_local(direccion, puertos), 'Destino fuera del ensayo bloqueado')
        return conectar_ex(sock, direccion)
    def dns(host, port, *a, **kw):
        exigir(host == '127.0.0.1' and int(port) in puertos, 'DNS externo bloqueado')
        return resolver(host, port, *a, **kw)
    with patch('socket.socket.connect', connect), patch('socket.socket.connect_ex', connect_ex), patch('socket.getaddrinfo', dns):
        yield


class MongoTemporal:
    def __init__(self, binario):
        exigir(binario.is_file() and binario.name == 'mongod.exe', 'Falta MongoDB portable')
        v = subprocess.run([str(binario), '--version'], capture_output=True, timeout=15,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        exigir(v.returncode == 0 and b'8.0.38' in v.stdout, 'Version MongoDB distinta de 8.0.38')
        self.carpeta = Path(tempfile.mkdtemp(prefix='agrokodit-wsgi-mongo-'))
        self.datos = self.carpeta / 'datos'
        self.datos.mkdir()
        with socket.socket() as reserva:
            reserva.bind(('127.0.0.1', 0))
            self.puerto = reserva.getsockname()[1]
        self.nombre = 'agrokodit_wsgi_' + secrets.token_hex(8)
        self.replica = 'wsgi_' + secrets.token_hex(5)
        self.cmd = [str(binario), '--dbpath', str(self.datos), '--bind_ip', '127.0.0.1',
                    '--port', str(self.puerto), '--replSet', self.replica, '--oplogSize', '64',
                    '--wiredTigerCacheSizeGB', '0.25', '--setParameter',
                    'diagnosticDataCollectionEnabled=false', '--logpath', str(self.carpeta / 'mongo.log')]
        self.proceso = self.cliente = None

    def arrancar(self, inicial=False):
        exigir(self.proceso is None or self.proceso.poll() is not None, 'Proceso propio sigue activo')
        self.proceso = subprocess.Popen(self.cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        if self.cliente is None:
            from pymongo import MongoClient
            self.cliente = MongoClient('127.0.0.1', self.puerto, directConnection=True, connect=False,
                serverSelectionTimeoutMS=700, connectTimeoutMS=700, socketTimeoutMS=1500)
        self.esperar(lambda: self.cliente.admin.command('ping'))
        self.verificar(listar=False)  # Antes de cualquier escritura, incluida replSetInitiate.
        if inicial:
            self.cliente.admin.command('replSetInitiate', {'_id': self.replica,
                'members': [{'_id': 0, 'host': '127.0.0.1:' + str(self.puerto)}]})
        self.esperar(lambda: self.cliente.admin.command('hello').get('isWritablePrimary'))
        self.verificar()
        if inicial:
            exigir(self.nombre not in self.cliente.list_database_names(), 'Base ya existente')

    def esperar(self, funcion):
        limite = time.monotonic() + 35
        while time.monotonic() < limite:
            exigir(self.proceso.poll() is None, 'MongoDB propio termino')
            try:
                if funcion():
                    return
            except Exception:
                pass
            time.sleep(.1)  # Solo sondeo de disponibilidad del proceso desechable.
        raise RuntimeError('MongoDB desechable no quedo disponible')

    def verificar(self, listar=True):
        exigir(self.proceso.poll() is None, 'MongoDB propio no esta activo')
        estado = self.cliente.admin.command('serverStatus')
        opciones = self.cliente.admin.command('getCmdLineOpts')['parsed']
        exigir(estado['pid'] == self.proceso.pid, 'PID MongoDB ajeno')
        exigir(Path(opciones['storage']['dbPath']).resolve() == self.datos.resolve(), 'Carpeta MongoDB ajena')
        exigir(opciones['net']['bindIp'] == '127.0.0.1' and opciones['net']['port'] == self.puerto,
               'Interfaz o puerto MongoDB ajeno')
        exigir(self.cliente.address == ('127.0.0.1', self.puerto), 'Cliente en otro destino')
        exigir(self.nombre.startswith('agrokodit_wsgi_'), 'Nombre de base no autorizado')
        if listar:
            exigir(not (set(self.cliente.list_database_names()) - {'admin', 'local', 'config', self.nombre}),
                   'Instancia contiene bases ajenas')

    def interrumpir(self):
        self.verificar()
        self.proceso.terminate()
        self.proceso.wait(timeout=15)

    def cerrar(self):
        if self.cliente is not None:
            self.cliente.close()
        if self.proceso is not None and self.proceso.poll() is None:
            self.proceso.terminate()
            self.proceso.wait(timeout=15)


def sumar(nombre, valor=1):
    estado = _actual.get()
    if estado is not None:
        estado[nombre] = estado.get(nombre, 0) + valor


def envolver(funcion, nombre):
    def medida(*a, **kw):
        inicio = time.perf_counter()
        try:
            return funcion(*a, **kw)
        finally:
            sumar(nombre + '_n')
            sumar(nombre + '_ms', (time.perf_counter() - inicio) * 1000)
    return medida


def observadores():
    from pymongo import monitoring
    class Comandos(monitoring.CommandListener):
        def started(self, event):
            pass
        def succeeded(self, event):
            sumar('mongo_n'); sumar('mongo_ms', event.duration_micros / 1000)
            nombre = event.command_name if event.command_name in (
                'find', 'getMore', 'listCollections', 'listIndexes', 'endSessions', 'killCursors') else 'otros'
            sumar('mongo_' + nombre + '_n')
        def failed(self, event):
            sumar('mongo_fallos'); sumar('mongo_ms', event.duration_micros / 1000)
    class Pool(monitoring.ConnectionPoolListener):
        def pool_created(self, event):
            sumar('pools_creados')
        def pool_cleared(self, event):
            sumar('pools_vaciados')
        def pool_closed(self, event):
            sumar('pools_cerrados')
        def connection_created(self, event):
            sumar('fisicas_creadas')
        def connection_ready(self, event):
            sumar('fisicas_listas')
        def connection_closed(self, event):
            sumar('fisicas_cerradas')
        def connection_check_out_started(self, event):
            pass
        def connection_check_out_failed(self, event):
            sumar('checkout_fallos')
        def connection_checked_out(self, event):
            sumar('checkouts')
        def connection_checked_in(self, event):
            pass
    monitoring.register(Comandos()); monitoring.register(Pool())


def preparar_django(mongo, edad):
    from django.conf import settings
    exigir(not settings.configured, 'Django ya estaba configurado')
    # Evaluar SOLO la opcion real; nunca importar settings ni datos.py.
    fuente = ast.parse((RAIZ / 'agrokodit/settings.py').read_text(encoding='utf-8-sig'))
    nodo = next(n for n in fuente.body if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == 'DATABASES' for t in n.targets))
    base = next(v for k, v in zip(nodo.value.keys, nodo.value.values) if k.value == 'default')
    opcion = next(v for k, v in zip(base.keys, base.values) if k.value == 'CONN_MAX_AGE')
    with patch.dict(os.environ, {'AGROKODIT_CONN_MAX_AGE': str(edad)}):
        efectiva = eval(compile(ast.Expression(opcion), 'opcion_conexion_aislada', 'eval'), {'os': os})
    exigir(efectiva == edad, 'La opcion real no coincide con la configuracion ensayada')
    settings.configure(SECRET_KEY='solo-ensayo-wsgi-ficticio', DEBUG=True,
        AGROKODIT_DIAGNOSTICO_TIEMPOS=False, USE_TZ=True, TIME_ZONE='America/Santiago',
        LANGUAGE_CODE='es', STATIC_URL='/static/', ROOT_URLCONF='agrokodit.urls',
        ALLOWED_HOSTS=['127.0.0.1', 'testserver'], DEFAULT_AUTO_FIELD='django.db.models.BigAutoField',
        DATABASES={'default': {'ENGINE': 'djongo', 'NAME': mongo.nombre, 'CONN_MAX_AGE': efectiva,
            'CLIENT': {'host': '127.0.0.1', 'port': mongo.puerto, 'directConnection': True,
                       'serverSelectionTimeoutMS': 700, 'connectTimeoutMS': 700, 'socketTimeoutMS': 1500}}},
        INSTALLED_APPS=['django.contrib.admin', 'django.contrib.auth', 'django.contrib.contenttypes',
            'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles', 'administracion'],
        MIDDLEWARE=['django.middleware.security.SecurityMiddleware', 'django.contrib.sessions.middleware.SessionMiddleware',
            'django.middleware.common.CommonMiddleware', 'django.middleware.csrf.CsrfViewMiddleware',
            'django.contrib.auth.middleware.AuthenticationMiddleware', 'administracion.sesion_views.RespuestaPrivadaMiddleware',
            'django.contrib.messages.middleware.MessageMiddleware', 'django.middleware.clickjacking.XFrameOptionsMiddleware'],
        TEMPLATES=[{'BACKEND': 'django.template.backends.django.DjangoTemplates', 'APP_DIRS': True,
            'OPTIONS': {'context_processors': ['django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth', 'django.contrib.messages.context_processors.messages']}}])
    import django
    django.setup()


def fixture(mongo):
    from django.apps import apps
    from django.db import connection
    from django.contrib.auth.models import User, Group
    from django.contrib.sessions.backends.db import SessionStore
    from administracion.models import Predio, Huerto, Cuartel, Trabajador
    base = mongo.cliente[mongo.nombre]
    mongo.verificar()
    # Esquema SOLO de la base nueva; no ejecutar migraciones ni copiar datos.
    connection.ensure_connection()
    exigir(connection.client_connection.address == ('127.0.0.1', mongo.puerto), 'Djongo en otro destino')
    for modelo in apps.get_models(include_auto_created=True):
        tabla = modelo._meta.db_table
        base.create_collection(tabla)
        meta = {'name': tabla, 'fields': {f.column: {'type_code': f.db_type(connection)} for f in modelo._meta.concrete_fields}}
        if modelo._meta.auto_field:
            meta['auto'] = {'field_names': [modelo._meta.auto_field.column], 'seq': 0}
        base['__schema__'].insert_one(meta)
        for f in modelo._meta.concrete_fields:
            if f.primary_key or f.unique:
                base[tabla].create_index([(f.column, 1)], unique=True)
            elif f.db_index:
                base[tabla].create_index([(f.column, 1)])
    grupo = Group.objects.create(name='Administrador AgroKODIT')
    usuarios = [User.objects.create_user(username='wsgi-ficticio-' + str(i), first_name='Ficticio ' + str(i)) for i in range(4)]
    for u in usuarios[:2]:
        u.groups.add(grupo)
    predio = Predio.objects.create(nombre='Predio ficticio', ubicacion='Ensayo')
    huerto = Huerto.objects.create(nombre='Huerto ficticio', predio=predio, tipo_unidad='CAPACHO', tarifa_pago=500)
    cuartel = Cuartel.objects.create(nombre='Cuartel ficticio', huerto=huerto, hectareas=1)
    trabajadores = [Trabajador.objects.create(rut=str(54000000 + i) + '-1', usuario=u,
        cuartel_asignado=cuartel, qr_uuid=uuid.UUID(int=700 + i)) for i, u in enumerate(usuarios[2:])]
    sesiones = []
    for u in usuarios:
        sesion = SessionStore()
        sesion['_auth_user_id'] = str(u.pk)
        sesion['_auth_user_backend'] = 'django.contrib.auth.backends.ModelBackend'
        sesion['_auth_user_hash'] = u.get_session_auth_hash()
        sesion.set_expiry(86400)
        sesion.save()
        sesiones.append(sesion.session_key)
    return base, grupo, usuarios, trabajadores, sesiones


def ensayar(mongo, edad):
    global _etapa
    from django.conf import settings
    from django.db import connection, connections
    from django.contrib.auth import middleware
    from django.contrib.sessions.backends.db import SessionStore
    from django.core.handlers.wsgi import WSGIHandler
    from django.core.servers.basehttp import ThreadedWSGIServer, WSGIRequestHandler
    from django.test import RequestFactory
    from django.utils import timezone
    from datetime import timedelta
    from pymongo.mongo_client import MongoClient
    from pymongo.topology import Topology
    base, grupo, usuarios, trabajadores, sesiones = fixture(mongo)
    filas, lock, barrera = [], threading.Lock(), None
    terminado = threading.Condition(lock)
    detalle = '/trabajadores/' + trabajadores[0].pk + '/detalles/'
    def snapshot():
        return {t: hashlib.sha256(repr(list(base[t].find().sort('_id', 1))).encode()).hexdigest()
                for t in base.list_collection_names()}
    def cookie(actor):
        return settings.SESSION_COOKIE_NAME + '=' + sesiones[actor]
    def sql(run, texto, params, many, context):
        exigir(texto.lstrip().upper().startswith('SELECT'), 'GET intento escribir SQL')
        sumar('orm_n')
        return run(texto, params, many, context)
    handler = WSGIHandler()
    class Envio:
        def __init__(self, respuesta, estado, token):
            self.respuesta, self.estado, self.token = respuesta, estado, token
            self.digest = hashlib.sha256()
        def __iter__(self):
            for fragmento in self.respuesta:
                normal = re.sub(rb'(name="csrfmiddlewaretoken" value=")[^"]+', rb'\1TOKEN', fragmento)
                self.digest.update(normal)
                yield fragmento
        def close(self):
            if self.token is None:
                return
            try:
                inicio = self.estado.pop('_inicio')
                self.estado['respuesta_ms'] = (time.perf_counter() - inicio) * 1000
                self.estado['cliente_close_antes_fin'] = self.estado.get('cliente_close_n', 0)
                comienzo_cierre = time.perf_counter()
                self.respuesta.close()  # Emite request_finished y sus cierres reales.
                self.estado['cierre_respuesta_ms'] = (time.perf_counter() - comienzo_cierre) * 1000
                self.estado['total_ms'] = (time.perf_counter() - inicio) * 1000
                self.estado['wrapper_cerrado'] = connection.connection is None
                if self.estado['caso'] in ('caducidad', 'caducidad_http') and edad == 60:
                    self.estado['plazo_renovado'] = connection.close_at is not None and connection.close_at > time.monotonic()
                self.estado['hash'] = self.digest.hexdigest()
                self.estado['_hilo'] = threading.get_ident()
                with lock:
                    filas.append(self.estado)
                    terminado.notify_all()
            finally:
                _actual.reset(self.token)
                self.token = None
    def app(environ, start_response):
        caso = environ.get('HTTP_X_ENSAYO_CASO', 'directa')
        exigir(caso in ('personal', 'detalles', 'espaciadas', 'http_reuso', 'http_nueva', 'simultaneas',
                        'caducidad', 'caducidad_http', 'seguridad', 'aislamiento', 'interrupcion'), 'Caso de ensayo no reconocido')
        estado = {'caso': caso, '_inicio': time.perf_counter(), 'id': environ.get('HTTP_X_ENSAYO_ID', secrets.token_hex(8))}
        exigir(re.fullmatch('[0-9a-f]{16}', estado['id']) is not None, 'Identificador de ensayo no valido')
        token = _actual.set(estado)
        def start(status, headers, exc_info=None):
            estado['http'] = int(status.split()[0])
            return start_response(status, headers, exc_info)
        try:
            if caso == 'simultaneas':
                barrera.wait(timeout=10)
            if caso == 'caducidad_http':
                connection.ensure_connection()
                connection.close_at = time.monotonic() - 1
            with connection.execute_wrapper(sql):
                respuesta = handler(environ, start)
            exigir('X-Agro-Diagnostico' not in respuesta, 'Diagnostico habitual se activo')
            return Envio(respuesta, estado, token)
        except BaseException:
            _actual.reset(token)
            raise
    def directa(ruta, caso, actor=0):
        entorno = RequestFactory().get(ruta, HTTP_COOKIE=cookie(actor), HTTP_X_ENSAYO_CASO=caso).environ
        respuesta = app(entorno, lambda status, headers, exc_info=None: None)
        try:
            cuerpo = b''.join(respuesta)
            estado = respuesta.estado
            return estado, cuerpo
        finally:
            respuesta.close()
    class Silencioso(WSGIRequestHandler):
        def log_message(self, *args):
            pass
    servidor = ThreadedWSGIServer(('127.0.0.1', 0), Silencioso)
    servidor.daemon_threads = True
    servidor.set_app(app)
    puerto_http = servidor.server_address[1]
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    def obtener_http(ruta, caso, actor=0, cliente=None, esperado=200):
        propio = cliente is None
        cliente = cliente or http.client.HTTPConnection('127.0.0.1', puerto_http, timeout=12)
        identificador = secrets.token_hex(8)
        try:
            cliente.request('GET', ruta, headers={'Cookie': cookie(actor), 'X-Ensayo-Caso': caso,
                                                'X-Ensayo-Id': identificador})
            respuesta = cliente.getresponse()
            cuerpo = respuesta.read()
            exigir(respuesta.status == esperado, 'HTTP no confirmo el estado esperado')
            with terminado:
                exigir(terminado.wait_for(lambda: any(f['id'] == identificador for f in filas), timeout=12),
                       'No termino response.close del servidor HTTP')
            return cuerpo
        finally:
            if propio:
                cliente.close()
    antes = snapshot()
    with ExitStack() as stack:
        for cls, nombre, etiqueta in ((middleware, 'get_user', 'autenticacion'), (SessionStore, 'load', 'sesion'),
            (MongoClient, 'close', 'cliente_close'), (Topology, '_select_servers_loop', 'seleccion')):
            stack.enter_context(patch.object(cls, nombre, envolver(getattr(cls, nombre), etiqueta)))
        hilo.start()
        try:
            _etapa = 'GET consecutivos y espaciados'
            for ruta, caso in (('/trabajadores/', 'personal'), (detalle, 'detalles')):
                for _ in range(4):
                    estado, _ = directa(ruta, caso)
                    exigir(estado['http'] == 200, 'GET directo no confirmo 200')
                    exigir(estado.get('sesion_n') == 1 and estado.get('autenticacion_n') == 1, 'Autenticacion repetida')
                    exigir(estado['wrapper_cerrado'] == (edad == 0), 'Cierre Django no coincide con max_age')
            for i in range(3):
                if i:
                    time.sleep(.65)  # Espaciado del cliente de ensayo, no del servidor.
                exigir(directa(detalle, 'espaciadas')[0]['http'] == 200, 'GET espaciado fallo')
            with closing(http.client.HTTPConnection('127.0.0.1', puerto_http, timeout=12)) as cliente_http:
                for _ in range(4):
                    obtener_http(detalle, 'http_reuso', cliente=cliente_http)
                obtener_http(detalle, 'caducidad_http', cliente=cliente_http)
            exigir(next(f for f in filas if f['caso'] == 'caducidad_http')['cliente_close_antes_fin'] >= 1,
                   'No se cerro la conexion caducada del hilo HTTP')
            exigir(edad == 0 or next(f for f in filas if f['caso'] == 'caducidad_http')['plazo_renovado'],
                   'El hilo HTTP conservo el plazo vencido')
            exigir(len({f['_hilo'] for f in filas if f['caso'] == 'http_reuso'}) == 1,
                   'No se comprobo HTTP persistente en el mismo hilo')
            for _ in range(4):
                obtener_http(detalle, 'http_nueva')
            _etapa = 'HTTP simultaneo en hilos runserver'
            for _ in range(3):
                barrera = threading.Barrier(2)
                with ThreadPoolExecutor(max_workers=2) as e:
                    list(e.map(lambda a: obtener_http(detalle, 'simultaneas', a), (0, 1)))
            exigir(len({r['_hilo'] for r in filas if r['caso'] == 'simultaneas'}) >= 2, 'No hubo hilos distintos')
            exigir(snapshot() == antes, 'GET modifico documentos o contadores')

            # Expiracion de conexion por estado, no durmiendo 60 segundos.
            _etapa = 'caducidad controlada de conexion'
            connection.ensure_connection()
            connection.close_at = time.monotonic() - 1
            estado, _ = directa(detalle, 'caducidad')
            exigir(estado['http'] == 200 and estado.get('cliente_close_antes_fin', 0) >= 1,
                   'No se cerro conexion caducada al iniciar la peticion')
            exigir(edad == 0 or estado['plazo_renovado'], 'No se renovo el plazo de la conexion WSGI')
            exigir(snapshot() == antes, 'Caducidad de conexion escribio datos')

            # Cambios de control SOLO en las cuentas ficticias de esta base nueva.
            _etapa = 'grupo, cuenta activa, sesion y aislamiento'
            through = usuarios[0].groups.through._meta.db_table
            base[through].delete_one({'user_id': usuarios[0].pk, 'group_id': grupo.pk})
            control = snapshot()
            exigir(directa(detalle, 'seguridad', 0)[0]['http'] == 403, 'Grupo retirado aun autoriza')
            obtener_http(detalle, 'seguridad', 0, esperado=403)
            exigir(directa(detalle, 'seguridad', 1)[0]['http'] == 200, 'Se contamino otra sesion')
            exigir(snapshot() == control, 'Rechazo de permisos escribio datos')
            usuarios[0].groups.add(grupo)
            base['auth_user'].update_one({'id': usuarios[0].pk}, {'$set': {'is_active': False}})
            control = snapshot()
            exigir(directa(detalle, 'seguridad', 0)[0]['http'] == 302, 'Cuenta inactiva aun autoriza')
            obtener_http(detalle, 'seguridad', 0, esperado=302)
            exigir(directa(detalle, 'seguridad', 1)[0]['http'] == 200, 'Inactivacion afecto otra cuenta')
            exigir(snapshot() == control, 'Rechazo de inactiva escribio datos')
            base['auth_user'].update_one({'id': usuarios[0].pk}, {'$set': {'is_active': True}})
            original_expira = base['django_session'].find_one({'session_key': sesiones[0]})['expire_date']
            base['django_session'].update_one({'session_key': sesiones[0]}, {'$set': {'expire_date': timezone.now() - timedelta(seconds=1)}})
            control = snapshot()
            exigir(directa(detalle, 'seguridad', 0)[0]['http'] == 302, 'Sesion caducada aun autoriza')
            obtener_http(detalle, 'seguridad', 0, esperado=302)
            exigir(snapshot() == control, 'Caducidad de sesion altero datos')
            base['django_session'].update_one({'session_key': sesiones[0]}, {'$set': {'expire_date': original_expira}})
            control = snapshot()
            for actor in (2, 3, 2):
                estado, cuerpo = directa('/mi-qr/datos/', 'aislamiento', actor)
                exigir(estado['http'] == 200 and json.loads(cuerpo)['qr'] == str(trabajadores[actor - 2].qr_uuid), 'QR de otra cuenta')
            exigir(directa(detalle, 'aislamiento', 2)[0]['http'] == 403, 'Temporero obtuvo permiso administrativo')
            with closing(http.client.HTTPConnection('127.0.0.1', puerto_http, timeout=12)) as cliente_http:
                for actor in (2, 3, 2):
                    cuerpo = obtener_http('/mi-qr/datos/', 'aislamiento', actor, cliente_http)
                    exigir(json.loads(cuerpo)['qr'] == str(trabajadores[actor - 2].qr_uuid), 'QR HTTP de otra cuenta')
                obtener_http(detalle, 'aislamiento', 2, cliente_http, esperado=403)
            exigir(snapshot() == control, 'Lectura de QR altero datos')

            # Solo se detiene y reinicia el PID propio, misma carpeta/replica/puerto.
            _etapa = 'interrupcion y recuperacion de MongoDB propio'
            mongo.interrumpir()
            exigir(directa(detalle, 'interrupcion')[0]['http'] >= 500, 'Interrupcion fingio exito')
            mongo.arrancar()
            exigir(directa(detalle, 'interrupcion')[0]['http'] == 200, 'No recupero tras reinicio propio')
            exigir(snapshot() == control, 'Interrupcion altero datos')
        finally:
            servidor.shutdown(); servidor.server_close(); hilo.join(timeout=5)
            connections.close_all()
    for fila in filas:
        fila.pop('_hilo', None)
        for k, v in list(fila.items()):
            if isinstance(v, float):
                fila[k] = round(v, 3)
    exigir(all(f.get('sesion_n') == 1 and f.get('autenticacion_n') == 1 for f in filas
               if f['caso'] in ('personal', 'detalles', 'espaciadas', 'http_reuso', 'http_nueva', 'simultaneas')),
           'No se resolvio sesion/usuario una vez por peticion normal')
    return {'edad': edad, 'filas': filas, 'equivalencia': True, 'permisos_frescos': True,
            'sesiones_aisladas': True, 'expiracion_controlada': True, 'recuperacion': True,
            'sin_escrituras_inesperadas': True, 'intervalo_cliente_segundos': .65}


def hijo(args):
    from pruebas.ensayo_asignacion_rrhh_mongo import SinConfiguracionReal
    sys.meta_path.insert(0, SinConfiguracionReal())
    exigir(version('Django') == '3.1.12' and version('djongo') == '1.3.7'
           and version('pymongo') == '3.11.4', 'Dependencias distintas del ensayo revisado')
    asyncio.set_event_loop(asyncio.new_event_loop())
    logging.disable(logging.CRITICAL)  # No exportar errores con contexto o cookies ficticias.
    observadores()
    mongo = MongoTemporal(args.mongod.resolve())
    puertos = {mongo.puerto}
    # El servidor HTTP del ensayo elige su puerto dentro de ensayar. Se permite
    # solo el puerto que efectivamente enlaza ThreadedWSGIServer, nunca 8000.
    from socketserver import TCPServer
    original_bind = TCPServer.server_bind
    def bind(servidor):
        exigir(servidor.server_address == ('127.0.0.1', 0), 'HTTP externo bloqueado')
        original_bind(servidor)
        exigir(servidor.server_address[1] != 8000, 'Puerto habitual bloqueado')
        puertos.add(servidor.server_address[1])
    try:
        with red_local(puertos):
            mongo.arrancar(inicial=True)
            preparar_django(mongo, args.hijo)
            from django.db import connections
            exigir(connections['default'].settings_dict['CONN_MAX_AGE'] == args.hijo,
                   'Valor efectivo de Djongo inesperado')
            with patch.object(TCPServer, 'server_bind', bind):
                resultado = ensayar(mongo, args.hijo)
            mongo.verificar()
            exigir('agrokodit.settings' not in sys.modules and 'agrokodit.datos' not in sys.modules,
                   'Se cargo configuracion habitual')
            print('RESULTADO=' + json.dumps(resultado, sort_keys=True), flush=True)
    finally:
        mongo.cerrar()


def comparar(resultados):
    casos = ('personal', 'detalles', 'espaciadas', 'http_reuso', 'http_nueva', 'simultaneas')
    resumen = []
    for caso in casos:
        datos = {}
        equivalentes = {}
        for edad in (0, 60):
            series = [[f for f in r['filas'] if f['caso'] == caso] for r in resultados if r['edad'] == edad]
            corte = 2 if caso == 'simultaneas' else 1
            muestras = [f for serie in series for f in serie[corte:]]
            primeras = [f for serie in series for f in serie[:corte]]
            exigir(muestras, 'Faltan muestras repetidas')
            equivalentes[edad] = {(f['hash'], f.get('orm_n', 0), f['http']) for serie in series for f in serie}
            datos[str(edad)] = {'n_posteriores': len(muestras), 'n_primeras': len(primeras),
                'primera_ms': round(median(f['total_ms'] for f in primeras), 3),
                **{k: round(median(f.get(k, 0) for f in muestras), 3) for k in
                   ('total_ms', 'respuesta_ms', 'cierre_respuesta_ms', 'seleccion_ms', 'mongo_ms', 'mongo_n', 'orm_n',
                    'fisicas_creadas', 'fisicas_cerradas', 'cliente_close_n')}}
        exigir(equivalentes[0] == equivalentes[60], 'Respuestas o consultas no equivalentes entre configuraciones')
        resumen.append({'caso': caso, **datos})
    return resumen


def autopruebas():
    import unittest
    class Protecciones(unittest.TestCase):
        def test_solo_puertos_propios(self):
            self.assertTrue(destino_local(('127.0.0.1', 43210), {43210}))
            for d in (('127.0.0.1', 8000), ('192.0.2.1', 43210), ('localhost', 43210), ('127.0.0.1', 27017)):
                self.assertFalse(destino_local(d, {43210}))
        def test_red_rechaza_antes_de_conectar(self):
            with red_local({43210}):
                with self.assertRaises(RuntimeError):
                    socket.create_connection(('127.0.0.1', 8000), timeout=.1)
                with self.assertRaises(RuntimeError):
                    socket.getaddrinfo('ejemplo.invalid', 43210)
        def test_contexto_no_comparte_contadores(self):
            token = _actual.set({})
            try:
                sumar('n'); self.assertEqual(_actual.get(), {'n': 1})
            finally:
                _actual.reset(token)
            self.assertIsNone(_actual.get())
        def test_identidad_incorrecta_no_admite_operaciones(self):
            from types import SimpleNamespace
            from unittest.mock import Mock
            mongo = MongoTemporal.__new__(MongoTemporal)
            mongo.proceso = SimpleNamespace(pid=123, poll=lambda: None, terminate=Mock())
            mongo.datos, mongo.puerto, mongo.nombre = Path('ficticio').resolve(), 43210, 'agrokodit_wsgi_ficticio'
            llamadas = []
            def command(nombre):
                llamadas.append(nombre)
                return {'pid': 999} if nombre == 'serverStatus' else {'parsed': {
                    'storage': {'dbPath': str(mongo.datos)}, 'net': {'bindIp': '127.0.0.1', 'port': 43210}}}
            mongo.cliente = SimpleNamespace(admin=SimpleNamespace(command=command))
            with self.assertRaises(EnsayoDetenido):
                mongo.interrumpir()
            mongo.proceso.terminate.assert_not_called()
            self.assertEqual(llamadas, ['serverStatus', 'getCmdLineOpts'])
        def test_importacion_de_settings_habituales_bloqueada(self):
            from pruebas.ensayo_asignacion_rrhh_mongo import SinConfiguracionReal
            for nombre in ('agrokodit.settings', 'agrokodit.datos'):
                with self.assertRaises(RuntimeError):
                    SinConfiguracionReal().find_spec(nombre, None)
    resultado = unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromTestCase(Protecciones))
    return 0 if resultado.wasSuccessful() else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ejecutar', action='store_true')
    parser.add_argument('--autopruebas', action='store_true')
    parser.add_argument('--mongod', type=Path)
    parser.add_argument('--hijo', type=int, choices=(0, 60), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.autopruebas:
        return autopruebas()
    exigir(args.ejecutar and args.mongod is not None, 'Falta --ejecutar o portable MongoDB')
    exigir(Path(sys.executable).resolve() == RAIZ / '.venv/Scripts/python.exe', 'Usar Python de .venv')
    if args.hijo is not None:
        hijo(args)
        return 0
    salida = Path(tempfile.mkdtemp(prefix='agrokodit-comparacion-wsgi-'))
    resultados = []
    for edad in (0, 60, 60, 0):
        print('Ensayo en proceso nuevo: CONN_MAX_AGE=' + str(edad), flush=True)
        p = subprocess.run([sys.executable, '-B', str(Path(__file__).resolve()), '--ejecutar',
                            '--mongod', str(args.mongod.resolve()), '--hijo', str(edad)],
                           cwd=RAIZ, capture_output=True, text=True, timeout=180)
        lineas = [l for l in p.stdout.splitlines() if l.startswith('RESULTADO=')]
        if p.returncode:
            for linea in p.stderr.splitlines():
                if linea.startswith('ENSAYO DETENIDO:'):
                    print(linea, file=sys.stderr)
        exigir(p.returncode == 0 and len(lineas) == 1, 'Ensayo hijo detenido; no aplicar configuracion')
        resultados.append(json.loads(lineas[0].split('=', 1)[1]))
        (salida / 'resultados.json').write_text(json.dumps(resultados, indent=2), encoding='utf-8')
    resumen = comparar(resultados)
    (salida / 'comparacion.json').write_text(json.dumps(resumen, indent=2), encoding='utf-8')
    print(json.dumps(resumen, sort_keys=True), flush=True)
    print('ENSAYO COMPLETADO. Resultados agregados: ' + str(salida), flush=True)
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        # No imprimir excepciones PyMongo/configuracion: pueden contener destinos.
        import traceback
        linea = traceback.extract_tb(error.__traceback__)[-1].lineno
        motivo = str(error) if isinstance(error, EnsayoDetenido) else type(error).__name__
        print('ENSAYO DETENIDO: ' + motivo + '; etapa ' + _etapa + '; linea ' + str(linea), file=sys.stderr)
        raise SystemExit(1)
