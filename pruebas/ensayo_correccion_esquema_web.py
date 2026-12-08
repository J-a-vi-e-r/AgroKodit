"""Ensayo específico en MongoDB nuevo de localhost; nunca carga configuración privada."""
import argparse
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from pruebas.ensayo_entrada_wsgi import MongoTemporal, red_local
from pruebas.ensayo_historial_temporero import SinConfiguracionReal
from herramientas.locales import corregir_esquema_web as c
from pymongo import monitoring
from pymongo.collection import Collection


class Comandos(monitoring.CommandListener):
    def __init__(self):
        self.escrituras = []

    def started(self, event):
        if event.command_name in ('insert', 'update', 'delete', 'findAndModify',
                                   'create', 'createIndexes', 'drop', 'dropIndexes'):
            self.escrituras.append(event.command_name)

    def succeeded(self, event):
        pass

    def failed(self, event):
        pass


class FalloControlado(RuntimeError):
    pass


class CorreccionMongoTests(unittest.TestCase):
    mongo = None

    def setUp(self):
        self.mongo.verificar()
        self.base = self.mongo.cliente[self.mongo.nombre]
        self.mongo.cliente.drop_database(self.mongo.nombre)  # Solo instancia recién creada y comprobada.
        self.base.create_collection('__schema__')
        self.base['__schema__'].create_index('name', unique=True)
        for tabla, tipos, seq in ((c.HUERTO, c.HUERTO_ANTES, 4),
                                 (c.REGISTRO, c.REGISTRO_ANTES, 28)):
            self.base.create_collection(tabla)
            self.base[tabla].create_index('id', name='__primary_key__', unique=True)
            self.base['__schema__'].insert_one({'name': tabla,
                'fields': {f: {'type_code': t} for f, t in tipos.items()},
                'auto': {'field_names': ['id'], 'seq': seq}})
        self.base[c.HUERTO].insert_many([{'id': n, 'nombre': 'HUERTO FICTICIO', 'predio_id': 1,
            'tipo_unidad': 'CAPACHO', 'estado_cosecha': 'NO_INICIADO', 'tarifa_pago': 500} for n in range(1, 5)])
        self.base[c.REGISTRO].insert_many([{'id': n, 'trabajador_id': 'FICTICIO-01',
            'cuartel_id': 1, 'tarifa_id': 1, 'cantidad': 1, 'fecha': datetime(2026, 12, 6),
            'entrega_uuid': 'entrega-ficticia-' + str(n), 'jornada_cuadrilla_id': None} for n in range(1, 29)])
        self.base.create_collection(c.SESION)
        self.base[c.SESION].insert_many([{'session_key': 'clave-ficticia-' + str(n),
            'session_data': 'CONTENIDO FICTICIO NO REAL ' + str(n),
            'expire_date': datetime(2026, 12, 10)} for n in range(32)])
        self.base['administracion_tarifa'].insert_one({'id': 8, 'precio': 15000, 'activa': False})
        self.base['__schema__'].insert_one({'name': 'administracion_tarifa',
            'fields': {'id': {'type_code': 'long'}, 'precio': {'type_code': 'int'}},
            'auto': {'field_names': ['id'], 'seq': 8}})
        self.base['django_migrations'].insert_many([
            {'app': 'administracion', 'name': p.stem}
            for p in sorted((RAIZ / 'administracion/migrations').glob('*.py')) if p.stem[:4].isdigit()
        ] + [{'app': 'sessions', 'name': '0001_initial'}])
        self.ref = c.nueva_referencia(self.base, 'origen-ficticio-local')

    def guardia(self):
        self.mongo.verificar()
        self.assertEqual(self.base.name, self.mongo.nombre)
        self.assertEqual(self.base.client.address, ('127.0.0.1', self.mongo.puerto))

    def aplicar(self):
        with redirect_stdout(io.StringIO()):
            return c.aplicar(self.base, self.ref, self.guardia)

    def test_aplicacion_conserva_documentos_referencias_contadores_e_historial(self):
        r = self.aplicar()
        self.assertEqual(r['etapas_nuevas'], 6)
        self.assertEqual(c.capturar(self.base), c.esperado(self.ref, 6))
        self.assertEqual(c.estado(self.base, self.ref), 6)
        self.assertNotIn('auto', self.base['__schema__'].find_one({'name': c.SESION}))
        self.assertEqual(self.base['__schema__'].find_one({'name': c.HUERTO})['auto']['seq'], 4)
        self.assertEqual(self.base['__schema__'].find_one({'name': 'administracion_tarifa'})['auto']['seq'], 8)
        self.assertTrue(all('expireAfterSeconds' not in i for i in self.base[c.SESION].list_indexes()))

    def test_reintento_final_cero_escrituras(self):
        self.aplicar()
        self.monitor.escrituras.clear()
        r = self.aplicar()
        self.assertEqual(r['etapas_nuevas'], 0)
        self.assertEqual(self.monitor.escrituras, [])
        self.assertEqual(c.capturar(self.base), c.esperado(self.ref, 6))

    def test_cambio_de_tipo_bson_del_contador_no_se_confunde_con_mismo_valor(self):
        from bson.int64 import Int64
        self.base['__schema__'].update_one({'name': c.HUERTO}, {'$set': {'auto.seq': Int64(4)}})
        self.monitor.escrituras.clear()
        with self.assertRaises(c.v.NoListo):
            self.aplicar()
        self.assertEqual(self.monitor.escrituras, [])

    def test_fallo_despues_de_cada_escritura_y_reanudacion_con_misma_referencia(self):
        for numero in range(1, 7):
            with self.subTest(etapa=c.ETAPAS[numero]):
                if numero != 1:
                    self.setUp()
                create, insert, update = Collection.create_index, Collection.insert_one, Collection.update_one
                def crear(col, keys, **kw):
                    r = create(col, keys, **kw)
                    if numero <= 2 and kw.get('name') == c.INDICES[numero - 1]['name']:
                        raise FalloControlado('Respuesta perdida tras índice')
                    return r
                def insertar(col, doc, **kw):
                    r = insert(col, doc, **kw)
                    if numero == 3 and col.name == '__schema__' and doc.get('name') == c.SESION:
                        raise FalloControlado('Respuesta perdida tras metadatos nuevos')
                    return r
                def actualizar(col, filtro, cambio, **kw):
                    r = update(col, filtro, cambio, **kw)
                    if numero >= 4 and col.name == '__schema__':
                        tabla, campo = c.CAMBIOS[numero - 4]
                        if filtro.get('name') == tabla and 'fields.' + campo in cambio.get('$set', {}):
                            raise FalloControlado('Respuesta perdida tras descriptor')
                    return r
                with patch.object(Collection, 'create_index', crear), patch.object(Collection, 'insert_one', insertar), \
                        patch.object(Collection, 'update_one', actualizar):
                    with self.assertRaises(FalloControlado):
                        self.aplicar()
                self.assertEqual(c.estado(self.base, self.ref), numero)
                self.assertEqual(c.capturar(self.base), c.esperado(self.ref, numero))
                self.monitor.escrituras.clear()
                r = self.aplicar()
                self.assertEqual(r['etapas_nuevas'], 6 - numero)
                self.assertEqual(len(self.monitor.escrituras), 6 - numero)
                self.assertEqual(c.capturar(self.base), c.esperado(self.ref, 6))

    def test_fallo_antes_de_primera_escritura_conserva_previa(self):
        with patch.object(Collection, 'create_index', side_effect=FalloControlado('Antes de índice')):
            with self.assertRaises(FalloControlado):
                self.aplicar()
        self.assertEqual(c.estado(self.base, self.ref), 0)

    def test_indice_unico_real_rechaza_duplicado(self):
        from pymongo.errors import DuplicateKeyError
        self.aplicar()
        doc = self.base[c.SESION].find_one({'session_key': 'clave-ficticia-0'}, {'_id': 0})
        with self.assertRaises(DuplicateKeyError):
            self.base[c.SESION].insert_one(doc)
        self.assertEqual(c.capturar(self.base), c.esperado(self.ref, 6))

    def test_recuperacion_explicita_desde_cada_etapa_y_reaplicacion(self):
        for numero in range(1, 7):
            with self.subTest(etapa=numero):
                self.setUp()
                # Interrupción controlada después de verificar la etapa; no reintento automático.
                def hasta_etapa(*args, **kw):
                    if args and args[0] == 'VERIFICADO: ' + c.ETAPAS[numero]:
                        raise FalloControlado('Interrupción entre etapas')
                with patch('builtins.print', side_effect=hasta_etapa):
                    with self.assertRaises(FalloControlado):
                        self.aplicar()
                self.assertEqual(c.estado(self.base, self.ref), numero)
                with redirect_stdout(io.StringIO()):
                    result = c.restaurar_estructura(self.base, self.ref, self.guardia)
                self.assertEqual(result['etapas_retiradas'], numero)
                self.assertEqual(c.v.huella(c.capturar(self.base)), c.v.huella(self.ref['antes']))
                self.assertEqual(c.estado(self.base, self.ref), 0)
                self.aplicar()
                self.assertEqual(c.estado(self.base, self.ref), 6)

    def test_recuperacion_con_sesion_nueva_rechazada_sin_borrarla(self):
        self.aplicar()
        self.base[c.SESION].insert_one({'session_key': 'NUEVA FICTICIA', 'session_data': '', 'expire_date': datetime(2026, 12, 10)})
        antes = c.capturar(self.base)
        self.monitor.escrituras.clear()
        with self.assertRaises(c.v.NoListo), redirect_stdout(io.StringIO()):
            c.restaurar_estructura(self.base, self.ref, self.guardia)
        self.assertEqual(c.v.huella(c.capturar(self.base)), c.v.huella(antes))
        self.assertEqual(self.monitor.escrituras, [])

    def test_datos_y_tipos_inesperados_rechazados_antes_de_escribir(self):
        casos = [(c.HUERTO, 'estado_cosecha', None), (c.HUERTO, 'tipo_unidad', 1),
                 (c.REGISTRO, 'trabajador_id', 42), (c.SESION, 'expire_date', 'fecha-no-valida')]
        for tabla, campo, valor in casos:
            with self.subTest(tabla=tabla, campo=campo):
                self.setUp()
                self.base[tabla].update_one({}, {'$set': {campo: valor}})
                self.monitor.escrituras.clear()
                with self.assertRaises(c.v.NoListo):
                    self.aplicar()
                self.assertEqual(self.monitor.escrituras, [])

    def test_campos_ausentes_rechazados_no_confundidos_con_null(self):
        for tabla, campo in ((c.HUERTO, 'tipo_unidad'), (c.SESION, 'session_key'), (c.REGISTRO, 'trabajador_id')):
            with self.subTest(tabla=tabla):
                self.setUp()
                self.base[tabla].update_one({}, {'$unset': {campo: ''}})
                self.monitor.escrituras.clear()
                with self.assertRaises(c.v.NoListo):
                    self.aplicar()
                self.assertEqual(self.monitor.escrituras, [])

    def test_duplicados_previos_rechazados_sin_borrar_sesiones(self):
        doc = self.base[c.SESION].find_one({}, {'_id': 0})
        self.base[c.SESION].insert_one(doc)
        previo = c.capturar(self.base)
        self.monitor.escrituras.clear()
        with self.assertRaises(c.v.NoListo):
            self.aplicar()
        self.assertEqual(c.capturar(self.base), previo)
        self.assertEqual(self.monitor.escrituras, [])

    def test_otros_indices_ttl_o_metadatos_inesperados_no_se_aceptan(self):
        for caso in ('ttl', 'sparse', 'descriptor', 'metadata_sesion', 'duplicacion_metadata', 'contador'):
            with self.subTest(caso=caso):
                self.setUp()
                if caso == 'ttl':
                    self.base[c.SESION].create_index('expire_date', expireAfterSeconds=0)
                elif caso == 'sparse':
                    self.base[c.SESION].create_index('session_key', unique=True, sparse=True)
                elif caso == 'descriptor':
                    self.base['__schema__'].update_one({'name': c.HUERTO}, {'$set': {'fields.id.type_code': 'double'}})
                elif caso == 'metadata_sesion':
                    doc = deepcopy(self.ref['metadata_sesion']); doc['_id'] = c.ObjectId()
                    self.base['__schema__'].insert_one(doc)
                elif caso == 'duplicacion_metadata':
                    self.base['__schema__'].drop_index('name_1')
                    doc = self.base['__schema__'].find_one({'name': c.HUERTO}); doc.pop('_id')
                    self.base['__schema__'].insert_one(doc)
                else:
                    self.base['__schema__'].update_one({'name': c.HUERTO}, {'$inc': {'auto.seq': 1}})
                self.monitor.escrituras.clear()
                with self.assertRaises(c.v.NoListo):
                    self.aplicar()
                self.assertEqual(self.monitor.escrituras, [])

    def test_documento_nuevo_o_precio_cambiado_no_absorbido_por_reintento(self):
        for caso in ('sesion_nueva', 'precio'):
            with self.subTest(caso=caso):
                self.setUp()
                self.aplicar()
                if caso == 'sesion_nueva':
                    self.base[c.SESION].insert_one({'session_key': 'NUEVA FICTICIA', 'session_data': '', 'expire_date': datetime(2026, 12, 10)})
                else:
                    self.base['administracion_tarifa'].update_one({'id': 8}, {'$set': {'precio': 16000}})
                self.monitor.escrituras.clear()
                with self.assertRaises(c.v.NoListo):
                    self.aplicar()
                self.assertEqual(self.monitor.escrituras, [])

    def test_identidad_rechazada_no_permitemodificaciones(self):
        self.monitor.escrituras.clear()
        with self.assertRaises(c.v.NoVerificado), redirect_stdout(io.StringIO()):
            c.aplicar(self.base, self.ref, lambda: c.v.validar_identidad({}, 'ficticio'))
        self.assertEqual(self.monitor.escrituras, [])
        self.assertEqual(c.estado(self.base, self.ref), 0)

    def test_cambio_durante_etapas_detiene_sin_revertir(self):
        calls = 0
        def guardia():
            nonlocal calls
            self.guardia()
            calls += 1
            if calls == 3:
                self.base['administracion_tarifa'].update_one({'id': 8}, {'$inc': {'precio': 1}})
        with self.assertRaises(c.v.NoListo), redirect_stdout(io.StringIO()):
            c.aplicar(self.base, self.ref, guardia)
        self.assertEqual(len(list(self.base[c.SESION].list_indexes())), 2)
        self.assertIsNone(self.base['__schema__'].find_one({'name': c.SESION}))
        self.assertEqual(self.base['administracion_tarifa'].find_one({'id': 8})['precio'], 15001)

    def test_referencia_privada_sin_datos_personales_y_lectura_cli_sin_escrituras(self):
        with tempfile.TemporaryDirectory(prefix='agrokodit-referencia-ficticia-') as ficticio:
            # Archivo privado real protegido por ACL Windows, en un LOCALAPPDATA ficticio del ensayo.
            with patch.dict(os.environ, {'LOCALAPPDATA': ficticio}), patch.object(c.tempfile, 'gettempdir', return_value='C:/temp-no-utilizado'):
                ruta = c.guardar(self.ref)
                texto = ruta.read_text(encoding='utf-8')
                self.assertNotIn('CONTENIDO FICTICIO', texto)
                self.assertNotIn('clave-ficticia-', texto)
                self.assertNotIn('FICTICIO-01', texto)
                self.assertNotIn('HUERTO FICTICIO', texto)
                ref = deepcopy(self.ref); ref['base'] = c.BASE
                with self.assertRaises(c.v.NoListo):
                    c.cargar(ruta, 'otro-origen')
                # El núcleo de Mongo usa nombre efímero; el CLI no acepta ese destino.
                with self.assertRaises(c.v.NoListo):
                    c.cargar(ruta, self.ref['origen'])
                self.assertEqual(c.v.huella(c.json_util.loads(texto)['referencia']), c.v.huella(self.ref))
                self.monitor.escrituras.clear()
                ref2 = c.nueva_referencia(self.base, self.ref['origen'])
                self.assertEqual(ref2['antes'], self.ref['antes'])
                self.assertEqual(self.monitor.escrituras, [])

    def test_recorrido_cli_completo_con_mongo_propio_y_archivo_privado(self):
        from pymongo import MongoClient
        def conectar_local():
            cliente = MongoClient('127.0.0.1', self.mongo.puerto, connect=False, directConnection=True,
                serverSelectionTimeoutMS=2000, event_listeners=[self.monitor])
            return cliente, cliente[self.mongo.nombre], self.ref['origen'], self.guardia
        with tempfile.TemporaryDirectory(prefix='agrokodit-cli-esquema-ficticio-') as ficticio:
            with patch.dict(os.environ, {'LOCALAPPDATA': ficticio}), \
                    patch.object(c.tempfile, 'gettempdir', return_value='C:/temp-no-utilizado'), \
                    patch.object(c, 'BASE', self.mongo.nombre), patch.object(c, 'conectar', conectar_local):
                salida = io.StringIO()
                self.monitor.escrituras.clear()
                with redirect_stdout(salida):
                    self.assertEqual(c.main(['--capturar', '--conectar', '--escritores-detenidos']), 0)
                self.assertEqual(self.monitor.escrituras, [])
                ruta = Path(salida.getvalue().splitlines()[0].removeprefix('REFERENCIA PRIVADA: '))
                self.assertTrue(ruta.is_file())
                ref = c.cargar(ruta, self.ref['origen'])
                for modo in ('aplicar', 'verificar', 'aplicar', 'restaurar-estructura', 'verificar'):
                    self.monitor.escrituras.clear()
                    with redirect_stdout(io.StringIO()):
                        self.assertEqual(c.main(['--' + modo, '--conectar', '--escritores-detenidos', '--referencia', str(ruta)]), 0)
                    if modo == 'verificar':
                        self.assertEqual(self.monitor.escrituras, [])
                    if modo == 'aplicar':
                        self.assertEqual(c.estado(self.base, ref), 6)
                self.assertEqual(c.estado(self.base, ref), 0)


class BarrerasSinRedTests(unittest.TestCase):
    def test_inicializacion_real_del_ejecutor_con_configuracion_ficticia_sin_red(self):
        worker = r'''
import os,sys,types,json
from unittest.mock import patch,MagicMock
sys.path.insert(0,sys.argv[1])
from herramientas.locales import corregir_esquema_web as c
os.environ.pop('DJANGO_SETTINGS_MODULE',None)
caso=sys.argv[2]
config={'ENGINE':'djongo','NAME':c.BASE,'CLIENT':{
    'host':'mongodb://ficticio:solo-ficticio@localhost:1/otra_predeterminada?authSource=admin',
    'connect':True}}
if caso=='destino':config['NAME']='agrokodit_ensayo'
if caso=='incompleta':config['CLIENT']['host']='mongodb://localhost:1/'
auth={'authenticatedUsers':[{'user':'ficticio','db':'admin'}],
    'authenticatedUserRoles':[{'role':'readWrite','db':c.BASE}],
    'authenticatedUserPrivileges':[{'resource':{'db':c.BASE,'collection':''},
        'actions':['find','listCollections','listIndexes','insert','update','createIndex','remove','dropIndex']}]}
if caso=='identidad':auth['authenticatedUsers'][0]['user']='otro'
if caso=='permisos':auth['authenticatedUserPrivileges'][0]['actions']=['find','listCollections','listIndexes']
package=types.ModuleType('agrokodit');package.__path__=[]
module=types.ModuleType('agrokodit.settings');module.__file__=str(c.RAIZ/'agrokodit/settings.py')
package.settings=module
from django.conf import settings
settings.configure(SECRET_KEY='SOLO FICTICIO',INSTALLED_APPS=[],DATABASES={'default':config},DATABASE_ROUTERS=[])
cliente=MagicMock();cliente.__getitem__.return_value.name=c.BASE
cliente.admin.command.side_effect=lambda nombre,**kw: {'authInfo':auth} if nombre=='connectionStatus' else {'version':'8.0.38'}
with patch.dict(sys.modules,{'agrokodit':package,'agrokodit.settings':module}), \
     patch('pymongo.MongoClient',return_value=cliente) as fabrica, \
     patch('djongo.database.connect',side_effect=AssertionError('CLIENTE DJONGO BLOQUEADO')) as djongo_connect, \
     patch('socket.socket.connect',side_effect=AssertionError('RED BLOQUEADA')), \
     patch('socket.getaddrinfo',side_effect=AssertionError('DNS BLOQUEADO')):
    try:
        cl,base,origen,check=c.conectar()
        assert caso=='correcta'
        check()
        assert base.name==c.BASE and fabrica.call_args.kwargs['connect'] is False
        djongo_connect.assert_not_called()
        print('CORRECTA; NAME efectivo; sin red ni cliente Djongo')
    except (c.v.NoListo,c.v.NoVerificado):
        assert caso!='correcta'
        if caso in ('destino','incompleta'):fabrica.assert_not_called()
        else:cliente.close.assert_called_once()
        print('RECHAZADA: '+caso)
'''
        for caso in ('correcta', 'destino', 'incompleta', 'identidad', 'permisos'):
            with self.subTest(caso=caso):
                result = subprocess.run([sys.executable, '-B', '-c', worker, str(RAIZ), caso],
                    capture_output=True, text=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(result.returncode, 0, 'Inicialización ficticia falló: ' + caso)
                self.assertIn('CORRECTA' if caso == 'correcta' else 'RECHAZADA', result.stdout)

    def test_cli_no_conecta_sin_flags_o_sin_pausa(self):
        for argumentos in (['--inspeccionar'], ['--aplicar', '--conectar', '--referencia', 'ficticia.json'],
                           ['--capturar', '--conectar'], ['--verificar', '--conectar']):
            with self.subTest(argumentos=argumentos), patch.object(c, 'conectar') as conectar, redirect_stdout(io.StringIO()):
                self.assertEqual(c.main(argumentos), 1)
                conectar.assert_not_called()

    def test_identidad_y_permisos_reutilizados_rechazan_otros_destinos(self):
        auth = {'authenticatedUsers': [{'user': 'ficticio', 'db': 'admin'}],
            'authenticatedUserRoles': [{'role': 'readWrite', 'db': c.BASE}],
            'authenticatedUserPrivileges': [{'resource': {'db': c.BASE, 'collection': ''},
                'actions': ['find', 'listCollections', 'listIndexes', 'insert', 'update', 'createIndex']}]}
        c.v.validar_identidad(auth, 'ficticio')
        for fallo in ('usuario', 'rol', 'base', 'privilegios'):
            with self.subTest(fallo=fallo):
                invalido = deepcopy(auth)
                if fallo == 'usuario': invalido['authenticatedUsers'][0]['user'] = 'otro'
                elif fallo == 'rol': invalido['authenticatedUserRoles'][0]['role'] = 'dbOwner'
                elif fallo == 'base': invalido['authenticatedUserPrivileges'][0]['resource']['db'] = 'agrokodit_ensayo'
                else: invalido['authenticatedUserPrivileges'][0]['actions'] = ['find']
                with self.assertRaises(c.v.NoVerificado): c.v.validar_identidad(invalido, 'ficticio')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mongod', required=True, type=Path)
    parser.add_argument('--ejecutar', action='store_true')
    parser.add_argument('--caso', action='append', help='Nombre exacto de un caso para una regresión enfocada.')
    args = parser.parse_args()
    if not args.ejecutar:
        parser.error('Falta --ejecutar; no se inició ningún proceso.')
    sys.meta_path.insert(0, SinConfiguracionReal())
    mongo = MongoTemporal(args.mongod.resolve())
    monitor = Comandos()
    resultado = False
    carpeta = Path(os.environ['LOCALAPPDATA']) / 'AgroKODIT/correcciones_esquema_web' / ('ensayo_' + c.secrets.token_hex(4))
    carpeta.mkdir(parents=True, exist_ok=False)
    try:
        with red_local({mongo.puerto}):
            mongo.arrancar(inicial=True)
            from pymongo import MongoClient
            cliente_inicial = mongo.cliente
            mongo.cliente = MongoClient('127.0.0.1', mongo.puerto, connect=False, directConnection=True,
                serverSelectionTimeoutMS=2000, event_listeners=[monitor])
            cliente_inicial.close()
            CorreccionMongoTests.mongo, CorreccionMongoTests.monitor = mongo, monitor
            suite = unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(BarrerasSinRedTests),
                                       unittest.defaultTestLoader.loadTestsFromTestCase(CorreccionMongoTests)])
            if args.caso:
                casos = [caso for grupo in suite for caso in grupo]
                seleccionados = [caso for caso in casos if caso._testMethodName in args.caso]
                if {caso._testMethodName for caso in seleccionados} != set(args.caso):
                    raise ValueError('Caso de prueba inexistente')
                suite = unittest.TestSuite(seleccionados)
            with (carpeta / 'casos.log').open('w', encoding='utf-8') as log:
                resultado = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
            datos = {'entorno': 'MongoDB 8.0.38 localhost nuevo y datos ficticios',
                'casos': resultado.testsRun, 'fallos': len(resultado.failures), 'errores': len(resultado.errors),
                'subcasos_fallo_tras_escritura': 6, 'atlas': False, 'migraciones': False,
                'fuentes': {p: hashlib.sha256((RAIZ / p).read_bytes()).hexdigest() for p in (
                    'herramientas/locales/corregir_esquema_web.py', 'pruebas/ensayo_correccion_esquema_web.py')},
                'mongo_temporal': str(mongo.carpeta)}
            (carpeta / 'resultado.json').write_text(json.dumps(datos, indent=2), encoding='utf-8')
            print((carpeta / 'casos.log').read_text(encoding='utf-8'))
            print('EVIDENCIA: ' + str(carpeta))
            return 0 if resultado.wasSuccessful() else 1
    finally:
        mongo.cerrar()


if __name__ == '__main__':
    raise SystemExit(main())
