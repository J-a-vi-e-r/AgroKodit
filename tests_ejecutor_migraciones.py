"""Pruebas sin configuración real, sin red y sin ejecutar el flujo de migraciones."""
from contextlib import ExitStack, redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import subprocess
import os
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch
from collections import Counter

import probar_migraciones_atlas as ejecutor


class ColeccionSimulada:
    """Solo implementa las operaciones de este ensayo, en memoria y sin red."""
    def __init__(self):
        self.documentos = []
        self.indices = [{'name': '_id_', 'key': {'_id': 1}, 'unique': True}]

    def coincide(self, documento, filtro):
        for campo, esperado in filtro.items():
            if isinstance(esperado, dict):
                if '$exists' in esperado and (campo in documento) != esperado['$exists']:
                    return False
                if '$ne' in esperado and documento.get(campo) == esperado['$ne']:
                    return False
            elif documento.get(campo) != esperado:
                return False
        return True

    def find(self, filtro, proyeccion=None):
        resultado = []
        for documento in self.documentos:
            if self.coincide(documento, filtro):
                copia = deepcopy(documento)
                if proyeccion:
                    incluidos = [k for k, v in proyeccion.items() if v and k != '_id']
                    if incluidos:
                        copia = {k: v for k, v in copia.items() if k in incluidos or k == '_id'}
                    if proyeccion.get('_id') == 0:
                        copia.pop('_id', None)
                resultado.append(copia)
        return resultado

    def find_one(self, filtro, proyeccion=None):
        return next(iter(self.find(filtro, proyeccion)), None)

    def count_documents(self, filtro):
        return len(self.find(filtro))

    def list_indexes(self):
        return deepcopy(self.indices)

    def index_information(self):
        return {indice['name']: dict(indice, key=list(indice['key'].items())) for indice in self.list_indexes()}

    def create_index(self, claves, **opciones):
        claves = [(claves, 1)] if isinstance(claves, str) else claves
        nombre = opciones.pop('name', '_'.join(k + '_' + str(v) for k, v in claves))
        self.indices.append(dict(name=nombre, key=dict(claves), **opciones))
        return nombre

    def comprobar_unicidad(self, candidato, original=None):
        from pymongo.errors import DuplicateKeyError
        for indice in self.indices:
            if indice.get('unique'):
                for documento in self.documentos:
                    if documento is not original and all(documento.get(k) == candidato.get(k) for k in indice['key']):
                        raise DuplicateKeyError('Duplicado ficticio')

    def insert_one(self, documento):
        copia = deepcopy(documento)
        copia.setdefault('_id', len(self.documentos) + 1)
        self.comprobar_unicidad(copia)
        self.documentos.append(copia)
        return SimpleNamespace(inserted_id=copia['_id'])

    def update_one(self, filtro=None, cambios=None, **opciones):
        filtro = opciones.get('filter', filtro)
        cambios = opciones.get('update', cambios)
        for documento in self.documentos:
            if self.coincide(documento, filtro):
                candidato = deepcopy(documento)
                for ruta, valor in cambios['$set'].items():
                    destino = candidato
                    partes = ruta.split('.')
                    for parte in partes[:-1]:
                        destino = destino.setdefault(parte, {})
                    destino[partes[-1]] = valor
                self.comprobar_unicidad(candidato, documento)
                documento.clear()
                documento.update(candidato)
                return SimpleNamespace(matched_count=1)
        if opciones.get('upsert'):
            self.insert_one(filtro)
            return self.update_one(filtro, cambios)
        return SimpleNamespace(matched_count=0)

    def update_many(self, filtro, cambios):
        ids = [d['_id'] for d in self.find(filtro)]
        for identificador in ids:
            self.update_one({'_id': identificador}, cambios)

    def aggregate(self, pipeline):
        cantidades = Counter(d['entrega_uuid'] for d in self.documentos if d.get('entrega_uuid') is not None)
        return [{'_id': valor, 'cantidad': cantidad} for valor, cantidad in cantidades.items() if cantidad > 1]


class BaseSimulada:
    def __init__(self):
        self.name = 'agrokodit_ensayo'
        self.colecciones = {}

    def list_collection_names(self):
        return list(self.colecciones)

    def create_collection(self, nombre):
        if nombre in self.colecciones:
            from pymongo.errors import CollectionInvalid
            raise CollectionInvalid('No reemplazar colecciones existentes')
        self.colecciones[nombre] = ColeccionSimulada()

    def __getitem__(self, nombre):
        return self.colecciones[nombre]


class SeguridadEjecutorTests(unittest.TestCase):
    def setUp(self):
        self.contexto = ExitStack()
        self.addCleanup(self.contexto.close)
        self.contexto.enter_context(patch('socket.socket.connect', side_effect=AssertionError('Red bloqueada')))
        self.contexto.enter_context(patch('socket.create_connection', side_effect=AssertionError('Red bloqueada')))
        self.contexto.enter_context(patch('socket.getaddrinfo', side_effect=AssertionError('DNS bloqueado')))
        self.contexto.enter_context(redirect_stdout(StringIO()))
        self.host = 'cluster0.ficticio.mongodb.net'
        self.usuario = 'ensayo_exclusivo'
        self.destino = {
            'NAME': 'agrokodit_ensayo', 'ENGINE': 'djongo',
            'CLIENT': {'username': self.usuario, 'authSource': 'admin', 'tls': True,
                       'host': f'mongodb+srv://{self.host}/agrokodit_ensayo'},
        }
        self.estado = {
            'authenticatedUsers': [{'user': self.usuario, 'db': 'admin'}],
            'authenticatedUserRoles': [{'role': 'readWrite', 'db': 'agrokodit_ensayo'}],
            'authenticatedUserPrivileges': [{'resource': {'db': 'agrokodit_ensayo', 'collection': ''},
                'actions': ['find', 'insert', 'update', 'createCollection', 'createIndex', 'listCollections', 'listIndexes']}],
        }

    def conexion(self):
        conexion = Mock(settings_dict=self.destino)
        conexion.connection = SimpleNamespace(name='agrokodit_ensayo')
        conexion.client_connection.admin.command.return_value = {'authInfo': self.estado}
        return conexion

    def test_destino_exclusivo(self):
        ejecutor.revisar_destino(self.destino, self.host, self.usuario)
        for cambios in ({'NAME': 'agrokodit_db'}, {'NAME': 'agrokodit_pruebas'}, {'ENGINE': 'sqlite3'}):
            with self.subTest(cambios=cambios), self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.revisar_destino(dict(self.destino, **cambios), self.host, self.usuario)

    def test_usuario_host_y_tls_no_se_pueden_sustituir(self):
        for cambios in ({'username': 'otro'}, {'authSource': 'otro'}, {'tls': False}, {'host': 'mongodb://otro/agrokodit_db'}):
            destino = dict(self.destino, CLIENT=dict(self.destino['CLIENT'], **cambios))
            with self.subTest(cambios=cambios), self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.revisar_destino(destino, self.host, self.usuario)

    def test_cliente_real_de_django_es_el_validado(self):
        conexion = self.conexion()
        self.assertIs(ejecutor.revisar_conexion(conexion, self.host, self.usuario), conexion.connection)
        conexion.client_connection.admin.command.assert_called_once_with('connectionStatus', showPrivileges=True)

    def test_configuracion_se_copia_sin_opcion_connect_duplicada(self):
        preparada = ejecutor.preparar_configuracion_django(self.host, self.usuario, 'clave-ficticia')
        self.assertNotIn('connect', preparada['DATABASES']['default']['CLIENT'])
        self.assertEqual(preparada['DATABASES']['default']['NAME'], 'agrokodit_ensayo')
        self.assertEqual(preparada['DATABASES']['default']['CLIENT']['username'], self.usuario)
        self.assertEqual(set(preparada['DATABASES']), {'default'})

    def test_respuesta_connectionstatus_incompleta_falla_sin_escribir(self):
        for respuesta in ({}, {'authInfo': None}, {'authInfo': []}):
            conexion = self.conexion()
            conexion.client_connection.admin.command.return_value = respuesta
            with self.subTest(respuesta=respuesta), self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.revisar_conexion(conexion, self.host, self.usuario)

    def test_regresion_con_backend_djongo_real_y_cliente_simulado(self):
        # Proceso separado para no configurar Django globalmente en estas pruebas.
        codigo = '''
import asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from django.conf import settings
from django.db.utils import ConnectionHandler
import probar_migraciones_atlas as ejecutor
host = 'cluster0.ficticio.mongodb.net'
destino = {'ENGINE':'djongo','NAME':'agrokodit_ensayo','CLIENT':{
    'host':f'mongodb+srv://{host}/agrokodit_ensayo','username':'ensayo_exclusivo',
    'password':'ficticia','authSource':'admin','tls':True,'connect':False}}
settings.configure(SECRET_KEY='solo-prueba',DATABASES={'default':destino},INSTALLED_APPS=[])
import django
django.setup()
cliente = MagicMock()
base = cliente.__getitem__.return_value
base.name = 'agrokodit_ensayo'
cliente.admin.command.return_value = {'authInfo':{
    'authenticatedUsers':[{'user':'ensayo_exclusivo','db':'admin'}],
    'authenticatedUserRoles':[{'role':'readWrite','db':'agrokodit_ensayo'}],
    'authenticatedUserPrivileges':[{'resource':{'db':'agrokodit_ensayo','collection':''},'actions':[
        'find','insert','update','createCollection','createIndex','listCollections','listIndexes']}]}}
with patch('socket.socket.connect',side_effect=AssertionError('Sin red')), \\
     patch('socket.getaddrinfo',side_effect=AssertionError('Sin DNS')), \\
     patch('djongo.database.MongoClient',return_value=cliente) as constructor:
    # Reproducir el KeyError original sin construir un cliente ni conectar.
    original = ConnectionHandler({'default':destino})['default']
    try:
        original.ensure_connection()
    except KeyError as error:
        assert error.args == ('connect',)
    else:
        raise AssertionError('No se reprodujo el fallo original')
    constructor.assert_not_called()
    preparada = ejecutor.preparar_configuracion_django(host,'ensayo_exclusivo','ficticia')
    conexion = ConnectionHandler(preparada['DATABASES'])['default']
    assert ejecutor.revisar_conexion(conexion,host,'ensayo_exclusivo') is base
    constructor.assert_called_once()
    assert constructor.call_args.kwargs['connect'] is False
    assert destino['CLIENT']['connect'] is False
    base.list_collection_names.assert_not_called()
    conexion.close()
'''
        resultado = subprocess.run([sys.executable, '-B', '-c', codigo], capture_output=True, text=True)
        self.assertEqual(resultado.returncode, 0, 'Falló la regresión aislada del backend Djongo; no se muestran argumentos del proceso.')

    def test_nombre_fisico_incorrecto_detiene_lecturas(self):
        conexion = self.conexion()
        conexion.connection.name = 'agrokodit_db'
        with self.assertRaises(ejecutor.ErrorEjecucion):
            ejecutor.revisar_conexion(conexion, self.host, self.usuario)
        conexion.client_connection.admin.command.assert_not_called()

    def test_privilegios_amplios_se_rechazan(self):
        conexion = self.conexion()
        self.estado['authenticatedUserPrivileges'].append({'resource': {'anyResource': True}, 'actions': ['find']})
        with self.assertRaises(ejecutor.ErrorEjecucion):
            ejecutor.revisar_conexion(conexion, self.host, self.usuario)

    def test_rechaza_cualquier_privilegio_sobre_otras_bases(self):
        for recurso in ({'db': 'agrokodit_db', 'collection': ''},
                        {'db': 'agrokodit_pruebas', 'collection': ''},
                        {'db': '', 'collection': ''}, {'cluster': True}):
            estado = deepcopy(self.estado)
            estado['authenticatedUserPrivileges'].append({'resource': recurso, 'actions': ['find']})
            with self.subTest(recurso=recurso), self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.validar_aislamiento(estado, self.usuario)

    def test_rechaza_identidad_roles_y_acciones_insuficientes(self):
        for clave, valor in (
            ('authenticatedUsers', [{'user': 'otro', 'db': 'admin'}]),
            ('authenticatedUserRoles', [{'role': 'readWriteAnyDatabase', 'db': 'admin'}]),
            ('authenticatedUserPrivileges', [{'resource': {'db': 'agrokodit_ensayo', 'collection': ''}, 'actions': ['find']}]),
        ):
            estado = dict(self.estado, **{clave: valor})
            with self.subTest(clave=clave), self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.validar_aislamiento(estado, self.usuario)

    def test_variables_solo_del_ensayo(self):
        entorno = {'AGROKODIT_ENSAYO_HOST': self.host, 'AGROKODIT_ENSAYO_USER': self.usuario,
                   'AGROKODIT_ENSAYO_PASSWORD': 'ficticia'}
        with patch.dict(os.environ, entorno, clear=True):
            self.assertEqual(ejecutor.leer_variables(), (self.host, self.usuario, 'ficticia'))
        with patch.dict(os.environ, {'AGROKODIT_TEST_PASSWORD': 'no-utilizar'}, clear=True):
            with self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.leer_variables()
        for cambio in ({'AGROKODIT_ENSAYO_HOST': 'mongodb+srv://no-admitido'}, {'AGROKODIT_ENSAYO_USER': 'agrokodit_tester'}):
            with patch.dict(os.environ, dict(entorno, **cambio), clear=True), self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.leer_variables()

    def test_no_admite_ensayar_migraciones_historicas(self):
        with patch.object(ejecutor, 'import_module') as importar:
            with self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.ensayar_migracion('0004_auto_20260930_1203', Mock(), Mock())
            importar.assert_not_called()

    def esquema_pequeno(self):
        return {'entregas_ficticias': {
            'metadatos': {'name': 'entregas_ficticias', 'fields': {'id': {'type_code': 'int'}},
                          'auto': {'field_names': ['id'], 'seq': 0}},
            'indices': [{'key': [('id', 1)], 'name': '__primary_key__', 'unique': True}],
        }}

    def test_prepara_y_verifica_metadatos_indices_contadores_sin_historial(self):
        base = BaseSimulada()
        esquema = self.esquema_pequeno()
        ejecutor.preparar_esquema(base, esquema)
        ejecutor.verificar_esquema(base, esquema)
        self.assertNotIn('django_migrations', base.list_collection_names())
        base['__schema__'].documentos[0]['auto']['seq'] = 10
        with self.assertRaises(ejecutor.ErrorEjecucion):
            ejecutor.verificar_esquema(base, esquema)

    def test_no_reemplaza_ni_si_una_coleccion_del_esquema_esta_vacia(self):
        base = BaseSimulada()
        base.create_collection('entregas_ficticias')
        with self.assertRaises(ejecutor.ErrorEjecucion):
            ejecutor.preparar_esquema(base, self.esquema_pequeno())
        self.assertEqual(base.list_collection_names(), ['entregas_ficticias'])

    def test_detecta_indice_unico_ausente(self):
        base = BaseSimulada()
        esquema = self.esquema_pequeno()
        ejecutor.preparar_esquema(base, esquema)
        base['entregas_ficticias'].indices = [base['entregas_ficticias'].indices[0]]
        with self.assertRaises(ejecutor.ErrorEjecucion):
            ejecutor.verificar_esquema(base, esquema)

    def test_estado_real_0010_y_operaciones_nuevas_en_mongodb_simulado(self):
        # Usa Django y Djongo reales sin conexión; solo las colecciones son simuladas.
        codigo = '''
import asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
from contextlib import ExitStack
from unittest.mock import patch
from django.conf import settings
import probar_migraciones_atlas as ejecutor
from tests_ejecutor_migraciones import BaseSimulada
settings.configure(**ejecutor.preparar_configuracion_django('cluster0.ficticio.mongodb.net','ensayo_exclusivo','ficticia'))
import django
django.setup()
from django.db import connections
conexion = connections['default']
base = BaseSimulada()
with ExitStack() as contexto:
    contexto.enter_context(patch('socket.socket.connect',side_effect=AssertionError('Sin red')))
    contexto.enter_context(patch('socket.getaddrinfo',side_effect=AssertionError('Sin DNS')))
    contexto.enter_context(patch.object(conexion,'ensure_connection'))
    contexto.enter_context(patch('djongo.schema.DatabaseSchemaEditor.execute',side_effect=AssertionError('No ejecutar SQL')))
    conexion.connection = base
    estado = ejecutor.obtener_estado_anterior()
    esquema = ejecutor.describir_esquema(estado,conexion)
    assert esquema['administracion_trabajador']['metadatos']['fields']['rut']['type_code']=='string'
    assert 'auto' not in esquema['administracion_trabajador']['metadatos']
    assert esquema['administracion_registrocosecha']['metadatos']['auto']=={'field_names':['id'],'seq':0}
    assert 'auth_user' in esquema and 'auth_user_groups' in esquema
    ejecutor.preparar_esquema(base,esquema)
    ejecutor.verificar_esquema(base,esquema)
    coleccion=base['administracion_registrocosecha']
    for identificador in (1,2):
        coleccion.insert_one({'id':identificador,'trabajador_id':'11111111-1','cuartel_id':1,'tarifa_id':1,'cantidad':2})
    for nombre in ejecutor.MIGRACIONES:
        estado=ejecutor.ensayar_migracion(nombre,estado,conexion)
    registros=coleccion.find({})
    assert len({r['entrega_uuid'] for r in registros})==2
    assert all(r['unidad_aplicada'] is None and r['tarifa_aplicada'] is None for r in registros)
    assert all(r['trabajador_id']=='11111111-1' and r['cuartel_id']==1 and r['tarifa_id']==1 for r in registros)
    ejecutor.comprobar_duplicado({'antiguos':[{'pk':1},{'pk':2}]},base)
    assert 'django_migrations' not in base.list_collection_names()
    assert estado.apps.get_model('administracion','RegistroCosecha')._meta.get_field('entrega_uuid').unique
    previo=estado.clone()
    antes=ejecutor.capturar_estado(base)
    estado=ejecutor.ensayar_migracion(ejecutor.MIGRACION_HORA,estado,conexion)
    despues=ejecutor.capturar_estado(base)
    ejecutor.verificar_conservacion_0013(antes,despues,previo)
    assert all(r['registrada_en'] is None for r in coleccion.find({}))
    # Repetir solo la operación reanudable conserva documentos e índices conocidos.
    ejecutor.ensayar_migracion(ejecutor.MIGRACION_HORA,previo.clone(),conexion)
    assert ejecutor.capturar_estado(base)==despues
'''
        resultado = subprocess.run([sys.executable, '-B', '-c', codigo], capture_output=True, text=True)
        self.assertEqual(resultado.returncode, 0, 'Falló el ensayo simulado del estado real; no se muestran parámetros del proceso.')

    def test_base_con_datos_no_se_limpia(self):
        base = MagicMock()
        base.list_collection_names.return_value = ['coleccion_previa']
        base.__getitem__.return_value.count_documents.return_value = 1
        with self.assertRaises(ejecutor.ErrorEjecucion):
            ejecutor.exigir_base_vacia(base)
        base.drop_collection.assert_not_called()
        base.__getitem__.return_value.delete_many.assert_not_called()

    def test_base_vacia_se_acepta_sin_escribir(self):
        base = MagicMock()
        base.list_collection_names.return_value = ['coleccion_vacia']
        base.__getitem__.return_value.count_documents.return_value = 0
        ejecutor.exigir_base_vacia(base)
        self.assertEqual(base.__getitem__.return_value.method_calls, [('count_documents', ({},), {})])

    def test_permiso_fallido_impide_todas_las_escrituras(self):
        with patch.object(ejecutor, 'revisar_conexion', side_effect=ejecutor.ErrorEjecucion('Permisos no válidos')), \
             patch.object(ejecutor, 'preparar_esquema') as preparar, patch.object(ejecutor, 'crear_datos_antiguos') as crear:
            with self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.ejecutar(Mock(), self.host, self.usuario)
            preparar.assert_not_called()
            crear.assert_not_called()

    def test_error_de_migracion_no_se_reintenta(self):
        with patch.object(ejecutor, 'revisar_conexion', return_value=Mock()), \
             patch.object(ejecutor, 'exigir_base_vacia'), \
             patch.object(ejecutor, 'obtener_estado_anterior', return_value=Mock()), \
             patch.object(ejecutor, 'describir_esquema', return_value={}), \
             patch.object(ejecutor, 'preparar_esquema', side_effect=RuntimeError('ficticio')) as preparar, \
             patch.object(ejecutor, 'crear_datos_antiguos') as crear:
            with self.assertRaises(RuntimeError):
                ejecutor.ejecutar(Mock(), self.host, self.usuario)
            preparar.assert_called_once()
            crear.assert_not_called()

    def test_orden_del_flujo_solo_simulado(self):
        pasos = []
        reemplazos = {
            'revisar_conexion': lambda *args: pasos.append('permisos') or MagicMock(),
            'exigir_base_vacia': lambda *args: pasos.append('vacia'),
            'obtener_estado_anterior': lambda: pasos.append('estado') or Mock(),
            'describir_esquema': lambda *args: pasos.append('descripcion') or {},
            'preparar_esquema': lambda *args: pasos.append('preparar'),
            'verificar_esquema': lambda *args: pasos.append('verificar'),
            'ensayar_migracion': lambda nombre, estado, *args: pasos.append(nombre) or estado,
            'crear_datos_antiguos': lambda *args: pasos.append('ficticios') or {},
            'comprobar_historico': lambda *args: pasos.append('historico'),
            'comprobar_duplicado': lambda *args: pasos.append('duplicado'),
            'comprobar_servicio': lambda *args: pasos.append('servicio'),
        }
        with patch.multiple(ejecutor, **reemplazos):
            ejecutor.ejecutar(Mock(), self.host, self.usuario)
        self.assertEqual(pasos, ['permisos', 'vacia', 'estado', 'descripcion', 'preparar', 'verificar', 'ficticios',
                               'permisos', ejecutor.MIGRACIONES[0], 'permisos', ejecutor.MIGRACIONES[1],
                               'historico', 'duplicado', 'servicio'])

    def test_no_arranca_sin_bandera_explicita(self):
        with patch.object(sys, 'argv', ['ejecutor']), patch.object(ejecutor, 'revisar_entorno') as revisar:
            with self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.main()
            revisar.assert_not_called()

    def test_modo_solo_lectura_nunca_ejecuta_el_ensayo(self):
        conexion = self.conexion()
        with patch.object(ejecutor, 'ejecutar') as escribir:
            ejecutor.seleccionar_modo(conexion, self.host, self.usuario, solo_verificar=True)
            escribir.assert_not_called()
        conexion.client_connection.admin.command.assert_called_once_with('connectionStatus', showPrivileges=True)

    def test_modo_solo_lectura_fallido_tampoco_escribe(self):
        from pymongo.errors import OperationFailure
        conexion = self.conexion()
        conexion.client_connection.admin.command.side_effect = OperationFailure('bad auth', code=8000)
        with patch.object(ejecutor, 'ejecutar') as escribir:
            with self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.seleccionar_modo(conexion, self.host, self.usuario, solo_verificar=True)
            escribir.assert_not_called()

    def test_modo_solo_servicio_no_invoca_el_ensayo_completo(self):
        with patch.object(ejecutor, 'ejecutar_solo_servicio') as parcial, patch.object(ejecutor, 'ejecutar') as completo:
            conexion = Mock()
            ejecutor.seleccionar_modo(conexion, self.host, self.usuario, False, solo_servicio=True)
            parcial.assert_called_once_with(conexion, self.host, self.usuario)
            completo.assert_not_called()

    def test_modo_0013_no_invoca_el_ensayo_completo_ni_el_servicio(self):
        with patch.object(ejecutor, 'ejecutar_solo_hora') as hora, \
             patch.object(ejecutor, 'ejecutar') as completo, patch.object(ejecutor, 'ejecutar_solo_servicio') as servicio:
            conexion = Mock()
            ejecutor.seleccionar_modo(conexion, self.host, self.usuario, False, solo_hora=True)
            hora.assert_called_once_with(conexion, self.host, self.usuario)
            completo.assert_not_called()
            servicio.assert_not_called()

    def test_0013_sin_permiso_no_aplica_operaciones(self):
        with patch.object(ejecutor, 'revisar_conexion', side_effect=ejecutor.ErrorEjecucion('No autorizado')), \
             patch.object(ejecutor, 'ensayar_migracion') as aplicar:
            with self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.ejecutar_solo_hora(Mock(), self.host, self.usuario)
            aplicar.assert_not_called()

    def test_flujo_0013_carga_estado_0012_pero_aplica_solo_0013(self):
        conexion, base, previo = Mock(), Mock(), Mock()
        with patch.object(ejecutor, 'revisar_conexion', return_value=base) as permisos, \
             patch.object(ejecutor, 'recuperar_datos_ficticios', return_value={}), \
             patch.object(ejecutor, 'verificar_estado_existente'), \
             patch('django.db.migrations.loader.MigrationLoader') as cargador, \
             patch.object(ejecutor, 'capturar_estado', side_effect=[{'antes': 1}, {'despues': 1}]), \
             patch.object(ejecutor, 'verificar_conservacion_0013') as conservar, \
             patch.object(ejecutor, 'ensayar_migracion') as aplicar, \
             patch.object(ejecutor, 'preparar_esquema') as preparar:
            cargador.return_value.project_state.return_value = previo
            ejecutor.ejecutar_solo_hora(conexion, self.host, self.usuario)
            cargador.assert_called_once_with(None)
            cargador.return_value.project_state.assert_called_once_with([('administracion', ejecutor.MIGRACIONES[-1])])
            aplicar.assert_called_once_with(ejecutor.MIGRACION_HORA, previo.clone.return_value, conexion)
            self.assertEqual(permisos.call_count, 2)
            conservar.assert_called_once_with({'antes': 1}, {'despues': 1}, previo)
            preparar.assert_not_called()

    def test_verificacion_0013_detecta_cambios_no_autorizados(self):
        from datetime import datetime
        base = BaseSimulada()
        for nombre in ('__schema__', 'registros', 'trabajadores'):
            base.create_collection(nombre)
        base['registros'].insert_one({'id': 1, 'entrega_uuid': 'a' * 32, 'cantidad': 2, 'tarifa_aplicada': 500})
        base['trabajadores'].insert_one({'rut': '11111111-1', 'ultima_entrega_en': datetime(2026, 1, 1)})
        base['__schema__'].insert_one({'name': 'registros', 'fields': {}, 'auto': {'field_names': ['id'], 'seq': 1}})
        base['__schema__'].insert_one({'name': 'trabajadores', 'fields': {}})
        estado = Mock()
        estado.apps.get_model.side_effect = lambda app, modelo: SimpleNamespace(
            _meta=SimpleNamespace(db_table='registros' if modelo=='RegistroCosecha' else 'trabajadores'))
        antes = ejecutor.capturar_estado(base)
        base['registros'].update_many({'registrada_en': {'$exists': False}}, {'$set': {'registrada_en': None}})
        for campo in ('ultima_entrega_en', 'ultima_entrega_uuid'):
            base['trabajadores'].update_many({campo: {'$exists': False}}, {'$set': {campo: None}})
        base['__schema__'].update_one({'name': 'registros'}, {'$set': {'fields.registrada_en': {'type_code': 'date'}}})
        base['__schema__'].update_one({'name': 'trabajadores'}, {'$set': {
            'fields.ultima_entrega_en': {'type_code': 'date'}, 'fields.ultima_entrega_uuid': {'type_code': 'string'}}})
        despues = ejecutor.capturar_estado(base)
        ejecutor.verificar_conservacion_0013(antes, despues, estado)
        for campo, valor in (('cantidad', 99), ('tarifa_aplicada', 999), ('entrega_uuid', 'b' * 32)):
            alterado = deepcopy(despues)
            alterado['registros']['documentos'][0][campo] = valor
            with self.subTest(campo=campo), self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.verificar_conservacion_0013(antes, alterado, estado)
        alterado = deepcopy(despues)
        alterado['__schema__']['documentos'][0]['auto']['seq'] = 99
        with self.assertRaises(ejecutor.ErrorEjecucion):
            ejecutor.verificar_conservacion_0013(antes, alterado, estado)
        alterado = deepcopy(despues)
        alterado['registros']['indices'] = []
        with self.assertRaises(ejecutor.ErrorEjecucion):
            ejecutor.verificar_conservacion_0013(antes, alterado, estado)

    def test_solo_servicio_no_prepara_esquema_ni_migra(self):
        base, datos = Mock(), {'planillera_id': 1}
        with patch.object(ejecutor, 'revisar_conexion', return_value=base) as permisos, \
             patch.object(ejecutor, 'recuperar_datos_ficticios', return_value=datos), \
             patch.object(ejecutor, 'verificar_estado_existente') as verificar, \
             patch.object(ejecutor, 'comprobar_servicio') as servicio, \
             patch.object(ejecutor, 'preparar_esquema') as preparar, \
             patch.object(ejecutor, 'ensayar_migracion') as migrar:
            ejecutor.ejecutar_solo_servicio(Mock(), self.host, self.usuario)
            permisos.assert_called_once()
            verificar.assert_called_once_with(base, datos)
            servicio.assert_called_once_with(datos, modificar_huerto=False, base=base)
            preparar.assert_not_called()
            migrar.assert_not_called()

    def test_solo_servicio_falla_sin_permisos_o_estado_y_no_escribe(self):
        for fase in ('revisar_conexion', 'verificar_estado_existente'):
            with self.subTest(fase=fase), \
                 patch.object(ejecutor, 'revisar_conexion', return_value=Mock()), \
                 patch.object(ejecutor, 'recuperar_datos_ficticios', return_value={}), \
                 patch.object(ejecutor, 'verificar_estado_existente'), \
                 patch.object(ejecutor, fase, side_effect=ejecutor.ErrorEjecucion('Detener')), \
                 patch.object(ejecutor, 'comprobar_servicio') as servicio:
                with self.assertRaises(ejecutor.ErrorEjecucion):
                    ejecutor.ejecutar_solo_servicio(Mock(), self.host, self.usuario)
                servicio.assert_not_called()

    def test_estado_existente_exige_campos_contador_e_indice(self):
        base = BaseSimulada()
        esquema = self.esquema_pequeno()
        definicion = esquema['entregas_ficticias']
        definicion['metadatos']['fields'].update({
            'entrega_uuid': {'type_code': 'string'}, 'unidad_aplicada': {'type_code': 'string'},
            'tarifa_aplicada': {'type_code': 'int'},
        })
        definicion['indices'].append({'key': [('entrega_uuid', 1)], 'name': 'uuid_unico', 'unique': True})
        ejecutor.preparar_esquema(base, esquema)
        datos = {'tabla_registros': 'entregas_ficticias'}
        ejecutor.verificar_estado_existente(base, datos)
        base['entregas_ficticias'].indices = [i for i in base['entregas_ficticias'].indices if i['name'] != 'uuid_unico']
        with self.assertRaises(ejecutor.ErrorEjecucion):
            ejecutor.verificar_estado_existente(base, datos)

    def test_etapa_10_con_datos_previos_en_sqlite_y_sin_red(self):
        codigo = '''
import asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
from contextlib import ExitStack,redirect_stdout
from io import StringIO
from unittest.mock import Mock,patch
from django.conf import settings
settings.configure(SECRET_KEY='solo-local',USE_TZ=True,COSECHA_INTERVALO_SEGUNDOS=0,DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}},INSTALLED_APPS=['django.contrib.auth','django.contrib.contenttypes','administracion'])
import django
django.setup()
from django.apps import apps
from django.db import connection
from django.contrib.auth.models import User
from administracion.models import Predio,Huerto,Cuartel,Trabajador,RegistroCosecha,Tarifa
import probar_migraciones_atlas as ejecutor
from tests_ejecutor_migraciones import BaseSimulada
with ExitStack() as contexto:
    contexto.enter_context(patch('socket.socket.connect',side_effect=AssertionError('Sin red')))
    contexto.enter_context(patch('socket.getaddrinfo',side_effect=AssertionError('Sin DNS')))
    contexto.enter_context(redirect_stdout(StringIO()))
    with connection.schema_editor() as editor:
        for modelo in apps.get_models(): editor.create_model(modelo)
    planillera=User.objects.create(username='ficticio_planillera',password='!',is_active=True)
    cosechador=User.objects.create(username='ficticio_cosechador',password='!',is_active=True)
    Trabajador.objects.create(rut='22222222-2',usuario=planillera,cargo='Planillera/o')
    predio=Predio.objects.create(nombre='Predio FICTICIO',ubicacion='Solo pruebas')
    huerto=Huerto.objects.create(nombre='Huerto FICTICIO',predio=predio,tipo_unidad='BIN',tarifa_pago=1234)
    cuartel=Cuartel.objects.create(nombre='Cuartel FICTICIO',huerto=huerto,hectareas=1)
    trabajador=Trabajador.objects.create(rut='11111111-1',usuario=cosechador,cargo='Temporero/a',cuartel_asignado=cuartel)
    tarifa=Tarifa.objects.create(nombre='Anterior FICTICIA',precio=100)
    antiguos=[RegistroCosecha.objects.create(trabajador=trabajador,cuartel=cuartel,tarifa=tarifa,cantidad=2).pk for _ in range(2)]
    RegistroCosecha.objects.filter(pk__in=antiguos).update(unidad_aplicada=None,tarifa_aplicada=None)
    originales=list(RegistroCosecha.objects.filter(pk__in=antiguos).values())
    base=BaseSimulada()
    base.create_collection('__schema__');base.create_collection('administracion_registrocosecha')
    base['__schema__'].insert_one({'name':'administracion_registrocosecha','fields':{'entrega_uuid':{'type_code':'string'},'unidad_aplicada':{'type_code':'string'},'tarifa_aplicada':{'type_code':'int'}},'auto':{'field_names':['id'],'seq':100}})
    base['administracion_registrocosecha'].create_index([('entrega_uuid',1)],unique=True)
    with patch.object(ejecutor,'revisar_conexion',return_value=base), \\
         patch.object(ejecutor,'preparar_esquema',side_effect=AssertionError('No preparar')), \\
         patch.object(ejecutor,'ensayar_migracion',side_effect=AssertionError('No migrar')):
        for cantidad_final in (3,4):
            ejecutor.ejecutar_solo_servicio(Mock(),'host-ficticio','usuario-ficticio')
            assert RegistroCosecha.objects.count()==cantidad_final
            nuevo=RegistroCosecha.objects.order_by('-pk').first()
            assert nuevo.unidad_aplicada=='BIN' and nuevo.tarifa_aplicada==1234
            huerto.refresh_from_db()
            assert huerto.tipo_unidad=='BIN' and huerto.tarifa_pago==1234
            assert list(RegistroCosecha.objects.filter(pk__in=antiguos).values())==originales
'''
        resultado = subprocess.run([sys.executable, '-B', '-c', codigo], capture_output=True, text=True)
        self.assertEqual(resultado.returncode, 0, 'Falló el ensayo local de etapa 10; no se muestran parámetros del proceso.')

    def test_python_ajeno_se_rechaza(self):
        with patch.object(sys, 'executable', str(Path(__file__).parent / 'otro_python.exe')):
            with self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.revisar_entorno()

    def test_errores_no_exponen_secretos(self):
        self.assertNotIn('secreto-ficticio', ejecutor.informar_error(RuntimeError('secreto-ficticio')))
        with self.assertRaises(RuntimeError), redirect_stdout(StringIO()) as salida:
            def fallar():
                print('secreto-ficticio')
                raise RuntimeError('secreto-ficticio')
            ejecutor.ejecutar_fase('Prueba', fallar)
        self.assertNotIn('secreto-ficticio', salida.getvalue())

    def test_operationfailure_prevalece_sobre_indexerror_del_pool(self):
        from pymongo.errors import OperationFailure
        error = OperationFailure('bad auth : authentication failed; secreto-ficticio', code=8000)
        error.__context__ = IndexError('pool vacío; secreto-ficticio')
        diagnostico = ejecutor.informar_error(error)
        self.assertIn('rechazó la autenticación', diagnostico)
        self.assertIn('8000', diagnostico)
        self.assertNotIn('IndexError', diagnostico)
        self.assertNotIn('secreto-ficticio', diagnostico)

    def test_error_envuelto_por_django_conserva_diagnostico(self):
        from pymongo.errors import OperationFailure
        error = RuntimeError('URI-privada-ficticia')
        error.__cause__ = OperationFailure('mensaje-privado-ficticio', code=18)
        error.__cause__.__context__ = IndexError('contexto-interno')
        diagnostico = ejecutor.informar_error(error)
        self.assertIn('autenticación', diagnostico)
        self.assertIn('18', diagnostico)
        self.assertNotIn('privada', diagnostico)
        self.assertNotIn('privado', diagnostico)

    def test_distingue_autorizacion_de_autenticacion(self):
        from pymongo.errors import OperationFailure
        for codigo, mensaje in ((13, 'secreto-ficticio'), (8000, 'not authorized; secreto-ficticio')):
            with self.subTest(codigo=codigo):
                diagnostico = ejecutor.informar_error(OperationFailure(mensaje, code=codigo))
                self.assertIn('autorización', diagnostico)
                self.assertNotIn('rechazó la autenticación', diagnostico)
                self.assertNotIn('secreto-ficticio', diagnostico)

    def test_no_inventa_causa_si_operationfailure_no_es_reconocido(self):
        from pymongo.errors import OperationFailure
        diagnostico = ejecutor.informar_error(OperationFailure('usuario-y-uri-ficticios', code=8000))
        self.assertIn('no corresponde a una categoría reconocida', diagnostico)
        self.assertIn('8000', diagnostico)
        self.assertNotIn('usuario-y-uri-ficticios', diagnostico)
        sin_codigo = ejecutor.informar_error(OperationFailure('secreto-ficticio'))
        self.assertIn('sin código MongoDB', sin_codigo)
        self.assertNotIn('secreto-ficticio', sin_codigo)

    def test_comando_no_soportado_y_detalles_sensibles_se_ocultan(self):
        from pymongo.errors import OperationFailure
        error = OperationFailure('secreto-ficticio', code=59, details={
            'code': 59, 'codeName': 'CommandNotFound', 'errmsg': 'uri-y-clave-ficticias',
            'command': {'password': 'clave-no-mostrar'},
        })
        diagnostico = ejecutor.informar_error(error)
        self.assertIn('no admite el comando', diagnostico)
        self.assertIn('59', diagnostico)
        self.assertNotIn('fictici', diagnostico)
        self.assertNotIn('clave-no-mostrar', diagnostico)

    def test_fallo_de_autenticacion_en_connectionstatus_impide_escrituras(self):
        from pymongo.errors import OperationFailure
        conexion = self.conexion()
        conexion.client_connection.admin.command.side_effect = OperationFailure('bad auth; secreto-ficticio', code=8000)
        with patch.object(ejecutor, 'preparar_esquema') as preparar:
            with self.assertRaises(ejecutor.ErrorEjecucion) as capturada:
                ejecutor.ejecutar(conexion, self.host, self.usuario)
            preparar.assert_not_called()
        self.assertIn('connectionStatus', str(capturada.exception))
        self.assertIn('autenticación', str(capturada.exception))
        self.assertNotIn('secreto-ficticio', str(capturada.exception))
        self.assertIsInstance(capturada.exception.__cause__, OperationFailure)

    def test_contextos_ciclicos_no_bloquean_el_diagnostico(self):
        error = RuntimeError('no-publicar')
        contexto = IndexError('no-publicar')
        error.__context__ = contexto
        contexto.__context__ = error
        self.assertNotIn('no-publicar', ejecutor.informar_error(error))

    def test_ninguna_configuracion_principal_cargada(self):
        self.assertNotIn('agrokodit.settings', sys.modules)
        self.assertNotIn('agrokodit.datos', sys.modules)
        self.assertNotIn('agrokodit.settings_pruebas', sys.modules)

    def test_modo_0014_0015_no_reconstruye_ni_repite_otros_modos(self):
        with patch.object(ejecutor, 'ejecutar_solo_qr_cuadrillas') as nuevo, patch.object(ejecutor, 'ejecutar') as completo, \
                patch.object(ejecutor, 'ejecutar_solo_hora') as hora, patch.object(ejecutor, 'ejecutar_solo_servicio') as servicio:
            ejecutor.seleccionar_modo(Mock(), self.host, self.usuario, False, solo_qr_cuadrillas=True)
            nuevo.assert_called_once()
            completo.assert_not_called()
            hora.assert_not_called()
            servicio.assert_not_called()
            with self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.seleccionar_modo(Mock(), self.host, self.usuario, True, solo_qr_cuadrillas=True)

    def test_0014_0015_no_escribe_si_falla_permiso_o_prevalidacion(self):
        with patch.object(ejecutor, 'revisar_conexion', side_effect=ejecutor.ErrorEjecucion('Sin permiso')), \
                patch.object(ejecutor, 'ensayar_migracion') as migrar, patch.object(ejecutor, 'comprobar_qr_cuadrillas') as pruebas:
            with self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.ejecutar_solo_qr_cuadrillas(Mock(), self.host, self.usuario)
            migrar.assert_not_called()
            pruebas.assert_not_called()

    def test_conservacion_final_rechaza_cambios_y_permite_solo_contadores_crecientes(self):
        antes = {'__schema__': {'documentos': [{'_id': 1, 'name': 'auth_user', 'auto': {'seq': 2, 'field_names': ['id']}}], 'indices': []},
                 'auth_user': {'documentos': [{'_id': 1, 'id': 1, 'username': 'ficticio'}], 'indices': []}}
        despues = deepcopy(antes)
        despues['__schema__']['documentos'][0]['auto']['seq'] = 3
        despues['auth_user']['documentos'].append({'_id': 2, 'id': 3, 'username': 'nuevo-ficticio'})
        ejecutor.verificar_conservacion_final(antes, despues)
        for alteracion in ('documento', 'contador', 'indice', 'historial'):
            mal = deepcopy(despues)
            if alteracion == 'documento': mal['auth_user']['documentos'][0]['username'] = 'alterado'
            if alteracion == 'contador': mal['__schema__']['documentos'][0]['auto']['seq'] = 1
            if alteracion == 'indice': mal['auth_user']['indices'].append({'name': 'inesperado'})
            if alteracion == 'historial': mal['django_migrations'] = {'documentos': [], 'indices': []}
            with self.subTest(alteracion=alteracion), self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.verificar_conservacion_final(antes, mal)

    def test_indices_duplicados_se_rechazan_sin_cambiar_ficticios(self):
        base = BaseSimulada()
        base.create_collection('ficticios')
        base['ficticios'].create_index('qr_uuid', unique=True)
        base['ficticios'].insert_one({'id': 1, 'qr_uuid': 'uno'})
        base['ficticios'].insert_one({'id': 2, 'qr_uuid': 'dos'})
        antes = ejecutor.capturar_estado(base)
        ejecutor.comprobar_rechazo_unico(base, 'ficticios', {'id': 2}, 'qr_uuid', 'uno')
        self.assertEqual(ejecutor.capturar_estado(base), antes)

    def test_0014_0015_con_djongo_real_y_mongo_simulado_sin_red(self):
        codigo = r'''
import asyncio,uuid
asyncio.set_event_loop(asyncio.new_event_loop())
from contextlib import ExitStack
from unittest.mock import patch
from django.conf import settings
import probar_migraciones_atlas as e
from tests_ejecutor_migraciones import BaseSimulada
settings.configure(**e.preparar_configuracion_django('cluster0.ficticio.mongodb.net','ensayo_exclusivo','ficticia'))
import django
django.setup()
from django.db import connections
from django.db.migrations.loader import MigrationLoader
from djongo.sql2mongo.query import Query
from types import SimpleNamespace
c=connections['default']; base=BaseSimulada()
with ExitStack() as contexto:
    contexto.enter_context(patch('socket.socket.connect',side_effect=AssertionError('Sin red')))
    contexto.enter_context(patch('socket.getaddrinfo',side_effect=AssertionError('Sin DNS')))
    contexto.enter_context(patch.object(c,'ensure_connection'))
    c.connection=base
    estado=MigrationLoader(None).project_state([('administracion',e.MIGRACION_HORA)])
    esquema=e.describir_esquema(estado,c)
    e.preparar_esquema(base,esquema)
    def insertar(tabla,**valores):
        documento={campo:None for campo in esquema[tabla]['metadatos']['fields']}
        documento.update(valores);base[tabla].insert_one(documento)
        auto=esquema[tabla]['metadatos'].get('auto')
        if auto:
            seq=max(doc['id'] for doc in base[tabla].documentos)
            base['__schema__'].update_one({'name':tabla},{'$set':{'auto.seq':seq}})
    insertar('auth_user',id=1,username='ficticio_cosechador',is_active=True)
    insertar('auth_user',id=2,username='ficticio_planillera',is_active=True)
    insertar('administracion_predio',id=1,nombre='FICTICIO')
    insertar('administracion_huerto',id=1,predio_id=1,nombre='FICTICIO',tipo_unidad='BIN',tarifa_pago=500)
    insertar('administracion_cuartel',id=1,huerto_id=1,nombre='FICTICIO')
    insertar('administracion_trabajador',rut='ficticio-1',usuario_id=1,cuartel_asignado_id=1,cargo='Temporero/a')
    insertar('administracion_trabajador',rut='ficticio-2',usuario_id=2,cargo='Planillera/o')
    insertar('administracion_tarifa',id=1,nombre='FICTICIA',precio=500)
    for numero in (1,2): insertar('administracion_registrocosecha',id=numero,trabajador_id='ficticio-1',cuartel_id=1,tarifa_id=1,cantidad=2,entrega_uuid=uuid.uuid4(),unidad_aplicada='BIN',tarifa_aplicada=500)
    antes=e.capturar_estado(base)
    e.verificar_estado_0013(antes,estado,c)
    # Distintos daños deben detener la prevalidación sin preparar ni reparar nada.
    from copy import deepcopy
    for tipo in ('hora','contador','qr','coleccion','indice','relacion'):
        mal=deepcopy(antes)
        if tipo=='hora': mal['administracion_registrocosecha']['documentos'][0].pop('registrada_en')
        if tipo=='contador': next(d for d in mal['__schema__']['documentos'] if d['name']=='auth_user')['auto']['seq']=0
        if tipo=='qr': mal['administracion_trabajador']['documentos'][0]['qr_uuid']=uuid.uuid4()
        if tipo=='coleccion': mal['administracion_cuadrilla']={'documentos':[],'indices':[]}
        if tipo=='indice': mal['administracion_registrocosecha']['indices']=[]
        if tipo=='relacion': mal['administracion_cuartel']['documentos'][0]['huerto_id']=999
        try: e.verificar_estado_0013(mal,estado,c)
        except e.ErrorEjecucion: pass
        else: raise AssertionError('No se detectó un estado incompatible')
    def ejecutar_sql(editor,sql,params=None):
        Query(None,base,SimpleNamespace(enforce_schema=False,cached_collections=set(base.list_collection_names())),str(sql),params or [])
    contexto.enter_context(patch('djongo.schema.DatabaseSchemaEditor.execute',ejecutar_sql))
    for nombre in e.MIGRACIONES_QR_CUADRILLAS:
        nuevo=e.ensayar_migracion(nombre,estado.clone(),c)
        despues=e.capturar_estado(base)
        e.verificar_cambios_migracion(antes,despues,nuevo,nombre,c)
        if nombre==e.MIGRACIONES_QR_CUADRILLAS[0]:
            try: e.verificar_estado_0013(despues,estado,c)
            except e.ErrorEjecucion: pass
            else: raise AssertionError('No se rechazó el intento parcialmente aplicado')
        antes,estado=despues,nuevo
    assert 'django_migrations' not in base.list_collection_names()
    assert e.capturar_estado(base)==antes
'''
        resultado = subprocess.run([sys.executable, '-B', '-c', codigo], capture_output=True, text=True)
        self.assertEqual(resultado.returncode, 0, resultado.stderr[-3000:])

    def test_funcional_qr_cuadrillas_con_sqlite_en_memoria(self):
        codigo = r'''
import asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
from contextlib import ExitStack
from unittest.mock import patch
from django.conf import settings
settings.configure(SECRET_KEY='ficticia',USE_TZ=True,TIME_ZONE='America/Santiago',DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}},INSTALLED_APPS=['django.contrib.auth','django.contrib.contenttypes','administracion'])
import django
django.setup()
from django.db import connection
from django.apps import apps
import probar_migraciones_atlas as e
from administracion.models import RegistroCosecha,BinCuadrilla,Trabajador
with ExitStack() as contexto:
    contexto.enter_context(patch('socket.socket.connect',side_effect=AssertionError('Sin red')))
    contexto.enter_context(patch('socket.getaddrinfo',side_effect=AssertionError('Sin DNS')))
    with connection.schema_editor() as editor:
        for modelo in apps.get_models(): editor.create_model(modelo)
    with patch.object(e,'comprobar_rechazo_unico') as unico:
        e.comprobar_qr_cuadrillas(None)
        assert unico.call_count==3
    assert RegistroCosecha.objects.count()==5
    assert BinCuadrilla.objects.count()==3
    assert len(set(Trabajador.objects.values_list('qr_uuid',flat=True)))==5
'''
        resultado = subprocess.run([sys.executable, '-B', '-c', codigo], capture_output=True, text=True)
        self.assertEqual(resultado.returncode, 0, resultado.stderr[-3000:])

    def test_flujo_0014_0015_respeta_orden_y_dependencias_sin_historial(self):
        base, conexion = Mock(), Mock()
        estado13, estado14, estado15 = Mock(), Mock(), Mock()
        copias = [Mock() for _ in range(4)]
        with patch('django.db.migrations.loader.MigrationLoader') as cargador, \
                patch.object(ejecutor, 'revisar_conexion', return_value=base) as permisos, \
                patch.object(ejecutor, 'capturar_estado', side_effect=copias), \
                patch.object(ejecutor, 'verificar_estado_0013') as previo, \
                patch.object(ejecutor, 'ensayar_migracion', side_effect=[estado14, estado15]) as migrar, \
                patch.object(ejecutor, 'verificar_cambios_migracion') as comparar, \
                patch.object(ejecutor, 'comprobar_qr_cuadrillas') as funcional, \
                patch.object(ejecutor, 'verificar_conservacion_final') as conservar, \
                patch.object(ejecutor, 'preparar_esquema') as preparar, \
                patch.object(ejecutor, 'crear_datos_antiguos') as datos_antiguos:
            cargador.return_value.project_state.return_value = estado13
            ejecutor.ejecutar_solo_qr_cuadrillas(conexion, self.host, self.usuario)
            cargador.assert_called_once_with(None)
            cargador.return_value.project_state.assert_called_once_with([('administracion', ejecutor.MIGRACION_HORA)])
            previo.assert_called_once_with(copias[0], estado13, conexion)
            self.assertEqual([llamada.args[0] for llamada in migrar.call_args_list], list(ejecutor.MIGRACIONES_QR_CUADRILLAS))
            self.assertEqual(permisos.call_count, 4)
            self.assertEqual(comparar.call_count, 2)
            funcional.assert_called_once_with(base)
            conservar.assert_called_once_with(copias[2], copias[3])
            preparar.assert_not_called()
            datos_antiguos.assert_not_called()

    def test_prevalidacion_o_error_0014_detienen_0015_y_pruebas(self):
        for fase in ('previo', 'migracion', 'conservacion', 'permisos_segunda'):
            with self.subTest(fase=fase), patch('django.db.migrations.loader.MigrationLoader'), \
                    patch.object(ejecutor, 'revisar_conexion', return_value=Mock()) as permisos, \
                    patch.object(ejecutor, 'capturar_estado'), \
                    patch.object(ejecutor, 'verificar_estado_0013') as previo, \
                    patch.object(ejecutor, 'ensayar_migracion') as migrar, \
                    patch.object(ejecutor, 'verificar_cambios_migracion') as conservar, \
                    patch.object(ejecutor, 'comprobar_qr_cuadrillas') as funcional:
                error = ejecutor.ErrorEjecucion('Fallo ficticio: detenerse')
                if fase == 'previo': previo.side_effect = error
                if fase == 'migracion': migrar.side_effect = error
                if fase == 'conservacion': conservar.side_effect = error
                if fase == 'permisos_segunda': permisos.side_effect = [Mock(), Mock(), error]
                with self.assertRaises(ejecutor.ErrorEjecucion):
                    ejecutor.ejecutar_solo_qr_cuadrillas(Mock(), self.host, self.usuario)
                self.assertLessEqual(migrar.call_count, 1)
                funcional.assert_not_called()


class Ensayo0016Tests(unittest.TestCase):
    def test_rechazo_aislamiento_precede_cualquier_migracion(self):
        with patch.object(ejecutor, 'revisar_conexion', side_effect=ejecutor.ErrorEjecucion('Permiso rechazado')), patch.object(ejecutor, 'ensayar_migracion') as migrar, patch.object(ejecutor, 'comprobar_trazabilidad_ensayo') as funcional:
            with redirect_stdout(StringIO()), self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.ejecutar_solo_trazabilidad(Mock(), 'host-ficticio', 'usuario-ficticio')
        migrar.assert_not_called()
        funcional.assert_not_called()

    def test_funcional_0016_solo_sqlite_sin_red(self):
        codigo = r'''
import asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
from unittest.mock import patch
from django.conf import settings
settings.configure(SECRET_KEY='solo-ficticia',USE_TZ=True,TIME_ZONE='America/Santiago',DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}},INSTALLED_APPS=['django.contrib.auth','django.contrib.contenttypes','administracion'])
import django
django.setup()
from django.db import connection
from django.apps import apps
import probar_migraciones_atlas as ejecutor
from administracion.models import TrazabilidadCosecha,RegistroCosecha
with patch('socket.socket.connect',side_effect=AssertionError('Sin red')), patch('socket.getaddrinfo',side_effect=AssertionError('Sin DNS')):
    with connection.schema_editor() as editor:
        for modelo in apps.get_models(): editor.create_model(modelo)
    ejecutor.comprobar_trazabilidad_ensayo()
    assert RegistroCosecha.objects.count()==3
    assert TrazabilidadCosecha.objects.count()==3
    assert set(TrazabilidadCosecha.objects.values_list('estado',flat=True))=={'CONFIRMADO'}
'''
        resultado = subprocess.run([sys.executable, '-B', '-c', codigo], capture_output=True, text=True)
        self.assertEqual(resultado.returncode, 0, resultado.stderr[-2500:])


class Ensayo0017Tests(unittest.TestCase):
    def setUp(self):
        self.contexto = ExitStack()
        self.addCleanup(self.contexto.close)
        for ruta in ('socket.socket.connect', 'socket.create_connection', 'socket.getaddrinfo'):
            self.contexto.enter_context(patch(ruta, side_effect=AssertionError('Sin red ni DNS')))
        self.contexto.enter_context(redirect_stdout(StringIO()))

    def ejecutar_local(self, codigo):
        resultado = subprocess.run([sys.executable, '-B', '-c', codigo], capture_output=True, text=True)
        self.assertEqual(resultado.returncode, 0, resultado.stderr[-3500:])

    def test_diagnostico_identifica_coleccion_clave_y_origen_sin_datos_sensibles(self):
        tabla = 'administracion_registrocosecha'
        campo = 'jornada_cuadrilla_id'
        esquema = {tabla: {'indices': [{'key': [(campo, 1)], 'unique': False}],
                           'relaciones': {campo: ('administracion_jornadacuadrilla', 'id')}}}
        copia = {tabla: {'indices': [], 'documentos': []}}
        antes = deepcopy(copia)
        texto = '\n'.join(ejecutor.diagnosticar_indices_previos(copia, esquema))
        for esperado in (tabla, campo, 'no único', 'ausente', 'ForeignKey', 'db_index=True'):
            self.assertIn(esperado, texto)
        self.assertEqual(copia, antes)
        copia[tabla]['indices'] = [{'name': 'secreto-ficticio', 'key': {campo: 1}}]
        self.assertEqual(ejecutor.diagnosticar_indices_previos(copia, esquema), [])

    def test_diagnostico_distingue_indice_ausente_unico_sparse_o_filtrado(self):
        tabla, campo = 'administracion_registrocosecha', 'jornada_cuadrilla_id'
        esquema = {tabla: {'indices': [{'key': [(campo, 1)], 'unique': False}]}}
        for opciones, motivo in (({'unique': True}, 'unicidad diferente'), ({'sparse': True}, 'sparse=True'),
                                 ({'partialFilterExpression': {'dato-privado-ficticio': 'valor-secreto'}}, 'filtro parcial presente')):
            with self.subTest(motivo=motivo):
                copia = {tabla: {'indices': [dict(name='nombre-secreto', key={campo: 1}, **opciones)]}}
                texto = '\n'.join(ejecutor.diagnosticar_indices_previos(copia, esquema))
                self.assertIn(motivo, texto)
                self.assertNotIn('secreto', texto)
                self.assertNotIn('dato-privado', texto)

    def test_rechazo_de_permisos_impide_toda_operacion(self):
        with patch.object(ejecutor, 'revisar_conexion', side_effect=ejecutor.ErrorEjecucion('Permisos rechazados')), \
                patch.object(ejecutor, 'ensayar_migracion') as migrar, \
                patch.object(ejecutor, 'comprobar_jefes_ensayo') as funcional:
            with self.assertRaises(ejecutor.ErrorEjecucion):
                ejecutor.ejecutar_solo_jefe(Mock(), 'host-ficticio', 'usuario-ficticio')
            migrar.assert_not_called()
            funcional.assert_not_called()

    def test_flujo_aplica_solo_0017_y_modo_de_revision_no_escribe(self):
        for lectura in (True, False):
            with self.subTest(lectura=lectura), \
                    patch('django.db.migrations.loader.MigrationLoader') as cargador, \
                    patch.object(ejecutor, 'revisar_conexion', return_value=Mock()) as permisos, \
                    patch.object(ejecutor, 'capturar_estado', side_effect=[Mock(), Mock(), Mock()]), \
                    patch.object(ejecutor, 'verificar_previo_0017') as previo, \
                    patch.object(ejecutor, 'ensayar_migracion') as migrar, \
                    patch.object(ejecutor, 'verificar_creacion_0017'), \
                    patch.object(ejecutor, 'comprobar_jefes_ensayo') as funcional, \
                    patch.object(ejecutor, 'verificar_conservacion_final') as conservar, \
                    patch.object(ejecutor, 'preparar_esquema') as preparar:
                cargador.return_value.graph.forwards_plan.return_value = [
                    ('administracion', nombre) for nombre in ejecutor.MIGRACIONES + (ejecutor.MIGRACION_HORA,) +
                    ejecutor.MIGRACIONES_QR_CUADRILLAS + (ejecutor.MIGRACION_TRAZA, ejecutor.MIGRACION_JEFE)]
                ejecutor.ejecutar_solo_jefe(Mock(), 'host-ficticio', 'usuario-ficticio', solo_lectura=lectura)
                cargador.assert_called_once_with(None)
                cargador.return_value.project_state.assert_called_once_with([('administracion', ejecutor.MIGRACION_TRAZA)])
                previo.assert_called_once()
                preparar.assert_not_called()
                self.assertEqual(permisos.call_count, 1 if lectura else 3)
                if lectura:
                    migrar.assert_not_called(); funcional.assert_not_called(); conservar.assert_not_called()
                else:
                    self.assertEqual(migrar.call_count, 1)
                    self.assertEqual(migrar.call_args.args[0], ejecutor.MIGRACION_JEFE)
                    funcional.assert_called_once()
                    self.assertEqual(conservar.call_args.kwargs, {'adicionales': (ejecutor.TABLA_JEFE,)})

    def test_fallo_intermedio_detiene_el_ensayo_sin_limpiezas(self):
        for fase in ('verificar_previo_0017', 'ensayar_migracion', 'verificar_creacion_0017'):
            with self.subTest(fase=fase), patch('django.db.migrations.loader.MigrationLoader') as cargador, \
                    patch.object(ejecutor, 'revisar_conexion', return_value=Mock()), \
                    patch.object(ejecutor, 'capturar_estado'), patch.object(ejecutor, 'verificar_previo_0017'), \
                    patch.object(ejecutor, 'ensayar_migracion'), patch.object(ejecutor, 'verificar_creacion_0017'), \
                    patch.object(ejecutor, fase, side_effect=ejecutor.ErrorEjecucion('Fallo ficticio')), \
                    patch.object(ejecutor, 'comprobar_jefes_ensayo') as funcional:
                cargador.return_value.graph.forwards_plan.return_value = [
                    ('administracion', nombre) for nombre in ejecutor.MIGRACIONES + (ejecutor.MIGRACION_HORA,) +
                    ejecutor.MIGRACIONES_QR_CUADRILLAS + (ejecutor.MIGRACION_TRAZA,)]
                with self.assertRaises(ejecutor.ErrorEjecucion):
                    ejecutor.ejecutar_solo_jefe(Mock(), 'host-ficticio', 'usuario-ficticio')
                funcional.assert_not_called()

    def test_indice_simulado_rechaza_dos_jefes_sin_alterar_asignaciones(self):
        import uuid
        base = BaseSimulada()
        tabla = ejecutor.TABLA_JEFE
        base.create_collection(tabla)
        base[tabla].create_index('cuadrilla_id', unique=True)
        clave = uuid.uuid4()
        base[tabla].insert_one({'cuadrilla_id': clave, 'jefe_id': 1})
        antes = ejecutor.capturar_estado(base)
        ejecutor.comprobar_jefe_unico(base, clave, 2)
        self.assertEqual(ejecutor.capturar_estado(base), antes)
        base[tabla].indices = base[tabla].indices[:1]
        with self.assertRaises(ejecutor.ErrorEjecucion):
            ejecutor.comprobar_jefe_unico(base, clave, 2)
        self.assertEqual(base[tabla].count_documents({}), 1)

    def test_funcional_admin_y_jefes_en_sqlite_sin_red(self):
        codigo = r'''
import asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
from unittest.mock import patch
from django.conf import settings
settings.configure(SECRET_KEY='solo-ficticia',USE_TZ=True,TIME_ZONE='America/Santiago',DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}},INSTALLED_APPS=['django.contrib.auth','django.contrib.contenttypes','administracion'])
import django
django.setup()
from django.db import connection
from django.apps import apps
import probar_migraciones_atlas as e
from administracion.models import AsignacionJefeCuadrilla,Cuadrilla,RegistroCosecha
with patch('socket.socket.connect',side_effect=AssertionError('Sin red')), patch('socket.getaddrinfo',side_effect=AssertionError('Sin DNS')):
    with connection.schema_editor() as editor:
        for modelo in apps.get_models(): editor.create_model(modelo)
    with patch.object(e,'comprobar_jefe_unico') as indice:
        e.comprobar_jefes_ensayo(None)
        indice.assert_called_once()
    assert AsignacionJefeCuadrilla.objects.count()==3
    assert Cuadrilla.objects.count()==3
    assert RegistroCosecha.objects.count()==1
    assert 'agrokodit.settings' not in __import__('sys').modules
    assert 'agrokodit.datos' not in __import__('sys').modules
'''
        self.ejecutar_local(codigo)

    def test_prevalidacion_real_del_grafo_y_conservacion_simulada(self):
        codigo = r'''
import asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
from unittest.mock import patch
from copy import deepcopy
from django.conf import settings
settings.configure(SECRET_KEY='solo-ficticia',USE_TZ=True,DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}},INSTALLED_APPS=['django.contrib.auth','django.contrib.contenttypes','administracion'])
import django
django.setup()
from django.db.migrations.loader import MigrationLoader
from djongo.base import DatabaseWrapper
import probar_migraciones_atlas as e
from tests_ejecutor_migraciones import BaseSimulada
with patch('socket.socket.connect',side_effect=AssertionError('Sin red')), patch('socket.getaddrinfo',side_effect=AssertionError('Sin DNS')):
    backend=DatabaseWrapper({'NAME':'solo_simulado','ENGINE':'djongo'},alias='solo_simulado')
    with patch.object(backend,'ensure_connection',side_effect=AssertionError('Sin conexión real')):
        loader=MigrationLoader(None)
        estado=loader.project_state([('administracion',e.MIGRACION_TRAZA)])
        esquema=e.describir_esquema(estado,backend)
        base=BaseSimulada()
        e.preparar_esquema(base,esquema)
        for n,nombre in enumerate(('ficticio_planillera','ficticio_cosechador'),1):
            campos=esquema['auth_user']['metadatos']['fields']
            fila={c:None for c in campos}
            fila.update(id=n,username=nombre)
            base['auth_user'].insert_one(fila)
        base['__schema__'].update_one({'name':'auth_user'},{'$set':{'auto.seq':2}})
        antes=e.capturar_estado(base)
        e.verificar_previo_0017(antes,estado,backend)
        assert e.capturar_estado(base)==antes
        # Reproducir la ruta real PyMongo de 0015: añade el campo, pero no su índice.
        from importlib import import_module
        from types import SimpleNamespace
        aportes=deepcopy(base)
        tabla='administracion_registrocosecha'
        campo='jornada_cuadrilla_id'
        esperado=next(i for i in esquema[tabla]['indices'] if i['key']==[(campo,1)])
        assert esperado['unique'] is False
        aportes[tabla].indices=[i for i in aportes[tabla].indices if list(i['key'].items())!=[(campo,1)]]
        next(d for d in aportes['__schema__'].documentos if d['name']==tabla)['fields'].pop(campo)
        indices_antes=deepcopy(aportes[tabla].indices)
        conexion=SimpleNamespace(vendor='djongo',connection=aportes,ensure_connection=lambda:None)
        previo14=loader.project_state([('administracion',e.MIGRACIONES_QR_CUADRILLAS[0])])
        import_module('administracion.migrations.0015_cuadrillas').preparar_aportes(previo14.apps,SimpleNamespace(connection=conexion))
        assert aportes[tabla].indices==indices_antes
        revision=e.capturar_estado(aportes)
        assert revision[tabla]['documentos']==antes[tabla]['documentos']
        try: e.verificar_previo_0017(revision,estado,backend)
        except e.ErrorEjecucion as error:
            assert tabla in str(error) and campo in str(error) and 'no único' in str(error) and 'ausente' in str(error)
        else: raise AssertionError('Se omitió la comprobación del índice esperado')
        assert e.capturar_estado(aportes)==revision
        assert e.planificar_indice_jornada(revision,estado,backend) is True
        assert e.capturar_estado(aportes)==revision
        otro_indice=deepcopy(revision)
        otro_indice['auth_user']['indices']=[]
        try: e.planificar_indice_jornada(otro_indice,estado,backend)
        except e.ErrorEjecucion: pass
        else: raise AssertionError('La reparación autorizada ignoró otro índice ausente')
        aportes[tabla].create_index(e.CLAVE_INDICE_JORNADA,name=e.NOMBRE_INDICE_JORNADA,unique=False,sparse=False)
        despues_indice=e.capturar_estado(aportes)
        e.verificar_solo_indice_jornada(revision,despues_indice,creado=True)
        e.verificar_previo_0017(despues_indice,estado,backend)
        assert e.planificar_indice_jornada(despues_indice,estado,backend) is False
        for caso in ('contador','historial','parcial','indice','campos','relacion','uuid','uuid_duplicado','ajena'):
            mal=deepcopy(antes)
            if caso=='contador':
                next(d for d in mal['__schema__']['documentos'] if d['name']=='auth_user')['auto']['seq']=0
            if caso=='historial': mal['django_migrations']={'documentos':[],'indices':[]}
            if caso=='parcial': mal[e.TABLA_JEFE]={'documentos':[],'indices':[]}
            if caso=='indice': mal['administracion_registrocosecha']['indices']=[]
            if caso=='campos': next(d for d in mal['__schema__']['documentos'] if d['name']=='administracion_trazabilidadcosecha')['fields']={}
            if caso in ('relacion','uuid','uuid_duplicado'):
                tabla='administracion_cuadrilla'
                fila={c:None for c in esquema[tabla]['metadatos']['fields']}
                fila.update(id='invalido' if caso=='uuid' else __import__('uuid').uuid4(),cuartel_id=99999 if caso=='relacion' else None)
                mal[tabla]['documentos'].append(dict(fila,_id='ficticio'))
                if caso=='uuid_duplicado': mal[tabla]['documentos'].append(dict(fila,id=fila['id'].hex,_id='otro-ficticio'))
            if caso=='ajena': mal['coleccion_ajena']={'documentos':[{'_id':'no-es-del-ensayo'}],'indices':[]}
            try: e.verificar_previo_0017(mal,estado,backend)
            except e.ErrorEjecucion: pass
            else: raise AssertionError('Se aceptó el caso '+caso)
        nuevo=loader.project_state([('administracion',e.MIGRACION_JEFE)])
        definicion=e.describir_esquema(nuevo,backend)[e.TABLA_JEFE]
        despues=deepcopy(antes)
        despues[e.TABLA_JEFE]={'documentos':[],'indices':[{'name':'_id_','key':{'_id':1},'unique':True}]+[dict(i,key=dict(i['key'])) for i in definicion['indices']]}
        despues['__schema__']['documentos'].append(dict(deepcopy(definicion['metadatos']),_id='metadata-jefe'))
        e.verificar_creacion_0017(antes,despues,nuevo,backend)
        for caso in ('usuario','contador','indice','traza','datos_nuevos'):
            mal=deepcopy(despues)
            if caso=='usuario': mal['auth_user']['documentos'][0]['username']='modificado'
            if caso=='contador': next(d for d in mal['__schema__']['documentos'] if d['name']=='auth_user')['auto']['seq']+=1
            if caso=='indice': mal['administracion_trabajador']['indices']=[]
            if caso=='traza': mal['administracion_trazabilidadcosecha']['documentos'].append({'_id':'traza-no-permitida'})
            if caso=='datos_nuevos': mal[e.TABLA_JEFE]['documentos'].append({'_id':'asignacion-inventada'})
            try: e.verificar_creacion_0017(antes,mal,nuevo,backend)
            except e.ErrorEjecucion: pass
            else: raise AssertionError('Se aceptó un cambio previo '+caso)
'''
        self.ejecutar_local(codigo)


class IndiceJornadaTests(unittest.TestCase):
    def setUp(self):
        self.contexto = ExitStack()
        self.addCleanup(self.contexto.close)
        for ruta in ('socket.socket.connect', 'socket.create_connection', 'socket.getaddrinfo'):
            self.contexto.enter_context(patch(ruta, side_effect=AssertionError('Sin red ni DNS')))
        self.contexto.enter_context(redirect_stdout(StringIO()))
        self.base = BaseSimulada()
        for tabla in (ejecutor.TABLA_INDICE_JORNADA, '__schema__', 'auth_user'):
            self.base.create_collection(tabla)
            self.base[tabla].insert_one({'dato_ficticio': tabla})
        self.antes = ejecutor.capturar_estado(self.base)

    def flujo(self, **opciones):
        with patch('django.db.migrations.loader.MigrationLoader'), \
                patch.object(ejecutor, 'revisar_conexion', return_value=self.base), \
                patch.object(ejecutor, 'verificar_previo_0017', **opciones), \
                patch.object(ejecutor, 'ensayar_migracion', side_effect=AssertionError('No migrar')), \
                patch.object(ejecutor, 'comprobar_jefes_ensayo', side_effect=AssertionError('No crear datos ficticios')):
            ejecutor.ejecutar_indice_jornada(Mock(), 'host-ficticio', 'usuario-ficticio')

    def test_crea_exclusivamente_el_indice_y_la_repeticion_no_escribe(self):
        tabla = ejecutor.TABLA_INDICE_JORNADA
        with patch.object(self.base[tabla], 'create_index', wraps=self.base[tabla].create_index) as crear:
            self.flujo()
            crear.assert_called_once_with(ejecutor.CLAVE_INDICE_JORNADA,
                name=ejecutor.NOMBRE_INDICE_JORNADA, unique=False, sparse=False)
            despues = ejecutor.capturar_estado(self.base)
            ejecutor.verificar_solo_indice_jornada(self.antes, despues, creado=True)
            self.flujo()
            self.assertEqual(crear.call_count, 1)
            self.assertEqual(ejecutor.capturar_estado(self.base), despues)

    def test_fallo_de_identidad_o_privilegios_impide_crear_el_indice(self):
        for validacion in (1, 2):
            respuestas = [self.base] * (validacion - 1) + [ejecutor.ErrorEjecucion('Permisos rechazados')]
            with self.subTest(validacion=validacion), patch('django.db.migrations.loader.MigrationLoader'), \
                    patch.object(ejecutor, 'revisar_conexion', side_effect=respuestas), \
                    patch.object(ejecutor, 'verificar_previo_0017'), \
                    patch.object(self.base[ejecutor.TABLA_INDICE_JORNADA], 'create_index') as crear:
                with self.assertRaises(ejecutor.ErrorEjecucion):
                    ejecutor.ejecutar_indice_jornada(Mock(), 'host-ficticio', 'usuario-ficticio')
                crear.assert_not_called()
        self.assertEqual(ejecutor.capturar_estado(self.base), self.antes)

    def test_fallo_de_creacion_detiene_el_flujo_y_no_intenta_reparaciones(self):
        with patch.object(self.base[ejecutor.TABLA_INDICE_JORNADA], 'create_index', side_effect=RuntimeError('Fallo ficticio')) as crear:
            with self.assertRaises(RuntimeError):
                self.flujo()
            self.assertEqual(crear.call_count, 1)
        self.assertEqual(ejecutor.capturar_estado(self.base), self.antes)

    def test_cli_impide_combinar_reparacion_y_migraciones(self):
        resultado = subprocess.run([sys.executable, '-B', str(Path(ejecutor.__file__)),
                                   '--crear-indice-jornada', '--solo-0017'], capture_output=True, text=True)
        self.assertEqual(resultado.returncode, 2)
        self.assertIn('not allowed with', resultado.stderr)

    def test_otras_diferencias_de_esquema_y_cambios_concurrentes_impiden_escribir(self):
        tabla = ejecutor.TABLA_INDICE_JORNADA
        with patch.object(self.base[tabla], 'create_index') as crear:
            with self.assertRaises(ejecutor.ErrorEjecucion):
                self.flujo(side_effect=ejecutor.ErrorEjecucion('Otro índice ausente'))
            crear.assert_not_called()
            modificado = deepcopy(self.antes)
            modificado['auth_user']['documentos'][0]['dato_ficticio'] = 'Cambio concurrente'
            with patch.object(ejecutor, 'capturar_estado', side_effect=[self.antes, modificado]):
                with self.assertRaises(ejecutor.ErrorEjecucion):
                    self.flujo()
            crear.assert_not_called()

    def test_no_reemplaza_indices_existentes_incompatibles_ni_nombres_ocupados(self):
        tabla = ejecutor.TABLA_INDICE_JORNADA
        for cambio in ({'unique': True}, {'sparse': True}, {'partialFilterExpression': {}}, {'nombre_ocupado': True}):
            with self.subTest(cambio=cambio):
                copia = deepcopy(self.antes)
                nombre_ocupado = cambio.get('nombre_ocupado')
                copia[tabla]['indices'].append(dict(
                    name=ejecutor.NOMBRE_INDICE_JORNADA if nombre_ocupado else 'indice_previo',
                    key={'otra_columna': 1} if nombre_ocupado else dict(ejecutor.CLAVE_INDICE_JORNADA),
                    **({} if nombre_ocupado else cambio)))
                original = deepcopy(copia)
                with self.assertRaises(ejecutor.ErrorEjecucion), patch.object(ejecutor, 'verificar_previo_0017') as validar:
                    ejecutor.planificar_indice_jornada(copia, Mock(), Mock())
                validar.assert_not_called()
                self.assertEqual(copia, original)

    def test_comparacion_rechaza_cualquier_cambio_no_autorizado(self):
        self.base[ejecutor.TABLA_INDICE_JORNADA].create_index(ejecutor.CLAVE_INDICE_JORNADA,
            name=ejecutor.NOMBRE_INDICE_JORNADA, unique=False, sparse=False)
        correcto = ejecutor.capturar_estado(self.base)
        for caso in ('documento', 'metadata', 'indice_anterior', 'otro_indice', 'coleccion', 'sin_indice'):
            with self.subTest(caso=caso):
                mal = deepcopy(correcto)
                if caso == 'documento': mal[ejecutor.TABLA_INDICE_JORNADA]['documentos'].clear()
                if caso == 'metadata': mal['__schema__']['documentos'][0]['dato_ficticio'] = 'Cambio no autorizado'
                if caso == 'indice_anterior': mal['auth_user']['indices'] = []
                if caso == 'otro_indice': mal['auth_user']['indices'].append({'name': 'extra', 'key': {'extra': 1}})
                if caso == 'coleccion': mal['coleccion_extra'] = {'documentos': [], 'indices': []}
                if caso == 'sin_indice': mal[ejecutor.TABLA_INDICE_JORNADA]['indices'] = self.antes[ejecutor.TABLA_INDICE_JORNADA]['indices']
                with self.assertRaises(ejecutor.ErrorEjecucion):
                    ejecutor.verificar_solo_indice_jornada(self.antes, mal, creado=True)


class Ensayo0018Tests(unittest.TestCase):
    """Proteger el modo nuevo sin red ni credenciales reales."""
    def setUp(self):
        self.contexto = ExitStack()
        self.addCleanup(self.contexto.close)
        for ruta in ('socket.socket.connect', 'socket.create_connection', 'socket.getaddrinfo'):
            self.contexto.enter_context(patch(ruta, side_effect=AssertionError('Sin red ni DNS')))
        self.contexto.enter_context(redirect_stdout(StringIO()))

    def local(self, codigo):
        resultado = subprocess.run([sys.executable, '-B', '-c', codigo], capture_output=True, text=True)
        self.assertEqual(resultado.returncode, 0, resultado.stderr[-4500:])

    def flujo(self, fallo=None, cambio=False):
        contexto = ExitStack()
        self.addCleanup(contexto.close)
        nombres = ('revisar_conexion', 'capturar_estado', 'verificar_previo_0018',
                   'ensayar_migracion', 'verificar_creacion_0018', 'comprobar_reportes_ensayo',
                   'verificar_conservacion_final', 'preparar_esquema')
        dobles = {n: contexto.enter_context(patch.object(ejecutor, n)) for n in nombres}
        base = Mock()
        dobles['revisar_conexion'].return_value = base
        dobles['capturar_estado'].side_effect = [{}, {'cambio': True} if cambio else {}, {}, {}]
        if fallo:
            dobles[fallo].side_effect = ejecutor.ErrorEjecucion('Fallo controlado')
        contexto.enter_context(patch.dict(os.environ, {}, clear=True))
        cargador = contexto.enter_context(patch('django.db.migrations.loader.MigrationLoader'))
        contexto.enter_context(patch('django.conf.settings', SimpleNamespace(DATABASES={'default': {}}, DATABASE_ROUTERS=[])))
        anteriores = ejecutor.MIGRACIONES + (ejecutor.MIGRACION_HORA,) + ejecutor.MIGRACIONES_QR_CUADRILLAS + (ejecutor.MIGRACION_TRAZA, ejecutor.MIGRACION_JEFE)
        cargador.return_value.graph.forwards_plan.return_value = [('administracion', n) for n in anteriores]
        conexion = Mock(alias='default', vendor='djongo')
        return dobles, cargador, conexion

    def test_solo_aplica_0018_sin_reconstruir_ni_inventar_historial(self):
        dobles, cargador, conexion = self.flujo()
        ejecutor.ejecutar_solo_reporte(conexion, 'host-ficticio', 'usuario-ficticio')
        cargador.assert_called_once_with(None)
        cargador.return_value.project_state.assert_called_once_with([('administracion', ejecutor.MIGRACION_JEFE)])
        self.assertEqual(dobles['revisar_conexion'].call_count, 3)
        self.assertEqual(dobles['ensayar_migracion'].call_count, 1)
        self.assertEqual(dobles['ensayar_migracion'].call_args.args[0], ejecutor.MIGRACION_REPORTE)
        dobles['comprobar_reportes_ensayo'].assert_called_once()
        dobles['preparar_esquema'].assert_not_called()
        self.assertEqual(dobles['verificar_conservacion_final'].call_args.kwargs,
                         {'adicionales': (ejecutor.TABLA_REPORTE,)})

    def test_fallos_detienen_el_flujo_sin_reintentos_ni_limpiezas(self):
        for fase in ('revisar_conexion', 'verificar_previo_0018', 'ensayar_migracion', 'verificar_creacion_0018'):
            with self.subTest(fase=fase):
                dobles, _, conexion = self.flujo(fallo=fase)
                with self.assertRaises(ejecutor.ErrorEjecucion):
                    ejecutor.ejecutar_solo_reporte(conexion, 'host-ficticio', 'usuario-ficticio')
                dobles['comprobar_reportes_ensayo'].assert_not_called()
                dobles['preparar_esquema'].assert_not_called()
                self.assertLessEqual(dobles['ensayar_migracion'].call_count, 1)
                if fase in ('revisar_conexion', 'verificar_previo_0018'):
                    dobles['ensayar_migracion'].assert_not_called()

    def test_un_cambio_concurrente_impide_la_primera_escritura(self):
        dobles, _, conexion = self.flujo(cambio=True)
        with self.assertRaises(ejecutor.ErrorEjecucion):
            ejecutor.ejecutar_solo_reporte(conexion, 'host-ficticio', 'usuario-ficticio')
        dobles['ensayar_migracion'].assert_not_called()
        dobles['comprobar_reportes_ensayo'].assert_not_called()

    def test_revalidacion_rechazada_no_crea_ficticios(self):
        dobles, _, conexion = self.flujo()
        base = Mock()
        dobles['revisar_conexion'].side_effect = [base, base, ejecutor.ErrorEjecucion('Permisos cambiaron')]
        with self.assertRaises(ejecutor.ErrorEjecucion):
            ejecutor.ejecutar_solo_reporte(conexion, 'host-ficticio', 'usuario-ficticio')
        dobles['ensayar_migracion'].assert_called_once()
        dobles['comprobar_reportes_ensayo'].assert_not_called()

    def test_destino_adicional_o_router_detiene_antes_de_escribir(self):
        for caso in ('variable', 'alias', 'motor', 'router', 'otra_conexion'):
            with self.subTest(caso=caso):
                dobles, _, conexion = self.flujo()
                if caso == 'alias': conexion.alias = 'otra'
                if caso == 'motor': conexion.vendor = 'sqlite'
                configuracion = SimpleNamespace(DATABASES={'default': {}}, DATABASE_ROUTERS=[])
                if caso == 'router': configuracion.DATABASE_ROUTERS = ['ruta-no-autorizada']
                if caso == 'otra_conexion': configuracion.DATABASES['otra'] = {}
                variables = {'AGROKODIT_ENSAYO_DB': 'agrokodit_db'} if caso == 'variable' else {}
                with patch.dict(os.environ, variables), patch('django.conf.settings', configuracion), self.assertRaises(ejecutor.ErrorEjecucion):
                    ejecutor.ejecutar_solo_reporte(conexion, 'host-ficticio', 'usuario-ficticio')
                dobles['ensayar_migracion'].assert_not_called()
                dobles['comprobar_reportes_ensayo'].assert_not_called()

    def test_variables_faltantes_impiden_configurar_y_conectar(self):
        variables = {'AGROKODIT_ENSAYO_HOST': 'cluster0.ficticio.mongodb.net',
                     'AGROKODIT_ENSAYO_USER': 'ensayo_exclusivo', 'AGROKODIT_ENSAYO_PASSWORD': 'clave-ficticia'}
        for faltante in variables:
            with self.subTest(faltante=faltante), patch.dict(os.environ, {k: v for k, v in variables.items() if k != faltante}, clear=True), \
                    patch.object(sys, 'argv', ['probar_migraciones_atlas.py', '--solo-0018']), \
                    patch.object(ejecutor, 'revisar_entorno'), patch.object(ejecutor, 'preparar_configuracion_django') as configurar, \
                    patch.object(ejecutor, 'ejecutar_solo_reporte') as conectar:
                with self.assertRaises(ejecutor.ErrorEjecucion) as error:
                    ejecutor.main()
                self.assertNotIn('clave-ficticia', str(error.exception))
                configurar.assert_not_called(); conectar.assert_not_called()

    def test_identidad_destino_y_privilegios_incorrectos_no_llegan_a_migrar(self):
        usuario, host = 'ensayo_exclusivo', 'cluster0.ficticio.mongodb.net'
        destino = ejecutor.preparar_configuracion_django(host, usuario, 'clave-ficticia')['DATABASES']['default']
        autorizado = {'authenticatedUsers': [{'user': usuario, 'db': 'admin'}],
            'authenticatedUserRoles': [{'role': 'readWrite', 'db': ejecutor.BASE}],
            'authenticatedUserPrivileges': [{'resource': {'db': ejecutor.BASE, 'collection': ''},
                'actions': ['find', 'insert', 'update', 'createCollection', 'createIndex', 'listCollections', 'listIndexes']}]}
        for caso in ('produccion', 'otra_base', 'base_fisica', 'usuario', 'rol_global', 'otro_rol',
                     'privilegio_produccion', 'privilegio_global', 'privilegio_cluster', 'sin_privilegios', 'sin_identidad'):
            with self.subTest(caso=caso):
                opciones, permisos = deepcopy(destino), deepcopy(autorizado)
                conexion = Mock(settings_dict=opciones)
                conexion.connection = SimpleNamespace(name=ejecutor.BASE)
                if caso == 'produccion': opciones['NAME'] = 'agrokodit_db'
                if caso == 'otra_base': opciones['NAME'] = 'agrokodit_pruebas'
                if caso == 'base_fisica': conexion.connection.name = 'agrokodit_db'
                if caso == 'usuario': permisos['authenticatedUsers'][0]['user'] = 'identidad-no-autorizada'
                if caso == 'rol_global': permisos['authenticatedUserRoles'] = [{'role': 'atlasAdmin', 'db': 'admin'}]
                if caso == 'otro_rol': permisos['authenticatedUserRoles'].append({'role': 'read', 'db': 'agrokodit_db'})
                recurso = permisos['authenticatedUserPrivileges'][0]['resource']
                if caso == 'privilegio_produccion': recurso['db'] = 'agrokodit_db'
                if caso == 'privilegio_global': recurso['db'] = ''
                if caso == 'privilegio_cluster': permisos['authenticatedUserPrivileges'][0]['resource'] = {'cluster': True}
                if caso == 'sin_privilegios': permisos['authenticatedUserPrivileges'] = []
                if caso == 'sin_identidad': permisos = {}
                conexion.client_connection.admin.command.return_value = {'authInfo': permisos}
                salida = StringIO()
                with redirect_stdout(salida), patch.object(ejecutor, 'ensayar_migracion') as migrar, \
                        patch.object(ejecutor, 'comprobar_reportes_ensayo') as ficticios, \
                        patch.object(ejecutor, 'capturar_estado') as documentos, self.assertRaises(ejecutor.ErrorEjecucion) as error:
                    ejecutor.ejecutar_solo_reporte(conexion, host, usuario)
                migrar.assert_not_called(); ficticios.assert_not_called(); documentos.assert_not_called()
                for secreto in ('clave-ficticia', usuario, host, 'mongodb+srv://'):
                    self.assertNotIn(secreto, salida.getvalue() + ejecutor.informar_error(error.exception))

    def test_no_puede_combinarse_con_otros_modos(self):
        for otro in ('--ejecutar', '--solo-0017', '--crear-indice-jornada', '--verificar-conexion'):
            with self.subTest(otro=otro), patch.object(sys, 'argv', ['probar_migraciones_atlas.py', '--solo-0018', otro]), \
                    patch.object(ejecutor, 'revisar_entorno') as entorno, patch('sys.stderr', StringIO()):
                with self.assertRaises(SystemExit) as error:
                    ejecutor.main()
                self.assertEqual(error.exception.code, 2)
                entorno.assert_not_called()

    def test_indice_unico_rechaza_reporte_repetido_sin_cambiarlo(self):
        import uuid
        base = BaseSimulada()
        base.create_collection(ejecutor.TABLA_REPORTE)
        tabla = base[ejecutor.TABLA_REPORTE]
        tabla.create_index('jornada_id', unique=True, sparse=False)
        clave = uuid.uuid4()
        tabla.insert_one({'jornada_id': clave, 'instantanea': 'ficticia', 'huella': 'original'})
        antes = ejecutor.capturar_estado(base)
        ejecutor.comprobar_reporte_unico(base, clave)
        self.assertEqual(ejecutor.capturar_estado(base), antes)
        for cambio in ({'unique': False}, {'sparse': True}, {'partialFilterExpression': {'estado': 'CONFIRMADO'}}):
            with self.subTest(cambio=cambio):
                tabla.indices[-1].update(cambio)
                with patch.object(tabla, 'insert_one') as escribir, self.assertRaises(ejecutor.ErrorEjecucion):
                    ejecutor.comprobar_reporte_unico(base, clave)
                escribir.assert_not_called()
                tabla.indices = deepcopy(antes[ejecutor.TABLA_REPORTE]['indices'])

    def test_esquema_0017_y_sql_djongo_reales_con_mongo_simulado(self):
        self.local(r'''
import asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
from unittest.mock import patch
from copy import deepcopy
from django.conf import settings
settings.configure(SECRET_KEY='solo-ficticia',USE_TZ=True,DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}},INSTALLED_APPS=['django.contrib.auth','django.contrib.contenttypes','administracion'])
import django
django.setup()
from django.db.migrations.loader import MigrationLoader
from djongo.base import DatabaseWrapper
import probar_migraciones_atlas as e
from tests_ejecutor_migraciones import BaseSimulada
with patch('socket.socket.connect',side_effect=AssertionError('Sin red')), patch('socket.getaddrinfo',side_effect=AssertionError('Sin DNS')):
    backend=DatabaseWrapper({'NAME':'solo_simulado','ENGINE':'djongo'},alias='solo_simulado')
    with patch.object(backend,'ensure_connection',side_effect=AssertionError('Sin conexion real')):
        loader=MigrationLoader(None)
        estado=loader.project_state([('administracion',e.MIGRACION_JEFE)])
        esquema=e.describir_esquema(estado,backend)
        base=BaseSimulada()
        e.preparar_esquema(base,esquema)
        for n,nombre in enumerate(('ficticio_planillera','ficticio_cosechador'),1):
            fila={c:None for c in esquema['auth_user']['metadatos']['fields']}
            fila.update(id=n,username=nombre)
            base['auth_user'].insert_one(fila)
        base['__schema__'].update_one({'name':'auth_user'},{'$set':{'auto.seq':2}})
        antes=e.capturar_estado(base)
        e.verificar_previo_0018(antes,estado,backend)
        assert e.capturar_estado(base)==antes
        for caso in ('indice','contador','historial','parcial','metadata_parcial','relacion','ajena','uuid','duplicado'):
            mal=deepcopy(antes)
            if caso=='indice': mal['administracion_registrocosecha']['indices']=[]
            if caso=='contador': next(d for d in mal['__schema__']['documentos'] if d['name']=='auth_user')['auto']['seq']=0
            if caso=='historial': mal['django_migrations']={'documentos':[],'indices':[]}
            if caso=='parcial': mal[e.TABLA_REPORTE]={'documentos':[],'indices':[]}
            if caso=='metadata_parcial': mal['__schema__']['documentos'].append({'name':e.TABLA_REPORTE})
            if caso=='ajena': mal['otra']={'documentos':[{'_id':1}],'indices':[]}
            if caso in ('relacion','uuid','duplicado'):
                tabla='administracion_cuadrilla'
                fila={c:None for c in esquema[tabla]['metadatos']['fields']}
                fila.update(id='invalido' if caso=='uuid' else __import__('uuid').uuid4(),cuartel_id=999 if caso=='relacion' else None,_id='ficticio')
                mal[tabla]['documentos'].append(fila)
                if caso=='duplicado': mal[tabla]['documentos'].append(dict(fila,id=fila['id'].hex,_id='otro'))
            try: e.verificar_previo_0018(mal,estado,backend)
            except e.ErrorEjecucion: pass
            else: raise AssertionError('Se acepto '+caso)
        nuevo=loader.project_state([('administracion',e.MIGRACION_REPORTE)])
        definicion=e.describir_esquema(nuevo,backend)[e.TABLA_REPORTE]
        despues=deepcopy(antes)
        despues[e.TABLA_REPORTE]={'documentos':[],'indices':[{'name':'_id_','key':{'_id':1},'unique':True}]+[dict(i,key=dict(i['key'])) for i in definicion['indices']]}
        despues['__schema__']['documentos'].append(dict(deepcopy(definicion['metadatos']),_id='metadata-reporte'))
        e.verificar_creacion_0018(antes,despues,nuevo,backend)
        for caso in ('usuario','contador','indice','trazabilidad','sin_indice','documento_nuevo'):
            mal=deepcopy(despues)
            if caso=='usuario': mal['auth_user']['documentos'][0]['username']='cambio'
            if caso=='contador': next(d for d in mal['__schema__']['documentos'] if d['name']=='auth_user')['auto']['seq']+=1
            if caso=='indice': mal['administracion_trabajador']['indices']=[]
            if caso=='trazabilidad': mal['administracion_trazabilidadcosecha']['documentos'].append({'_id':1})
            if caso=='sin_indice': mal[e.TABLA_REPORTE]['indices']=[]
            if caso=='documento_nuevo': mal[e.TABLA_REPORTE]['documentos'].append({'_id':1})
            try: e.verificar_creacion_0018(antes,mal,nuevo,backend)
            except e.ErrorEjecucion: pass
            else: raise AssertionError('Se acepto '+caso)
''')

    def test_cierre_pdf_permisos_y_reintentos_locales_sin_red(self):
        self.local(r'''
import asyncio
asyncio.set_event_loop(asyncio.new_event_loop())
from unittest.mock import patch
from django.conf import settings
settings.configure(SECRET_KEY='solo-ficticia',USE_TZ=True,TIME_ZONE='America/Santiago',DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}},INSTALLED_APPS=['django.contrib.auth','django.contrib.contenttypes','administracion'])
import django
django.setup()
from django.db import connection
from django.apps import apps
import probar_migraciones_atlas as e
from administracion.models import ReporteJornada,RegistroCosecha,BinCuadrilla
with patch('socket.socket.connect',side_effect=AssertionError('Sin red')), patch('socket.getaddrinfo',side_effect=AssertionError('Sin DNS')):
    with connection.schema_editor() as editor:
        for modelo in apps.get_models(): editor.create_model(modelo)
    with patch.object(e,'comprobar_reporte_unico') as indice:
        e.comprobar_reportes_ensayo(None)
        indice.assert_called_once()
    assert ReporteJornada.objects.count()==1
    assert RegistroCosecha.objects.count()==3
    assert BinCuadrilla.objects.count()==1
    assert not getattr(settings,'COSECHA_REPORTES_ACTIVOS',False)
    assert not {'agrokodit.settings','agrokodit.datos','agrokodit.settings_pruebas'} & set(__import__('sys').modules)
''')


class Revision0018Tests(unittest.TestCase):
    """Revisión independiente: solo lecturas, diagnóstico seguro y ningún ensayo implícito."""
    def setUp(self):
        self.contexto = ExitStack()
        self.addCleanup(self.contexto.close)
        self.salida = StringIO()
        self.contexto.enter_context(redirect_stdout(self.salida))
        for ruta in ('socket.socket.connect', 'socket.create_connection', 'socket.getaddrinfo', 'pymongo.MongoClient'):
            self.contexto.enter_context(patch(ruta, side_effect=AssertionError('Sin red ni Atlas')))
        self.escrituras = {}
        for nombre in ('ensayar_migracion', 'preparar_esquema', 'comprobar_reportes_ensayo',
                       'ejecutar_solo_reporte', 'ejecutar', 'ejecutar_indice_jornada'):
            self.escrituras[nombre] = self.contexto.enter_context(patch.object(
                ejecutor, nombre, side_effect=AssertionError('La revisión no puede escribir')))
        self.variables = {'AGROKODIT_ENSAYO_HOST': 'cluster0.ficticio.mongodb.net',
                          'AGROKODIT_ENSAYO_USER': 'ensayo_exclusivo',
                          'AGROKODIT_ENSAYO_PASSWORD': 'secreto-no-publicar', 'DJANGO_SETTINGS_MODULE': '',
                          'AGROKODIT_ENSAYO_DB': ejecutor.BASE}
        self.contexto.enter_context(patch.dict(os.environ, self.variables))

    def flujo(self):
        self.contexto.enter_context(patch.object(ejecutor, 'revisar_entorno'))
        configuracion = SimpleNamespace(configured=False, configure=Mock(), DATABASES={'default': {}}, DATABASE_ROUTERS=[])
        self.contexto.enter_context(patch('django.conf.settings', configuracion))
        self.contexto.enter_context(patch('django.setup'))
        conexiones = self.contexto.enter_context(patch('django.db.connections'))
        destino = ejecutor.preparar_configuracion_django(
            self.variables['AGROKODIT_ENSAYO_HOST'], self.variables['AGROKODIT_ENSAYO_USER'],
            self.variables['AGROKODIT_ENSAYO_PASSWORD'])['DATABASES']['default']
        conexion = Mock(settings_dict=destino, alias='default', vendor='djongo')
        conexion.connection = SimpleNamespace(name=ejecutor.BASE)
        permisos = {'authenticatedUsers': [{'user': self.variables['AGROKODIT_ENSAYO_USER'], 'db': 'admin'}],
                    'authenticatedUserRoles': [{'role': 'readWrite', 'db': ejecutor.BASE}],
                    'authenticatedUserPrivileges': [{'resource': {'db': ejecutor.BASE, 'collection': ''},
                        'actions': ['find', 'insert', 'update', 'createCollection', 'createIndex', 'listCollections', 'listIndexes']}]}
        conexion.client_connection.admin.command.return_value = {'authInfo': permisos}
        conexiones.__getitem__.return_value = conexion
        cargador = self.contexto.enter_context(patch('django.db.migrations.loader.MigrationLoader'))
        anteriores = ejecutor.MIGRACIONES + (ejecutor.MIGRACION_HORA,) + ejecutor.MIGRACIONES_QR_CUADRILLAS + (ejecutor.MIGRACION_TRAZA, ejecutor.MIGRACION_JEFE)
        cargador.return_value.graph.forwards_plan.return_value = [('administracion', n) for n in anteriores]
        capturar = self.contexto.enter_context(patch.object(ejecutor, 'capturar_estado', return_value={}))
        validar = self.contexto.enter_context(patch.object(ejecutor, 'verificar_previo_0018'))
        return configuracion, conexiones, conexion, cargador, capturar, validar, permisos

    def comprobar_sin_escrituras(self):
        for escritura in self.escrituras.values():
            escritura.assert_not_called()

    def test_listo_revisa_dos_veces_sin_aplicar_ni_activar(self):
        configuracion, conexiones, conexion, cargador, capturar, validar, _ = self.flujo()
        with patch.object(sys, 'argv', ['probar_migraciones_atlas.py', '--revisar-0018']):
            self.assertEqual(ejecutor.main(), 0)
        self.assertIn('LISTO PARA ENSAYO:', self.salida.getvalue())
        self.assertIn('Pendiente de ensayo autorizado', self.salida.getvalue())
        cargador.assert_called_once_with(None)
        cargador.return_value.project_state.assert_called_once_with([('administracion', ejecutor.MIGRACION_JEFE)])
        self.assertEqual(capturar.call_count, 2)
        self.assertEqual(conexion.client_connection.admin.command.call_count, 2)
        conexion.client_connection.admin.command.assert_called_with('connectionStatus', showPrivileges=True)
        self.assertTrue(validar.call_args.kwargs['detallado'])
        self.assertNotIn('COSECHA_REPORTES_ACTIVOS', configuracion.configure.call_args.kwargs)
        conexiones.close_all.assert_called_once()
        self.comprobar_sin_escrituras()

    def test_conflicto_comprobado_informa_no_listo_sin_reparar(self):
        _, conexiones, _, cargador, _, validar, _ = self.flujo()
        for motivo in ('Ya existe la colección de 0018, completa o parcial.',
                       'Falta un índice previo completo: administracion_registrocosecha (jornada_cuadrilla_id:1).',
                       'Hay relaciones anteriores sin destino.'):
            with self.subTest(motivo=motivo):
                self.salida.seek(0); self.salida.truncate()
                validar.side_effect = ejecutor.ErrorEjecucion(motivo)
                self.assertEqual(ejecutor.revisar_reporte_0018(), 1)
                self.assertIn('NO LISTO: ' + motivo, self.salida.getvalue())
                self.assertNotIn('LISTO PARA ENSAYO:', self.salida.getvalue())
        validar.side_effect = None
        cargador.return_value.graph.forwards_plan.return_value = []
        self.assertEqual(ejecutor.revisar_reporte_0018(), 1)
        self.assertIn('dependencias locales', self.salida.getvalue())
        self.assertEqual(conexiones.close_all.call_count, 4)
        self.comprobar_sin_escrituras()

    def test_variables_ausentes_no_configuran_ni_conectan(self):
        configuracion, conexiones, conexion, _, capturar, validar, _ = self.flujo()
        for clave in ('HOST', 'USER', 'PASSWORD'):
            with self.subTest(clave=clave), patch.dict(os.environ, {'AGROKODIT_ENSAYO_' + clave: ''}):
                self.assertEqual(ejecutor.revisar_reporte_0018(), 2)
        self.assertIn('NO SE PUDO VERIFICAR:', self.salida.getvalue())
        self.assertNotIn('secreto-no-publicar', self.salida.getvalue())
        configuracion.configure.assert_not_called()
        conexiones.__getitem__.assert_not_called()
        conexion.ensure_connection.assert_not_called()
        capturar.assert_not_called(); validar.assert_not_called()
        self.comprobar_sin_escrituras()

    def test_destino_identidad_y_privilegios_rechazados_antes_de_leer_documentos(self):
        _, _, conexion, _, capturar, validar, permisos = self.flujo()
        destino = deepcopy(conexion.settings_dict)
        for caso in ('produccion', 'otra_base', 'base_fisica', 'usuario', 'rol_global', 'otro_rol',
                     'privilegio_produccion', 'privilegio_global', 'privilegio_cluster', 'sin_privilegios', 'sin_identidad'):
            with self.subTest(caso=caso):
                opciones, estado = deepcopy(destino), deepcopy(permisos)
                conexion.settings_dict = opciones
                conexion.connection = SimpleNamespace(name=ejecutor.BASE)
                if caso == 'produccion': opciones['NAME'] = 'agrokodit_db'
                if caso == 'otra_base': opciones['NAME'] = 'agrokodit_pruebas'
                if caso == 'base_fisica': conexion.connection.name = 'agrokodit_db'
                if caso == 'usuario': estado['authenticatedUsers'][0]['user'] = 'identidad-no-publicar'
                if caso == 'rol_global': estado['authenticatedUserRoles'] = [{'role': 'atlasAdmin', 'db': 'admin'}]
                if caso == 'otro_rol': estado['authenticatedUserRoles'].append({'role': 'read', 'db': 'agrokodit_db'})
                if caso == 'privilegio_produccion': estado['authenticatedUserPrivileges'][0]['resource']['db'] = 'agrokodit_db'
                if caso == 'privilegio_global': estado['authenticatedUserPrivileges'][0]['resource']['db'] = ''
                if caso == 'privilegio_cluster': estado['authenticatedUserPrivileges'][0]['resource'] = {'cluster': True}
                if caso == 'sin_privilegios': estado['authenticatedUserPrivileges'] = []
                if caso == 'sin_identidad': estado = {}
                conexion.client_connection.admin.command.return_value = {'authInfo': estado}
                self.assertEqual(ejecutor.revisar_reporte_0018(), 2)
        capturar.assert_not_called(); validar.assert_not_called()
        for secreto in ('identidad-no-publicar', 'secreto-no-publicar', 'mongodb+srv://'):
            self.assertNotIn(secreto, self.salida.getvalue())
        self.comprobar_sin_escrituras()

    def test_otro_alias_motor_router_o_variable_no_permiten_revision(self):
        configuracion, _, conexion, _, capturar, validar, _ = self.flujo()
        for caso in ('alias', 'motor', 'router', 'otra_conexion', 'variable'):
            with self.subTest(caso=caso):
                conexion.alias, conexion.vendor = 'default', 'djongo'
                configuracion.DATABASES, configuracion.DATABASE_ROUTERS = {'default': {}}, []
                if caso == 'alias': conexion.alias = 'otra'
                if caso == 'motor': conexion.vendor = 'sqlite'
                if caso == 'router': configuracion.DATABASE_ROUTERS = ['no-autorizada']
                if caso == 'otra_conexion': configuracion.DATABASES['otra'] = {}
                with patch.dict(os.environ, {'AGROKODIT_ENSAYO_DB': 'agrokodit_db' if caso == 'variable' else ejecutor.BASE}):
                    self.assertEqual(ejecutor.revisar_reporte_0018(), 2)
        capturar.assert_not_called(); validar.assert_not_called()
        self.comprobar_sin_escrituras()

    def test_cambios_de_datos_o_permisos_no_muestran_listo(self):
        _, _, conexion, _, capturar, _, permisos = self.flujo()
        capturar.side_effect = [{}, {'cambio': True}]
        self.assertEqual(ejecutor.revisar_reporte_0018(), 2)
        self.assertIn('cambió durante las lecturas', self.salida.getvalue())
        capturar.side_effect = None
        conexion.client_connection.admin.command.side_effect = [{'authInfo': permisos}, {'authInfo': {}}]
        self.assertEqual(ejecutor.revisar_reporte_0018(), 2)
        self.assertNotIn('LISTO PARA ENSAYO:', self.salida.getvalue())
        self.comprobar_sin_escrituras()

    def test_fallos_de_red_formato_y_cierre_no_revelan_mensajes_sensibles(self):
        _, conexiones, _, _, capturar, _, _ = self.flujo()
        from pymongo.errors import OperationFailure, ServerSelectionTimeoutError
        for fallo in (ServerSelectionTimeoutError('mongodb+srv://secreto-no-publicar'),
                      OperationFailure('secreto-no-publicar', 13), KeyError('documento-no-publicar')):
            with self.subTest(fallo=type(fallo).__name__):
                capturar.side_effect = fallo
                self.assertEqual(ejecutor.revisar_reporte_0018(), 2)
        capturar.side_effect = None
        conexiones.close_all.side_effect = RuntimeError('secreto-no-publicar')
        self.assertEqual(ejecutor.revisar_reporte_0018(), 2)
        self.assertNotIn('LISTO PARA ENSAYO:', self.salida.getvalue())
        for secreto in ('secreto-no-publicar', 'documento-no-publicar', 'mongodb+srv://'):
            self.assertNotIn(secreto, self.salida.getvalue())
        self.comprobar_sin_escrituras()

    def test_cli_impide_combinar_revision_con_cualquier_otro_modo(self):
        modos = ('--ejecutar', '--verificar-conexion', '--solo-servicio', '--solo-0013', '--solo-0014-0015',
                 '--solo-0016', '--revisar-0017', '--solo-0017', '--solo-0018', '--crear-indice-jornada')
        for modo in modos:
            with self.subTest(modo=modo), patch.object(sys, 'argv', ['probar_migraciones_atlas.py', '--revisar-0018', modo]), \
                    patch.object(ejecutor, 'revisar_reporte_0018') as revisar, patch('sys.stderr', StringIO()):
                with self.assertRaises(SystemExit) as error:
                    ejecutor.main()
                self.assertEqual(error.exception.code, 2)
                revisar.assert_not_called()
        self.comprobar_sin_escrituras()

    def test_cli_real_sin_variables_sale_dos_sin_conectar(self):
        entorno = dict(os.environ, AGROKODIT_ENSAYO_HOST='', AGROKODIT_ENSAYO_USER='', AGROKODIT_ENSAYO_PASSWORD='')
        resultado = subprocess.run([sys.executable, '-B', '-c', r'''
import runpy,sys
from unittest.mock import patch
sys.argv=['probar_migraciones_atlas.py','--revisar-0018']
with patch('socket.socket.connect',side_effect=AssertionError('Sin red')), patch('socket.getaddrinfo',side_effect=AssertionError('Sin DNS')), patch('pymongo.MongoClient',side_effect=AssertionError('Sin Mongo')):
    runpy.run_path('probar_migraciones_atlas.py',run_name='__main__')
'''], capture_output=True, text=True, env=entorno)
        self.assertEqual(resultado.returncode, 2, resultado.stderr)
        self.assertIn('NO SE PUDO VERIFICAR:', resultado.stdout)
        self.assertIn('Faltan variables', resultado.stdout)

    def test_validador_real_y_sql_djongo_con_base_de_solo_lectura_simulada(self):
        codigo = r'''
import asyncio,importlib.abc,sys
asyncio.set_event_loop(asyncio.new_event_loop())
from copy import deepcopy
from unittest.mock import patch
class BloquearConfiguracion(importlib.abc.MetaPathFinder):
    def find_spec(self,fullname,path=None,target=None):
        if fullname in {'agrokodit.settings','agrokodit.datos','agrokodit.settings_pruebas'}:
            raise AssertionError('Configuracion principal prohibida')
sys.meta_path.insert(0,BloquearConfiguracion())
from django.conf import settings
settings.configure(SECRET_KEY='solo-ficticia',USE_TZ=True,DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}},INSTALLED_APPS=['django.contrib.auth','django.contrib.contenttypes','administracion'])
import django
django.setup()
from django.db.migrations.loader import MigrationLoader
from djongo.base import DatabaseWrapper
import probar_migraciones_atlas as e
from tests_ejecutor_migraciones import BaseSimulada
class ColeccionLectura:
    def __init__(self,datos): self.datos=datos
    def find(self,filtro): return iter(deepcopy(self.datos['documentos']))
    def list_indexes(self): return iter(deepcopy(self.datos['indices']))
    def __getattr__(self,nombre): raise AssertionError('Operacion no permitida: '+nombre)
class BaseLectura:
    def __init__(self,datos): self.datos=datos
    def list_collection_names(self): return list(self.datos)
    def __getitem__(self,nombre): return ColeccionLectura(self.datos[nombre])
    def __getattr__(self,nombre): raise AssertionError('Operacion no permitida: '+nombre)
with patch('socket.socket.connect',side_effect=AssertionError('Sin red')), patch('socket.getaddrinfo',side_effect=AssertionError('Sin DNS')), patch('pymongo.MongoClient',side_effect=AssertionError('Sin Mongo')):
    backend=DatabaseWrapper({'NAME':e.BASE,'ENGINE':'djongo'},alias='default')
    with patch.object(backend,'ensure_connection',side_effect=AssertionError('Sin conexion real')):
        estado=MigrationLoader(None).project_state([('administracion',e.MIGRACION_JEFE)])
        esquema=e.describir_esquema(estado,backend)
        simulado=BaseSimulada()
        e.preparar_esquema(simulado,esquema)
        for n,nombre in enumerate(('ficticio_planillera','ficticio_cosechador'),1):
            fila={c:None for c in esquema['auth_user']['metadatos']['fields']}
            fila.update(id=n,username=nombre)
            simulado['auth_user'].insert_one(fila)
        simulado['__schema__'].update_one({'name':'auth_user'},{'$set':{'auto.seq':2}})
        original=e.capturar_estado(simulado)
        for caso in ('listo','indice','contador','historial','parcial','metadata_parcial','relacion','uuid','duplicado','campo','coleccion','ajena','identidades'):
            copia=deepcopy(original)
            if caso=='indice': copia['administracion_registrocosecha']['indices']=[]
            if caso=='contador': next(d for d in copia['__schema__']['documentos'] if d['name']=='auth_user')['auto']['seq']=0
            if caso=='historial': copia['django_migrations']={'documentos':[],'indices':[]}
            if caso=='parcial': copia[e.TABLA_REPORTE]={'documentos':[],'indices':[]}
            if caso=='metadata_parcial': copia['__schema__']['documentos'].append({'name':e.TABLA_REPORTE})
            if caso=='campo': copia['auth_user']['documentos'][0].pop('email')
            if caso=='coleccion': copia.pop('administracion_trazabilidadcosecha')
            if caso=='ajena': copia['coleccion-no-publicar']={'documentos':[{'_id':1,'nombre':'persona-no-publicar'}],'indices':[]}
            if caso=='identidades': copia['auth_user']['documentos'][0]['username']='usuario-no-publicar'
            if caso in ('relacion','uuid','duplicado'):
                tabla='administracion_cuadrilla'
                fila={c:None for c in esquema[tabla]['metadatos']['fields']}
                fila.update(id='valor-no-publicar' if caso=='uuid' else __import__('uuid').uuid4(),cuartel_id=999 if caso=='relacion' else None,_id='ficticio')
                copia[tabla]['documentos'].append(fila)
                if caso=='duplicado': copia[tabla]['documentos'].append(dict(fila,id=fila['id'].hex,_id='otro'))
            foto=deepcopy(copia)
            base=BaseLectura(copia)
            with patch.object(e,'revisar_conexion',return_value=base), patch.object(e,'ensayar_migracion',side_effect=AssertionError('Sin migraciones')), patch.object(e,'comprobar_reportes_ensayo',side_effect=AssertionError('Sin cierres')):
                try: e.comprobar_revision_0018(backend,'host-ficticio','usuario-ficticio')
                except e.Revision0018NoLista as error:
                    assert caso!='listo',str(error)
                    mensaje=str(error)
                    assert all(s not in mensaje for s in ('valor-no-publicar','persona-no-publicar','usuario-no-publicar','coleccion-no-publicar'))
                    if caso=='indice': assert 'administracion_registrocosecha' in mensaje and 'jornada_cuadrilla_id' in mensaje
                    if caso=='relacion': assert 'cuartel_id' in mensaje
                    if caso=='coleccion': assert 'administracion_trazabilidadcosecha' in mensaje
                    if caso in ('campo','contador'): assert 'auth_user' in mensaje
                else: assert caso=='listo','Se acepto '+caso
            assert copia==foto,'La revision modifico '+caso
        assert not getattr(settings,'COSECHA_REPORTES_ACTIVOS',False)
        assert not {'agrokodit.settings','agrokodit.datos','agrokodit.settings_pruebas'} & set(sys.modules)
'''
        resultado = subprocess.run([sys.executable, '-B', '-c', codigo], capture_output=True, text=True)
        self.assertEqual(resultado.returncode, 0, resultado.stderr[-4500:])
        self.comprobar_sin_escrituras()


if __name__ == '__main__':
    unittest.main()
