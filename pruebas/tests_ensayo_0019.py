"""Protecciones de 0019 sin Atlas: lecturas simuladas y operaciones atómicas en memoria."""
from contextlib import ExitStack, redirect_stdout
from copy import deepcopy
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import probar_migraciones_atlas as e


# Cada proceso hijo usa metadatos reales de Djongo; las colecciones son diccionarios.
BASE_LOCAL = r'''
import asyncio,sys,json,uuid,hashlib,threading
from datetime import datetime,timedelta,timezone as tz
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch,Mock
asyncio.set_event_loop(asyncio.new_event_loop())
from django.conf import settings
settings.configure(SECRET_KEY='solo-ficticia',USE_TZ=True,TIME_ZONE='America/Santiago',COSECHA_REPORTES_ACTIVOS=False,DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}},INSTALLED_APPS=['django.contrib.auth','django.contrib.contenttypes','administracion'])
import django
django.setup()
from django.db.migrations.loader import MigrationLoader
from djongo.base import DatabaseWrapper
import probar_migraciones_atlas as e
from tests_ejecutor_migraciones import BaseSimulada,ColeccionSimulada
backend=DatabaseWrapper({'NAME':e.BASE,'ENGINE':'djongo'},alias='default')
backend.ensure_connection=lambda: (_ for _ in ()).throw(AssertionError('Sin conexion real'))
loader=MigrationLoader(None)
estado=loader.project_state([('administracion',e.MIGRACION_REPORTE)])
esquema=e.describir_esquema(estado,backend)
base=BaseSimulada()
e.preparar_esquema(base,esquema)
def poner(tabla,**valores):
    fila={c:None for c in esquema[tabla]['metadatos']['fields']}
    fila.update(valores)
    base[tabla].insert_one(fila)
    if 'auto' in esquema[tabla]['metadatos']:
        base['__schema__'].update_one({'name':tabla},{'$set':{'auto.seq':valores['id']}})
for numero,nombre in enumerate(('ficticio_planillera','ficticio_cosechador','ensayo0018_administrador_'+'a'*32),1):
    poner('auth_user',id=numero,username=nombre,is_active=True,is_staff=numero==3,is_superuser=False)
poner('administracion_predio',id=1,nombre='Ficticio',ubicacion='Ficticio')
poner('administracion_huerto',id=1,predio_id=1)
poner('administracion_cuartel',id=1,huerto_id=1)
grupo,jornada=uuid.uuid4(),uuid.uuid4()
cierre=datetime(2026,11,21,15,tzinfo=tz.utc)
poner('administracion_cuadrilla',id=grupo,nombre='Ficticia',cuartel_id=1,planillera_id=1)
poner('administracion_jornadacuadrilla',id=jornada,cuadrilla_id=grupo,fecha=cierre,cerrada_en=cierre,cerrada_por_id=1)
poner('administracion_trabajador',rut='11111111-1',usuario_id=2,cargo='Temporero/a',qr_uuid=uuid.uuid4(),cuartel_asignado_id=1)
poner('administracion_tarifa',id=1,precio=600)
poner('administracion_registrocosecha',id=1,trabajador_id='11111111-1',cuartel_id=1,tarifa_id=1,entrega_uuid=uuid.uuid4(),cantidad=1,unidad_aplicada='CAPACHO',tarifa_aplicada=600)
datos={'version':1,'jornada':str(jornada),'fecha':'2026-11-21','cuadrilla':str(grupo),'ubicacion_al_cierre':{},'modalidad':'COLECTIVO_BIN','total':'0','entregas':[],'bines':[],'reparto':[],'entregas_registradas':0,'trabajadores_con_entregas':0,'pendientes_tarifa':0,'responsable':'Ficticia','cerrada_en':cierre.isoformat()}
texto=json.dumps(datos,sort_keys=True,separators=(',',':'))
poner(e.TABLA_REPORTE,jornada_id=jornada,responsable_id=1,creada_en=cierre,version=1,estado='CONFIRMADO',instantanea=texto,huella=hashlib.sha256(texto.encode()).hexdigest())
original=e.capturar_estado(base)
'''


class Ensayo0019Tests(unittest.TestCase):
    def setUp(self):
        self.contexto = ExitStack(); self.addCleanup(self.contexto.close)
        self.salida = StringIO(); self.contexto.enter_context(redirect_stdout(self.salida))
        for ruta in ('socket.socket.connect', 'socket.create_connection', 'socket.getaddrinfo', 'pymongo.MongoClient'):
            self.contexto.enter_context(patch(ruta, side_effect=AssertionError('Sin red ni Atlas')))
        self.contexto.enter_context(patch.dict(os.environ, {'AGROKODIT_ENSAYO_DB': e.BASE}))

    def local(self, codigo):
        # Inicializar asyncio antes de bloquear sockets evita la pareja local de Windows.
        guardas = "with patch('socket.socket.connect',side_effect=AssertionError('Sin red')),patch('socket.create_connection',side_effect=AssertionError('Sin red')),patch('socket.getaddrinfo',side_effect=AssertionError('Sin DNS')),patch('pymongo.MongoClient',side_effect=AssertionError('Sin Atlas')):\n"
        prefijo = "import asyncio\nasyncio.set_event_loop(asyncio.new_event_loop())\nfrom unittest.mock import patch\n"
        script = prefijo + guardas + '\n'.join('    ' + linea for linea in (BASE_LOCAL + codigo).splitlines())
        # Reutilizar el bucle ya creado dentro del bloqueo de red.
        script = script.replace('    asyncio.set_event_loop(asyncio.new_event_loop())', '')
        resultado = subprocess.run([sys.executable, '-B', '-c', script], capture_output=True, text=True)
        self.assertEqual(resultado.returncode, 0, resultado.stderr[-4500:])

    def flujo(self):
        nombres = ('preparar_revision_0019', 'ensayar_migracion', 'capturar_estado', 'verificar_creacion_0019',
                   'revisar_conexion', 'comprobar_invitaciones_ensayo', 'verificar_conservacion_0019')
        dobles = {n: self.contexto.enter_context(patch.object(e, n)) for n in nombres}
        base, estado = Mock(), Mock()
        antes, despues, final = {'anterior': True}, {'tabla': True}, {e.TABLA_INVITACION: {'documentos': [{}, {}]}}
        dobles['preparar_revision_0019'].return_value = base, estado, antes
        dobles['capturar_estado'].side_effect = [despues, despues, final]
        dobles['revisar_conexion'].return_value = base
        return dobles, estado

    def test_revision_no_aplica_migraciones_ni_crea_ficticios(self):
        dobles, _ = self.flujo()
        e.ejecutar_solo_invitaciones(Mock(), 'host-ficticio', 'usuario-ficticio', solo_lectura=True)
        dobles['preparar_revision_0019'].assert_called_once()
        for nombre in dobles.keys() - {'preparar_revision_0019'}: dobles[nombre].assert_not_called()

    def test_ensayo_aplica_exclusivamente_0019_y_compara_todos_los_anteriores(self):
        dobles, estado = self.flujo()
        e.ejecutar_solo_invitaciones(Mock(), 'host-ficticio', 'usuario-ficticio')
        dobles['ensayar_migracion'].assert_called_once()
        self.assertEqual(dobles['ensayar_migracion'].call_args.args[0], e.MIGRACION_INVITACION)
        estado.clone.assert_called_once()
        dobles['comprobar_invitaciones_ensayo'].assert_called_once()
        dobles['verificar_conservacion_0019'].assert_called_once()

    def test_fallo_parcial_o_cambio_de_permisos_detiene_sin_limpieza(self):
        dobles, _ = self.flujo()
        dobles['verificar_creacion_0019'].side_effect = e.ErrorEjecucion('Creación incompleta')
        with patch.object(e, 'preparar_esquema') as preparar, self.assertRaises(e.ErrorEjecucion):
            e.ejecutar_solo_invitaciones(Mock(), 'host-ficticio', 'usuario-ficticio')
        preparar.assert_not_called(); dobles['comprobar_invitaciones_ensayo'].assert_not_called()
        dobles['verificar_creacion_0019'].side_effect = None
        dobles['capturar_estado'].side_effect = [{'tabla': True}]
        dobles['revisar_conexion'].side_effect = e.ErrorEjecucion('Permisos cambiados')
        with self.assertRaises(e.ErrorEjecucion): e.ejecutar_solo_invitaciones(Mock(), 'host-ficticio', 'usuario-ficticio')
        dobles['comprobar_invitaciones_ensayo'].assert_not_called()

    def test_cambio_concurrente_antes_de_ficticios_detiene_la_escritura(self):
        dobles, _ = self.flujo()
        dobles['capturar_estado'].side_effect = [{'tabla': True}, {'cambio': True}]
        with self.assertRaises(e.ErrorEjecucion): e.ejecutar_solo_invitaciones(Mock(), 'host-ficticio', 'usuario-ficticio')
        dobles['comprobar_invitaciones_ensayo'].assert_not_called()

    def test_preflight_rechaza_produccion_y_privilegios_ajenos_antes_de_leer(self):
        host, usuario = 'cluster0.ficticio.mongodb.net', 'ensayo_ficticio'
        destino = e.preparar_configuracion_django(host, usuario, 'secreto-ficticio')['DATABASES']['default']
        auth = {'authenticatedUsers': [{'user': usuario, 'db': 'admin'}],
                'authenticatedUserRoles': [{'role': 'readWrite', 'db': e.BASE}],
                'authenticatedUserPrivileges': [{'resource': {'db': e.BASE, 'collection': ''}, 'actions':
                    ['find', 'insert', 'update', 'createCollection', 'createIndex', 'listCollections', 'listIndexes']}]}
        configuracion = SimpleNamespace(configured=False, DATABASES={'default': {}}, DATABASE_ROUTERS=[], COSECHA_REPORTES_ACTIVOS=False)
        for caso in ('destino', 'base_fisica', 'usuario', 'rol', 'privilegio', 'router', 'reportes', 'variable'):
            with self.subTest(caso=caso), patch('django.conf.settings', deepcopy(configuracion)), \
                    patch.object(e, 'capturar_estado') as capturar:
                from django.conf import settings
                conexion = Mock(settings_dict=deepcopy(destino), alias='default', vendor='djongo')
                conexion.connection = SimpleNamespace(name=e.BASE)
                estado = deepcopy(auth)
                if caso == 'destino': conexion.settings_dict['NAME'] = 'agrokodit_db'
                if caso == 'base_fisica': conexion.connection.name = 'agrokodit_db'
                if caso == 'usuario': estado['authenticatedUsers'][0]['user'] = 'otra'
                if caso == 'rol': estado['authenticatedUserRoles'].append({'role': 'read', 'db': 'agrokodit_db'})
                if caso == 'privilegio': estado['authenticatedUserPrivileges'][0]['resource']['db'] = 'agrokodit_db'
                if caso == 'router': settings.DATABASE_ROUTERS = ['otra']
                if caso == 'reportes': settings.COSECHA_REPORTES_ACTIVOS = True
                conexion.client_connection.admin.command.return_value = {'authInfo': estado}
                with patch.dict(os.environ, {'AGROKODIT_ENSAYO_DB': 'agrokodit_db' if caso == 'variable' else e.BASE}), self.assertRaises(e.ErrorEjecucion):
                    e.preparar_revision_0019(conexion, host, usuario)
                capturar.assert_not_called()

    def test_cli_nunca_combina_revision_ensayo_u_otros_modos(self):
        for primero in ('--revisar-0019', '--solo-0019'):
            for segundo in ('--verificar-conexion', '--ejecutar', '--solo-0018', '--revisar-0018',
                            '--revisar-0019' if primero == '--solo-0019' else '--solo-0019'):
                with self.subTest(primero=primero, segundo=segundo), patch.object(sys, 'argv', ['probar_migraciones_atlas.py', primero, segundo]), \
                        patch('sys.stderr', StringIO()), patch.object(e, 'modo_invitaciones_0019') as modo:
                    with self.assertRaises(SystemExit) as error: e.main()
                    self.assertEqual(error.exception.code, 2); modo.assert_not_called()
        for bandera, lectura in (('--revisar-0019', True), ('--solo-0019', False)):
            with patch.object(sys, 'argv', ['probar_migraciones_atlas.py', bandera]), patch.object(e, 'modo_invitaciones_0019', return_value=0) as modo:
                self.assertEqual(e.main(), 0); modo.assert_called_once_with(solo_lectura=lectura)

    def test_variables_ausentes_fallan_antes_de_configurar_o_conectar(self):
        variables = {'AGROKODIT_ENSAYO_HOST': 'cluster0.ficticio.mongodb.net',
                     'AGROKODIT_ENSAYO_USER': 'ensayo_ficticio', 'AGROKODIT_ENSAYO_PASSWORD': 'secreto-ficticio'}
        for nombre in variables:
            with self.subTest(nombre=nombre), patch.dict(os.environ, dict(variables, **{nombre: ''})), \
                    patch.object(e, 'revisar_entorno'), patch.object(e, 'preparar_configuracion_django') as configurar, \
                    patch.object(e, 'ejecutar_solo_invitaciones') as ejecutar:
                self.assertEqual(e.modo_invitaciones_0019(solo_lectura=True), 2)
                configurar.assert_not_called(); ejecutar.assert_not_called()
        self.assertIn('NO SE PUDO VERIFICAR:', self.salida.getvalue())
        self.assertNotIn('secreto-ficticio', self.salida.getvalue())

    def test_preparacion_carga_0018_sin_historial_y_rechaza_cambios_antes_de_migrar(self):
        base, estado = Mock(), Mock()
        config = SimpleNamespace(configured=False, DATABASES={'default': {}}, DATABASE_ROUTERS=[], COSECHA_REPORTES_ACTIVOS=False)
        anteriores = e.MIGRACIONES + (e.MIGRACION_HORA,) + e.MIGRACIONES_QR_CUADRILLAS + (e.MIGRACION_TRAZA, e.MIGRACION_JEFE, e.MIGRACION_REPORTE)
        with patch('django.conf.settings', config), patch('django.db.migrations.loader.MigrationLoader') as cargador, \
                patch.object(e, 'revisar_conexion', return_value=base), patch.object(e, 'capturar_estado') as capturar, \
                patch.object(e, 'verificar_previo_0019') as validar, patch.object(e, 'ensayar_migracion') as migrar:
            cargador.return_value.graph.forwards_plan.return_value = [('administracion', n) for n in anteriores]
            cargador.return_value.project_state.return_value = estado
            capturar.side_effect = [{'previo': True}, {'previo': True}]
            conexion = Mock(alias='default', vendor='djongo')
            self.assertEqual(e.preparar_revision_0019(conexion, 'host-ficticio', 'usuario-ficticio'), (base, estado, {'previo': True}))
            cargador.assert_called_once_with(None)
            cargador.return_value.project_state.assert_called_once_with([('administracion', e.MIGRACION_REPORTE)])
            validar.assert_called_once()
            capturar.side_effect = [{'previo': True}, {'cambio': True}]
            with self.assertRaises(e.ErrorEjecucion): e.preparar_revision_0019(conexion, 'host-ficticio', 'usuario-ficticio')
            migrar.assert_not_called()

    def test_resultados_y_cierre_de_conexion_no_exponen_datos(self):
        config = SimpleNamespace(configured=False, configure=Mock())
        variables = {'AGROKODIT_ENSAYO_HOST': 'cluster0.ficticio.mongodb.net', 'AGROKODIT_ENSAYO_USER': 'ensayo_ficticio',
                     'AGROKODIT_ENSAYO_PASSWORD': 'secreto-ficticio'}
        with patch.dict(os.environ, variables), patch.object(e, 'revisar_entorno'), patch('django.conf.settings', config), \
                patch('django.setup'), patch('django.db.connections') as conexiones, patch.object(e, 'ejecutar_solo_invitaciones') as ejecutar:
            for error, esperado, texto in ((None, 0, 'LISTO PARA ENSAYO'), (e.Revision0019NoLista('Estado incompatible'), 1, 'NO LISTO'),
                                          (RuntimeError('secreto-ficticio'), 2, 'NO SE PUDO VERIFICAR')):
                ejecutar.side_effect = error
                self.assertEqual(e.modo_invitaciones_0019(True), esperado)
                self.assertIn(texto, self.salida.getvalue())
            self.assertFalse(config.configure.call_args.kwargs['COSECHA_REPORTES_ACTIVOS'])
            self.assertEqual(conexiones.close_all.call_count, 3)
        self.assertNotIn('secreto-ficticio', self.salida.getvalue())

    def test_esquema_real_0018_y_conflictos_sin_mutaciones(self):
        self.local(r'''
e.verificar_previo_0019(original,estado,backend)
assert e.capturar_estado(base)==original
for caso in ('parcial','metadata_parcial','indice','contador','relacion','uuid','reporte','emisor','historial','coleccion'):
    copia=deepcopy(original)
    if caso=='parcial': copia[e.TABLA_INVITACION]={'documentos':[],'indices':[]}
    if caso=='metadata_parcial': copia['__schema__']['documentos'].append({'name':e.TABLA_INVITACION})
    if caso=='indice': copia['administracion_registrocosecha']['indices']=[]
    if caso=='contador': next(d for d in copia['__schema__']['documentos'] if d['name']=='auth_user')['auto']['seq']=0
    if caso=='relacion': copia[e.TABLA_REPORTE]['documentos'][0]['responsable_id']=999
    if caso=='uuid': copia['administracion_trabajador']['documentos'][0]['qr_uuid']='no-publicar'
    if caso=='reporte': copia[e.TABLA_REPORTE]['documentos'][0]['huella']='otra'
    if caso=='emisor': copia['auth_user']['documentos'][-1]['is_active']=False
    if caso=='historial': copia['django_migrations']={'documentos':[],'indices':[]}
    if caso=='coleccion': copia.pop(e.TABLA_REPORTE)
    foto=deepcopy(copia)
    try: e.verificar_previo_0019(copia,estado,backend)
    except e.ErrorEjecucion as error: assert 'no-publicar' not in str(error)
    else: raise AssertionError('Se acepto '+caso)
    assert copia==foto
assert not {'agrokodit.settings','agrokodit.datos'} & set(sys.modules)
''')

    def test_creacion_y_conservacion_exacta_sin_contadores_o_indices_nuevos_ajenos(self):
        self.local(r'''
nuevo=loader.project_state([('administracion',e.MIGRACION_INVITACION)])
definicion=e.describir_esquema(nuevo,backend)[e.TABLA_INVITACION]
base.create_collection(e.TABLA_INVITACION)
for indice in definicion['indices']:
    base[e.TABLA_INVITACION].create_index(indice['key'],name=indice['name'],unique=indice['unique'])
base['__schema__'].insert_one(definicion['metadatos'])
despues=e.capturar_estado(base)
e.verificar_creacion_0019(original,despues,nuevo,backend)
for caso in ('indice','metadatos','cosecha','reporte','usuario','contador','extra'):
    mal=deepcopy(despues)
    if caso=='indice': mal[e.TABLA_INVITACION]['indices'][-1]['sparse']=True
    if caso=='metadatos': mal['__schema__']['documentos'][-1]['auto']={'seq':0}
    if caso=='cosecha': mal['administracion_registrocosecha']['documentos'][0]['tarifa_aplicada']=1
    if caso=='reporte': mal[e.TABLA_REPORTE]['documentos'][0]['instantanea']='cambio'
    if caso=='usuario': mal['auth_user']['documentos'][0]['is_staff']=True
    if caso=='contador': next(d for d in mal['__schema__']['documentos'] if d['name']=='auth_user')['auto']['seq']+=1
    if caso=='extra': mal['extra']={'documentos':[],'indices':[]}
    try: e.verificar_creacion_0019(original,mal,nuevo,backend)
    except e.ErrorEjecucion: pass
    else: raise AssertionError('Se acepto '+caso)
final=deepcopy(despues)
final[e.TABLA_INVITACION]['documentos']=[{'_id':'nueva'}]
e.verificar_conservacion_0019(despues,final)
final['administracion_tarifa']['documentos'][0]['precio']=999
try: e.verificar_conservacion_0019(despues,final)
except e.ErrorEjecucion: pass
else: raise AssertionError('Se cambio una tarifa')
''')

    def test_flujo_de_invitaciones_con_servicio_real_y_conexiones_por_hilo_simuladas(self):
        self.local(r'''
from administracion import invitaciones
from django.contrib.auth.models import User
class Atomica(ColeccionSimulada):
    def __init__(self): super().__init__(); self.lock=threading.Lock()
    def coincide(self,documento,filtro):
        for c,v in filtro.items():
            actual=documento.get(c)
            if isinstance(v,dict):
                if '$gt' in v and (actual is None or actual<=v['$gt']): return False
                if '$in' in v and actual not in v['$in']: return False
                if '$ne' in v and actual==v['$ne']: return False
            elif actual!=v: return False
        return True
    def find_one_and_update(self,filtro,cambios):
        with self.lock:
            anterior=self.find_one(filtro)
            if anterior is not None: self.update_one(filtro,cambios)
            return anterior
nuevo=loader.project_state([('administracion',e.MIGRACION_INVITACION)])
definicion=e.describir_esquema(nuevo,backend)[e.TABLA_INVITACION]
base.colecciones[e.TABLA_INVITACION]=Atomica()
for indice in definicion['indices']: base[e.TABLA_INVITACION].create_index(indice['key'],unique=indice['unique'])
base['__schema__'].insert_one(definicion['metadatos'])
antes_pruebas=e.capturar_estado(base)
host,usuario='cluster0.ficticio.mongodb.net','ensayo_ficticio'
auth={'authenticatedUsers':[{'user':usuario,'db':'admin'}],'authenticatedUserRoles':[{'role':'readWrite','db':e.BASE}], 'authenticatedUserPrivileges':[{'resource':{'db':e.BASE,'collection':''},'actions':['find','insert','update','createCollection','createIndex','listCollections','listIndexes']}]}
class Conexiones:
    def __init__(self): self.local=threading.local(); self.hilos=set(); self.lock=threading.Lock()
    def __getitem__(self,alias):
        assert alias=='default'
        if not hasattr(self.local,'backend'):
            b=DatabaseWrapper(e.preparar_configuracion_django(host,usuario,'ficticia')['DATABASES']['default'],alias='default')
            b.connection=base; b.ensure_connection=lambda:None; b.close=lambda:None
            b.client_connection=SimpleNamespace(admin=SimpleNamespace(command=lambda nombre,**kwargs:{'authInfo':deepcopy(auth)}))
            self.local.backend=b
            with self.lock:self.hilos.add(threading.get_ident())
        return self.local.backend
conexiones=Conexiones()
class Proxy:
    def __getattr__(self,nombre):return getattr(conexiones['default'],nombre)
emisor=User(pk=3,username='ensayo0018_administrador_'+'a'*32,is_active=True,is_staff=True)
contador=[0]
def emitir(**datos):
    contador[0]+=1
    codigo=('A' if contador[0]==1 else 'B')*43
    ahora=__import__('django.utils.timezone',fromlist=['now']).now()
    invitacion=__import__('administracion.models',fromlist=['InvitacionTrabajador']).InvitacionTrabajador(
        codigo_hash=invitaciones.huella_codigo(codigo),rut=datos['rut'],emisor=emisor,creada_en=ahora,
        vence_en=ahora+datos.get('vigencia',timedelta(hours=24)))
    fila={f.column:getattr(invitacion,f.attname) for f in invitacion._meta.concrete_fields}
    fila['creada_en']=invitaciones._fecha_mongo(fila['creada_en']); fila['vence_en']=invitaciones._fecha_mongo(fila['vence_en'])
    base[e.TABLA_INVITACION].insert_one(fila)
    return invitacion,codigo
with patch('django.db.connections',conexiones),patch.object(invitaciones,'connection',Proxy()),patch.object(invitaciones,'emitir_invitacion',side_effect=emitir),patch.object(invitaciones,'_rut_disponible'),patch.object(User.objects,'get',return_value=emisor):
    e.comprobar_invitaciones_ensayo(base,original,host,usuario)
assert len(conexiones.hilos)>=3,'Deben existir dos conexiones de trabajo ademas de la principal'
e.verificar_conservacion_0019(antes_pruebas,e.capturar_estado(base))
assert base[e.TABLA_INVITACION].count_documents({})==2
assert not settings.COSECHA_REPORTES_ACTIVOS
''')


if __name__ == '__main__':
    unittest.main()
