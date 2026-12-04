"""Protecciones del ensayo completo: red bloqueada y Mongo simulado, nunca Atlas."""
from contextlib import ExitStack, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import uuid

import probar_migraciones_atlas as e
from pruebas import tests_ensayo_0019 as antecedentes


# Reutilizar las tablas y metadatos históricos del ensayo 0019.
PREPARAR = r'''
from tempfile import TemporaryDirectory
from pathlib import Path
from administracion import autorregistro,invitaciones
from administracion.tests import tests_autorregistro as dobles
from django.contrib.auth.models import User
from administracion.models import InvitacionTrabajador,Trabajador
from pymongo import ReturnDocument
backend.settings_dict.update(e.preparar_configuracion_django('cluster0.ficticio.mongodb.net','ensayo_ficticio','secreto-ficticio')['DATABASES']['default'])
backend.settings_dict['TIME_ZONE']=None
backend.ensure_connection=lambda:None
backend.connection=base
nuevo=loader.project_state([('administracion',e.MIGRACION_INVITACION)])
definicion=e.describir_esquema(nuevo,backend)[e.TABLA_INVITACION]
base.create_collection(e.TABLA_INVITACION)
for indice in definicion['indices']:base[e.TABLA_INVITACION].create_index(indice['key'],unique=indice['unique'])
base['__schema__'].insert_one(definicion['metadatos'])

class Coleccion(ColeccionSimulada):
    def coincide(self,doc,filtro):return dobles._coincide(doc,filtro)
    def find(self,filtro,proyeccion=None,session=None):
        return super().find(filtro,proyeccion)
    def find_one(self,filtro,proyeccion=None,sort=None,session=None):
        filas=self.find(filtro,proyeccion,session)
        if sort:filas.sort(key=lambda d:d.get('id',0),reverse=True)
        return next(iter(filas),None)
    def insert_one(self,doc,session=None):
        if session is not None:assert session.activa
        return super().insert_one(doc)
    def find_one_and_update(self,filtro,cambio,return_document=ReturnDocument.BEFORE,session=None):
        assert session is not None and session.activa,'No escribir fuera de la transaccion'
        for fila in self.documentos:
            if self.coincide(fila,filtro):
                anterior=deepcopy(fila)
                fila.update(cambio.get('$set',{}))
                if '$inc' in cambio:fila['auto']['seq']+=cambio['$inc']['auto.seq']
                return deepcopy(fila if return_document==ReturnDocument.AFTER else anterior)
for nombre,coleccion in list(base.colecciones.items()):
    reemplazo=Coleccion()
    reemplazo.documentos=deepcopy(coleccion.documentos);reemplazo.indices=deepcopy(coleccion.indices)
    base.colecciones[nombre]=reemplazo
base.tablas=base.colecciones
base.cerrojo=threading.RLock();base.fallar=None
host,usuario='cluster0.ficticio.mongodb.net','ensayo_ficticio'
auth={'authenticatedUsers':[{'user':usuario,'db':'admin'}],
    'authenticatedUserRoles':[{'role':'readWrite','db':e.BASE}],
    'authenticatedUserPrivileges':[{'resource':{'db':e.BASE,'collection':''},'actions':
        ['find','insert','update','createCollection','createIndex','listCollections','listIndexes']}]}
base.client=SimpleNamespace(start_session=lambda:dobles.Sesion(base),
    admin=SimpleNamespace(command=lambda *a,**kw:{'authInfo':deepcopy(auth)}))
base.command=lambda nombre:{'setName':'replica_ficticia','maxWireVersion':9,'logicalSessionTimeoutMinutes':30}
backend.client_connection=base.client
class Conexiones:
    def __init__(self):self.local=threading.local();self.hilos=set();self.lock=threading.Lock()
    def __getitem__(self,alias):
        assert alias=='default'
        with self.lock:self.hilos.add(threading.get_ident())
        return backend
conexiones=Conexiones()
original=e.capturar_estado(base)
'''


class EnsayoAutorregistroTests(unittest.TestCase):
    def setUp(self):
        self.contextos = ExitStack()
        self.addCleanup(self.contextos.close)
        self.salida = StringIO()
        self.contextos.enter_context(redirect_stdout(self.salida))
        for nombre in ('socket.socket.connect', 'socket.create_connection', 'socket.getaddrinfo', 'pymongo.MongoClient'):
            self.contextos.enter_context(patch(nombre, side_effect=AssertionError('Sin red ni Atlas')))
        self.contextos.enter_context(patch.dict(os.environ, {'AGROKODIT_ENSAYO_DB': e.BASE}))

    def local(self, codigo):
        # No heredar settings reales: el arnés configura Django antes de bloquear toda la red.
        antecedentes.Ensayo0019Tests.local(self, PREPARAR + codigo)

    def test_revision_real_de_metadatos_no_escribe_y_rechaza_campos_indices_o_relaciones(self):
        self.local(r'''
with patch.object(invitaciones,'connection',backend),patch.object(autorregistro,'connection',backend):
    e.verificar_previo_autorregistro(original,estado,backend)
    assert e.capturar_estado(base)==original
    for caso in ('indice','campo','relacion','uuid','contador'):
        copia=deepcopy(original)
        if caso=='indice':
            guardado=deepcopy(base['auth_user'].indices)
            base['auth_user'].indices=[i for i in guardado if list(i['key'])!=['username']]
        if caso=='campo':copia['administracion_trabajador']['documentos'][0].pop('cargo')
        if caso=='relacion':copia['administracion_trabajador']['documentos'][0]['usuario_id']=999
        if caso=='uuid':copia['administracion_trabajador']['documentos'][0]['qr_uuid']='invalido'
        if caso=='contador':
            meta=base['__schema__'].documentos
            for fila in meta:
                if fila['name']=='auth_user':fila['auto']['seq']=0
        try:e.verificar_previo_autorregistro(copia,estado,backend)
        except (e.ErrorEjecucion, __import__('django.core.exceptions',fromlist=['ValidationError']).ValidationError):pass
        else:raise AssertionError('No detecto '+caso)
        if caso=='indice':base['auth_user'].indices=guardado
        if caso=='contador':
            for fila in base['__schema__'].documentos:
                if fila['name']=='auth_user':fila['auto']['seq']=3
assert e.capturar_estado(base)==original
''')

    def test_preparacion_lectora_exige_topologia_y_no_crea_referencia(self):
        self.local(r'''
with TemporaryDirectory() as carpeta,patch.object(invitaciones,'connection',backend),patch.object(autorregistro,'connection',backend):
    ruta=Path(carpeta)/'referencia.json'
    _,antes,referencia=e.preparar_revision_autorregistro(backend,host,usuario,ruta)
    assert referencia is None and antes==original and not ruta.exists()
    e.ejecutar_autorregistro(backend,host,usuario,ruta,True)
    assert not ruta.exists() and e.capturar_estado(base)==original
    for saludo in ({},{'logicalSessionTimeoutMinutes':30,'maxWireVersion':9},
            {'setName':'ficticio','maxWireVersion':9,'logicalSessionTimeoutMinutes':True},
            {'setName':'ficticio','maxWireVersion':6,'logicalSessionTimeoutMinutes':30}):
        base.command=lambda *a,saludo=saludo:saludo
        try:e.preparar_revision_autorregistro(backend,host,usuario,ruta)
        except e.RevisionAutorregistroNoLista:pass
        else:raise AssertionError('Topologia incompatible aceptada')
    assert not ruta.exists() and e.capturar_estado(base)==original
''')

    def test_preflight_rechaza_produccion_identidades_roles_y_privilegios_ajenos(self):
        host, usuario = 'cluster0.ficticio.mongodb.net', 'ensayo_ficticio'
        destino = e.preparar_configuracion_django(host, usuario, 'secreto')['DATABASES']['default']
        auth = {'authenticatedUsers': [{'user': usuario, 'db': 'admin'}],
            'authenticatedUserRoles': [{'role': 'readWrite', 'db': e.BASE}],
            'authenticatedUserPrivileges': [{'resource': {'db': e.BASE, 'collection': ''},
                'actions': ['find', 'insert', 'update', 'createCollection', 'createIndex', 'listCollections', 'listIndexes']}]}
        config = SimpleNamespace(configured=False, DEBUG=False, DATABASES={'default': {}}, DATABASE_ROUTERS=[], COSECHA_REPORTES_ACTIVOS=False,
                                 INVITACIONES_ACTIVAS=False, AUTORREGISTRO_ACTIVO=False)
        for caso in ('destino', 'fisica', 'usuario', 'rol', 'privilegio', 'cliente', 'router', 'reportes', 'invitaciones', 'variable'):
            with self.subTest(caso=caso), patch('django.conf.settings', deepcopy(config)), patch.object(e, 'capturar_estado') as capturar:
                from django.conf import settings
                cliente = Mock()
                base = SimpleNamespace(name=e.BASE, client=cliente)
                conexion = Mock(settings_dict=deepcopy(destino), alias='default', vendor='djongo',
                                connection=base, client_connection=cliente)
                respuesta = deepcopy(auth)
                if caso == 'destino': conexion.settings_dict['NAME'] = 'agrokodit_db'
                if caso == 'fisica': base.name = 'agrokodit_db'
                if caso == 'usuario': respuesta['authenticatedUsers'][0]['user'] = 'otra'
                if caso == 'rol': respuesta['authenticatedUserRoles'].append({'role': 'read', 'db': 'agrokodit_db'})
                if caso == 'privilegio': respuesta['authenticatedUserPrivileges'][0]['resource']['db'] = 'agrokodit_db'
                if caso == 'cliente': base.client = Mock()
                if caso == 'router': settings.DATABASE_ROUTERS = ['otro']
                if caso == 'reportes': settings.COSECHA_REPORTES_ACTIVOS = True
                if caso == 'invitaciones': settings.INVITACIONES_ACTIVAS = True
                cliente.admin.command.return_value = {'authInfo': respuesta}
                with patch.dict(os.environ, {'AGROKODIT_ENSAYO_DB': 'agrokodit_db' if caso == 'variable' else e.BASE}), self.assertRaises(e.ErrorEjecucion):
                    e.preparar_revision_autorregistro(conexion, host, usuario, Path('no_crear.json'))
                capturar.assert_not_called()

    def test_cli_separa_revision_ensayo_y_migraciones_anteriores(self):
        for bandera, lectura in (('--revisar-autorregistro', True), ('--solo-autorregistro', False)):
            with patch.object(sys, 'argv', ['probar_migraciones_atlas.py', bandera]), patch.object(e, 'modo_autorregistro', return_value=0) as modo:
                self.assertEqual(e.main(), 0)
                modo.assert_called_once_with(solo_lectura=lectura, referencia=None)
            for anterior in ('--ejecutar', '--solo-0019', '--revisar-0019', '--verificar-conexion',
                             '--solo-0018', '--solo-autorregistro' if lectura else '--revisar-autorregistro'):
                with self.subTest(bandera=bandera, anterior=anterior), patch.object(sys, 'argv', ['ensayo', bandera, anterior]), patch('sys.stderr', StringIO()), patch.object(e, 'modo_autorregistro') as modo:
                    with self.assertRaises(SystemExit): e.main()
                    modo.assert_not_called()
        with patch.object(sys, 'argv', ['ensayo', '--solo-0019', '--referencia-autorregistro', 'local.json']), patch.object(e, 'modo_invitaciones_0019') as modo, self.assertRaises(e.ErrorEjecucion):
            e.main()
        modo.assert_not_called()

    def test_sin_variables_o_referencia_no_conecta_ni_configura(self):
        variables = {'AGROKODIT_ENSAYO_HOST': 'cluster0.ficticio.mongodb.net', 'AGROKODIT_ENSAYO_USER': 'ensayo_ficticio',
                     'AGROKODIT_ENSAYO_PASSWORD': 'secreto-que-no-debe-salir'}
        for nombre in variables:
            with self.subTest(nombre=nombre), patch.dict(os.environ, dict(variables, **{nombre: ''})), patch.object(e, 'revisar_entorno'), patch.object(e, 'preparar_configuracion_django') as preparar:
                self.assertEqual(e.modo_autorregistro(True, None), 2)
                preparar.assert_not_called()
        with patch.object(e, 'revisar_entorno') as entorno:
            self.assertEqual(e.modo_autorregistro(False, None), 2)
            entorno.assert_not_called()
        self.assertNotIn(variables['AGROKODIT_ENSAYO_PASSWORD'], self.salida.getvalue())

    def test_referencia_no_contiene_datos_y_detecta_manipulacion_destino_o_archivo_ajeno(self):
        copia = {'auth_user': {'documentos': [{'_id': 1, 'username': 'RUT-privado', 'password': 'hash-privado'}],
                              'indices': [{'name': 'id', 'key': {'id': 1}, 'unique': True}]}}
        datos = e.referencia_autorregistro('host-privado', 'usuario-privado', copia)
        texto = json.dumps(datos)
        for secreto in ('RUT-privado', 'hash-privado', 'host-privado', 'usuario-privado'):
            self.assertNotIn(secreto, texto)
        with TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / 'referencia.json'
            self.assertIsNone(e.leer_referencia_autorregistro(ruta, 'host-privado', 'usuario-privado'))
            ruta.write_text(texto, encoding='utf-8')
            self.assertEqual(e.leer_referencia_autorregistro(ruta, 'host-privado', 'usuario-privado'), datos)
            with self.assertRaises(e.ErrorEjecucion): e.leer_referencia_autorregistro(ruta, 'otro', 'usuario-privado')
            alterado = dict(datos, estado='COMPLETO')
            ruta.write_text(json.dumps(alterado), encoding='utf-8')
            with self.assertRaises(e.ErrorEjecucion): e.leer_referencia_autorregistro(ruta, 'host-privado', 'usuario-privado')
            self.assertEqual(json.loads(ruta.read_text())['estado'], 'COMPLETO')

    def test_firma_conserva_orden_de_indices_y_detecta_cualquier_documento(self):
        copia = {'tabla': {'documentos': [{'_id': 1, 'cantidad': 1}],
                          'indices': [{'name': 'compuesto', 'key': {'a': 1, 'b': 1}}]}}
        firma = e.firma_autorregistro(copia)
        copia['tabla']['indices'][0]['key'] = {'b': 1, 'a': 1}
        self.assertNotEqual(e.firma_autorregistro(copia), firma)
        copia['tabla']['indices'][0]['key'] = {'a': 1, 'b': 1}
        copia['tabla']['documentos'][0]['cantidad'] = 2
        self.assertNotEqual(e.firma_autorregistro(copia), firma)

    def test_referencia_iniciada_o_identidad_ocupada_detienen_sin_repetir(self):
        self.local(r'''
with TemporaryDirectory() as carpeta,patch.object(invitaciones,'connection',backend),patch.object(autorregistro,'connection',backend):
    ruta=Path(carpeta)/'referencia.json'
    ruta.write_text(json.dumps(e.referencia_autorregistro(host,usuario,original)),encoding='utf-8')
    try:e.preparar_revision_autorregistro(backend,host,usuario,ruta)
    except e.RevisionAutorregistroNoLista:pass
    else:raise AssertionError('Se permite reanudar un intento incompleto')
    ruta2=Path(carpeta)/'ausente.json'
    base['auth_user'].documentos[0]['username']=e.rut_autorregistro()
    # La primera cuenta ya no conserva el nombre esperado: también debe bloquear.
    try:e.preparar_revision_autorregistro(backend,host,usuario,ruta2)
    except e.RevisionAutorregistroNoLista:pass
    else:raise AssertionError('Identidad existente aceptada')
    assert not ruta2.exists()
''')

    def test_recorrido_nativo_con_fallos_concurrencia_reintento_y_reejecucion_sin_duplicar(self):
        self.local(r'''
contador=[0]
def emitir(**datos):
    contador[0]+=1
    ahora=__import__('django.utils.timezone',fromlist=['now']).now()
    invitacion=InvitacionTrabajador(codigo_hash=invitaciones.huella_codigo('B'*43),
        rut=datos['rut'],emisor=datos['usuario'],creada_en=ahora,vence_en=ahora+timedelta(hours=24))
    fila={f.column:getattr(invitacion,f.attname) for f in invitacion._meta.concrete_fields}
    for c in ('creada_en','vence_en'):fila[c]=invitaciones._fecha_mongo(fila[c])
    base[e.TABLA_INVITACION].insert_one(fila)
    return invitacion,'B'*43
emisor=User(pk=3,username='ensayo0018_administrador_'+'a'*32,is_staff=True,is_active=True)
def autenticar(username,password):
    fila=base['auth_user'].find_one({'username':username})
    usuario=User(**{k:v for k,v in fila.items() if k!='_id'})
    assert usuario.check_password(password)
    return usuario
def perfil(**datos):
    fila=base['administracion_trabajador'].find_one(datos)
    return Trabajador(**{k:v for k,v in fila.items() if k!='_id'})
with TemporaryDirectory() as carpeta,patch('django.db.connections',conexiones),patch.object(invitaciones,'connection',backend),patch.object(autorregistro,'connection',backend),patch.object(invitaciones,'emitir_invitacion',side_effect=emitir),patch.object(User.objects,'get',return_value=emisor),patch('django.contrib.auth.authenticate',side_effect=autenticar),patch.object(User,'groups',SimpleNamespace(exists=lambda:False)),patch.object(User,'user_permissions',SimpleNamespace(exists=lambda:False)),patch.object(Trabajador.objects,'get',side_effect=perfil):
    ruta=Path(carpeta)/'referencia.json'
    e.ejecutar_autorregistro(backend,host,usuario,ruta,False)
    final=e.capturar_estado(base)
    assert e.leer_referencia_autorregistro(ruta,host,usuario)['estado']=='COMPLETO'
    assert contador[0]==1 and len(conexiones.hilos)>=3
    e.ejecutar_autorregistro(backend,host,usuario,ruta,True)
    e.ejecutar_autorregistro(backend,host,usuario,ruta,False)
    assert e.capturar_estado(base)==final and contador[0]==1
    assert settings.COSECHA_REPORTES_ACTIVOS is False and not getattr(settings,'AUTORREGISTRO_ACTIVO',False)
    base['administracion_tarifa'].documentos[0]['precio']+=1
    try:e.ejecutar_autorregistro(backend,host,usuario,ruta,False)
    except e.RevisionAutorregistroNoLista:pass
    else:raise AssertionError('No detecto el cambio posterior de una tarifa')
    assert contador[0]==1
''')

    def test_error_inesperado_conserva_referencia_iniciada_y_no_reintenta(self):
        self.local(r'''
from pymongo.errors import OperationFailure
from contextlib import redirect_stdout
from io import StringIO
with TemporaryDirectory() as carpeta,patch.object(invitaciones,'connection',backend),patch.object(autorregistro,'connection',backend):
    ruta=Path(carpeta)/'referencia.json'
    salida=StringIO()
    with patch.object(e,'probar_flujo_autorregistro',side_effect=OperationFailure('secreto-no-imprimir',code=20)) as flujo,redirect_stdout(salida):
        try:e.ejecutar_autorregistro(backend,host,usuario,ruta,False)
        except e.ErrorEjecucion as error:assert 'secreto-no-imprimir' not in str(error)
        else:raise AssertionError('Error del driver ocultado')
        assert flujo.call_count==1
    assert 'No se observaron cambios' in salida.getvalue()
    assert 'Referencia INICIADO conservada' in salida.getvalue()
    assert 'secreto-no-imprimir' not in salida.getvalue()
    contenido=ruta.read_bytes()
    assert e.leer_referencia_autorregistro(ruta,host,usuario)['estado']=='INICIADO'
    with patch.object(e,'probar_flujo_autorregistro') as repetir:
        try:e.ejecutar_autorregistro(backend,host,usuario,ruta,False)
        except e.RevisionAutorregistroNoLista:pass
        else:raise AssertionError('Reintento automatico peligroso')
        repetir.assert_not_called()
    assert ruta.read_bytes()==contenido and e.capturar_estado(base)==original
''')

    def test_diagnostico_de_fallo_distingue_invitacion_pendiente_y_cuenta_incompleta(self):
        self.local(r'''
assert 'No se observaron cambios' in e.diagnosticar_fallo_autorregistro(original,original)
parcial=deepcopy(original)
parcial[e.TABLA_INVITACION]['documentos'].append({'_id':99,'rut':e.rut_autorregistro(),'estado':'PENDIENTE',
    'reserva_uuid':None,'reservada_en':None,'utilizada_en':None})
assert 'solo una invitaci' in e.diagnosticar_fallo_autorregistro(original,parcial)
parcial['auth_user']['documentos'].append({'_id':99,'id':4,'username':e.rut_autorregistro()})
assert 'cambios parciales' in e.diagnosticar_fallo_autorregistro(original,parcial)
assert e.capturar_estado(base)==original
''')

    def test_resultados_y_cierre_de_conexiones_sin_exponer_secretos(self):
        config = SimpleNamespace(configured=False, configure=Mock())
        variables = {'AGROKODIT_ENSAYO_HOST': 'cluster0.ficticio.mongodb.net', 'AGROKODIT_ENSAYO_USER': 'ensayo_ficticio',
                     'AGROKODIT_ENSAYO_PASSWORD': 'secreto-no-imprimir'}
        with patch.dict(os.environ, variables), patch.object(e, 'revisar_entorno'), patch('django.conf.settings', config), patch('django.setup'), patch('django.db.connections') as conexiones, patch.object(e, 'ejecutar_autorregistro') as flujo:
            for error, codigo in ((None, 0), (e.RevisionAutorregistroNoLista('Estado incompatible'), 1),
                                  (RuntimeError('secreto-no-imprimir'), 2)):
                flujo.side_effect = error
                self.assertEqual(e.modo_autorregistro(True, None), codigo)
                argumentos = config.configure.call_args.kwargs
                for bandera in ('COSECHA_REPORTES_ACTIVOS', 'INVITACIONES_ACTIVAS', 'AUTORREGISTRO_ACTIVO'):
                    self.assertIs(argumentos[bandera], False)
                self.assertEqual(argumentos['DATABASES']['default']['NAME'], e.BASE)
            self.assertEqual(conexiones.close_all.call_count, 3)
        self.assertNotIn('secreto-no-imprimir', self.salida.getvalue())


if __name__ == '__main__':
    unittest.main()
