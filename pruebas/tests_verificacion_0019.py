"""Verificación de producción simulada: cliente limitado a lecturas y red bloqueada."""
from copy import deepcopy
from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import verificar_integracion_0016 as v
import tests_integracion_0016 as anteriores


class Verificacion0019Tests(unittest.TestCase):
    def setUp(self):
        # Composición, sin heredar/reexportar casos antiguos: no duplicar descubrimiento.
        self.anterior = anteriores.Referencia0018Tests('test_conservacion_0018_admite_jefes_y_produccion_anteriores')
        self.anterior.setUp()
        self.addCleanup(self.anterior.doCleanups)
        self.copia = self.anterior.posterior()
        self.auth = deepcopy(self.anterior.auth)
        self.origen = 'a' * 64

    def posterior(self):
        copia = deepcopy(self.copia)
        copia[v.TABLA_INVITACION] = {'documentos': [], 'indices': [
            {'name': '_id_', 'key': {'_id': 1}},
            {'name': '__primary_key__', 'key': {'id': 1}, 'unique': True},
            {'name': 'codigo_hash_1', 'key': {'codigo_hash': 1}, 'unique': True}]}
        copia['__schema__']['documentos'].append({'_id': 'meta_invitacion', 'name': v.TABLA_INVITACION,
            'fields': {c: {'type_code': t} for c, t in v.CAMPOS_INVITACION.items()}})
        meta = {d['name']: d for d in copia['__schema__']['documentos']}
        tipo = meta['django_content_type']['auto']['seq'] + 1
        copia['django_migrations']['documentos'].append({'_id': '0019', 'id': meta['django_migrations']['auto']['seq'] + 1,
            'app': 'administracion', 'name': v.MIGRACION_INVITACION, 'applied': datetime.now(timezone.utc)})
        copia['django_content_type']['documentos'].append({'_id': 'tipo_invitacion', 'id': tipo,
            'app_label': 'administracion', 'model': 'invitaciontrabajador'})
        for numero, accion in enumerate(('add', 'change', 'delete', 'view'), 1):
            copia['auth_permission']['documentos'].append({'_id': 'permiso_inv_' + accion,
                'id': meta['auth_permission']['auto']['seq'] + numero, 'content_type_id': tipo,
                'codename': accion + '_invitaciontrabajador', 'name': 'Can ' + accion + ' invitacion trabajador'})
        for tabla in v.ALTAS_0019.keys() - {'__schema__'}:
            meta[tabla]['auto']['seq'] += v.ALTAS_0019[tabla]
        return copia

    def auditar(self, copia, despues=False):
        return v.auditar(SimpleNamespace(name=v.BASE), self.auth, despues, etapa=19,
                         copia=deepcopy(copia), origen=self.origen)

    def argumentos(self, antes=True, referencia=None, guardar=None):
        return SimpleNamespace(antes=antes, despues=not antes, referencia=referencia,
                               guardar_referencia=guardar, plan=False, etapa=19)

    def correr(self, args, copia=None, auth=None, cambios=None, fallo=None):
        config = ModuleType('agrokodit.settings')
        config.DATABASES = {'default': {'ENGINE': 'djongo', 'NAME': v.BASE, 'CLIENT': {
            'host': 'mongodb+srv://cluster.ficticio.mongodb.net/agrokodit',
            'username': 'cuenta-ficticia-no-publicar', 'password': 'clave-no-publicar'}}}
        for nombre, valor in (cambios or {}).items():
            setattr(config, nombre, valor)
        cliente = self.anterior.cliente(self.copia if copia is None else copia, self.auth if auth is None else auth)
        salida = StringIO()
        with (
            patch.dict(sys.modules, {'agrokodit.settings': config}),
            patch('pymongo.MongoClient', return_value=cliente) as conectar,
            patch.dict(os.environ, {'DJANGO_SETTINGS_MODULE': ''}),
            redirect_stdout(salida),
            patch('django.core.management.call_command', side_effect=AssertionError('No ejecutar comandos Django')),
        ):
            if fallo:
                conectar.side_effect = fallo
            resultado = v.ejecutar_verificacion_0019(args)
        for secreto in ('clave-no-publicar', 'cuenta-ficticia-no-publicar', 'persona-no-publicar', 'hash-no-publicar', 'mongodb+srv://'):
            self.assertNotIn(secreto, salida.getvalue())
        return resultado, salida.getvalue(), conectar

    def test_previa_posterior_y_comparacion_conservan_todo_el_historial(self):
        original = deepcopy(self.copia)
        antes = self.auditar(self.copia)
        despues = self.auditar(self.posterior(), True)
        self.assertEqual((antes['etapa'], despues['etapa']), (18, 19))
        self.assertEqual(antes['formato'], v.FORMATO_0019)
        self.assertEqual(antes['conteos'][v.TABLA_REPORTE], 0)
        self.assertEqual(despues['conteos'][v.TABLA_INVITACION], 0)
        v.comparar(antes, despues)
        self.assertEqual(self.copia, original)

    def test_referencia_tiene_solo_huellas_sin_credenciales_ni_datos_personales(self):
        referencia = self.auditar(self.copia)
        texto = json.dumps(referencia)
        for valor in ('persona-no-publicar', 'hash-no-publicar', 'solo-ficticio', 'ubicacion-no-publicar',
                      'rut', 'password', 'username', 'codigo_hash', 'mongodb+srv://'):
            self.assertNotIn(valor, texto)
        self.assertEqual(set(referencia['archivos']), set(v.archivos_0019()))
        v.validar_referencia_0019(referencia)

    def test_cantidad_tarifa_usuario_qr_traza_jefe_pago_y_reporte_previos_no_cambian(self):
        antes = self.auditar(self.copia)
        for tabla, campo, valor in (
            ('administracion_registrocosecha', 'cantidad', 99),
            ('administracion_registrocosecha', 'tarifa_aplicada', 999),
            ('administracion_registrocosecha', 'entrega_uuid', __import__('uuid').uuid4()),
            ('administracion_tarifa', 'precio', 999),
            ('auth_user', 'password', 'distinto'),
            ('administracion_trabajador', 'qr_uuid', __import__('uuid').uuid4()),
            (v.TABLA, 'ubicacion_historica', 'otra'),
            (v.TABLA_JEFE, 'jefe_id', 2),
            ('administracion_bincuadrilla', 'tarifa_aplicada', 999),
        ):
            with self.subTest(tabla=tabla, campo=campo):
                mal = self.posterior()
                mal[tabla]['documentos'][0][campo] = valor
                with self.assertRaises(v.RevisionDetenida):
                    v.comparar(antes, self.auditar(mal, True))

    def test_no_admite_borrados_nuevas_cuentas_o_cambios_de_indices_anteriores(self):
        antes = self.auditar(self.copia)
        for caso in ('borrar', 'usuario', 'indice', 'coleccion', 'contador_auth', 'contador_cosecha'):
            with self.subTest(caso=caso):
                mal = self.posterior()
                if caso == 'borrar':
                    mal[v.TABLA_JEFE]['documentos'].clear()
                if caso == 'usuario':
                    mal['auth_user']['documentos'].append({'_id': 'otro', 'id': 2})
                if caso == 'indice':
                    mal['administracion_registrocosecha']['indices'][0]['name'] = 'cambiado'
                if caso == 'coleccion':
                    mal['ajena'] = {'documentos': [], 'indices': []}
                if caso in ('contador_auth', 'contador_cosecha'):
                    tabla = 'auth_user' if caso == 'contador_auth' else 'administracion_registrocosecha'
                    next(d for d in mal['__schema__']['documentos'] if d['name'] == tabla)['auto'] = {'seq': 999}
                with self.assertRaises(v.RevisionDetenida):
                    v.comparar(antes, self.auditar(mal, True))

    def test_casos_parciales_de_0019_detienen_sin_aceptar_estructura_a_medias(self):
        for caso in ('coleccion', 'metadata', 'migracion', 'contenido', 'permiso', 'cuenta_prematura',
                     'metadato_int', 'metadato_auto', 'duplicar_contenido', 'duplicar_historial', 'permiso_ajeno'):
            with self.subTest(caso=caso):
                mal = self.posterior()
                if caso == 'coleccion': del mal[v.TABLA_INVITACION]
                if caso == 'metadata': mal['__schema__']['documentos'].pop()
                if caso == 'migracion': mal['django_migrations']['documentos'].pop()
                if caso == 'contenido': mal['django_content_type']['documentos'].pop()
                if caso == 'permiso': mal['auth_permission']['documentos'].pop()
                if caso == 'cuenta_prematura': mal[v.TABLA_INVITACION]['documentos'].append({'_id': 'invitacion'})
                if caso == 'metadato_int': mal['__schema__']['documentos'][-1]['fields']['emisor_id']['type_code'] = 'long'
                if caso == 'metadato_auto': mal['__schema__']['documentos'][-1]['auto'] = {'seq': 0}
                if caso == 'duplicar_contenido': mal['django_content_type']['documentos'].append(deepcopy(mal['django_content_type']['documentos'][-1]))
                if caso == 'duplicar_historial': mal['django_migrations']['documentos'].append(deepcopy(mal['django_migrations']['documentos'][-1]))
                if caso == 'permiso_ajeno': mal['auth_permission']['documentos'][-1]['content_type_id'] = 1
                with self.assertRaises(v.RevisionDetenida):
                    self.auditar(mal, True)

    def test_previa_rechaza_cualquier_intento_parcial_sin_historial_0019(self):
        for caso in ('coleccion', 'metadata', 'historial', 'contenido', 'permiso'):
            mal = deepcopy(self.copia)
            posterior = self.posterior()
            if caso == 'coleccion': mal[v.TABLA_INVITACION] = posterior[v.TABLA_INVITACION]
            if caso == 'metadata': mal['__schema__']['documentos'].append(posterior['__schema__']['documentos'][-1])
            if caso == 'historial': mal['django_migrations']['documentos'].append(posterior['django_migrations']['documentos'][-1])
            if caso == 'contenido': mal['django_content_type']['documentos'].append(posterior['django_content_type']['documentos'][-1])
            if caso == 'permiso': mal['auth_permission']['documentos'].append(posterior['auth_permission']['documentos'][-1])
            with self.subTest(caso=caso), self.assertRaises(v.RevisionDetenida):
                self.auditar(mal)

    def test_indices_unicos_completos_sin_sparse_parcial_ttl_o_colacion(self):
        for campo in ('id', 'codigo_hash'):
            for caso in ('ausente', 'no_unico', 'sparse', 'parcial', 'ttl', 'colacion'):
                with self.subTest(campo=campo, caso=caso):
                    mal = self.posterior()
                    indices = mal[v.TABLA_INVITACION]['indices']
                    indice = next(i for i in indices if list(i['key']) == [campo])
                    if caso == 'ausente': indices.remove(indice)
                    if caso == 'no_unico': indice['unique'] = False
                    if caso == 'sparse': indice['sparse'] = True
                    if caso == 'parcial': indice['partialFilterExpression'] = {}
                    if caso == 'ttl': indice['expireAfterSeconds'] = 3600
                    if caso == 'colacion': indice['collation'] = {'locale': 'es'}
                    with self.assertRaises(v.RevisionDetenida):
                        self.auditar(mal, True)

    def test_tipos_long_reales_y_cambios_bson_no_se_ocultan(self):
        from bson.int64 import Int64
        self.copia['administracion_bincuadrilla']['documentos'][0]['tarifa_aplicada'] = Int64(12000)
        antes = self.auditar(self.copia)
        posterior = self.posterior()
        v.comparar(antes, self.auditar(posterior, True))
        posterior['administracion_bincuadrilla']['documentos'][0]['tarifa_aplicada'] = 12000
        with self.assertRaises(v.RevisionDetenida):
            v.comparar(antes, self.auditar(posterior, True))
        mal = deepcopy(self.copia)
        next(d for d in mal['__schema__']['documentos'] if d['name'] == 'administracion_bincuadrilla')['fields']['tarifa_aplicada']['type_code'] = 'int'
        with self.assertRaises(v.RevisionDetenida): self.auditar(mal)

    def test_solo_contadores_de_historial_contenido_y_permisos_avanzan_cantidad_exacta(self):
        antes = self.auditar(self.copia)
        for tabla in v.ALTAS_0019.keys() - {'__schema__'}:
            mal = self.posterior()
            next(d for d in mal['__schema__']['documentos'] if d['name'] == tabla)['auto']['seq'] += 1
            with self.subTest(tabla=tabla), self.assertRaises(v.RevisionDetenida):
                v.comparar(antes, self.auditar(mal, True))
        mal = self.posterior()
        mal['auth_permission']['documentos'][-1]['id'] = mal['auth_permission']['documentos'][0]['id']
        with self.assertRaises(v.RevisionDetenida): self.auditar(mal, True)

    def test_referencia_formato_origen_etapa_codigo_o_controles_incompatibles(self):
        antes, despues = self.auditar(self.copia), self.auditar(self.posterior(), True)
        for campo, valor in (('formato', v.FORMATO_0018), ('origen', 'b' * 64), ('etapa', 17),
                             ('conteos', {}), ('altas_permitidas', {}), ('contadores_django', {})):
            mal = deepcopy(antes)
            mal[campo] = valor
            with self.subTest(campo=campo), self.assertRaises(v.RevisionDetenida):
                v.comparar(mal, despues)
        mal = deepcopy(antes)
        mal['archivos'][v.MIGRACION_INVITACION] = 'b' * 64
        with self.assertRaises(v.RevisionDetenida): v.comparar(mal, despues)

    def test_cli_solo_lee_y_guarda_referencia_explicita_sin_sobrescribir(self):
        original = deepcopy(self.copia)
        with TemporaryDirectory() as carpeta:
            ruta = str(Path(carpeta) / 'referencia.json')
            self.assertEqual(self.correr(self.argumentos())[0], 0)
            self.assertFalse(Path(ruta).exists())
            args = self.argumentos(guardar=ruta)
            args.plan = True
            codigo, salida, _ = self.correr(args)
            self.assertEqual(codigo, 0, salida)
            self.assertIn('Plan esperado:', salida)
            contenido = Path(ruta).read_bytes()
            v.validar_referencia_0019(json.loads(contenido))
            codigo, _, conectar = self.correr(args)
            self.assertEqual(codigo, 1)
            conectar.assert_not_called()
            self.assertEqual(Path(ruta).read_bytes(), contenido)
            codigo, salida, _ = self.correr(self.argumentos(False, referencia=ruta), self.posterior())
            self.assertEqual(codigo, 0, salida)
            self.assertIn('0019 registrada', salida)
            self.assertEqual(Path(ruta).read_bytes(), contenido)
        self.assertEqual(self.copia, original)
        self.assertNotIn('agrokodit.settings', sys.modules)

    def test_flags_destino_alias_y_routers_bloquean_antes_de_conectar(self):
        for bandera in ('INVITACIONES_ACTIVAS', 'AUTORREGISTRO_ACTIVO', 'COSECHA_REPORTES_ACTIVOS'):
            for valor in (True, '0', None):
                with self.subTest(bandera=bandera, valor=valor):
                    codigo, _, conectar = self.correr(self.argumentos(), cambios={bandera: valor})
                    self.assertEqual(codigo, 2)
                    conectar.assert_not_called()
        for bases in (
            {'default': {'ENGINE': 'djongo', 'NAME': 'agrokodit_ensayo'}},
            {'default': {'ENGINE': 'sqlite', 'NAME': v.BASE}},
            {'default': {}, 'otra': {}},
        ):
            codigo, _, conectar = self.correr(self.argumentos(), cambios={'DATABASES': bases})
            self.assertEqual(codigo, 2)
            conectar.assert_not_called()
        for cambios in ({'DATABASE_ROUTERS': ['otro']}, {'AUTH_USER_MODEL': 'otra.Persona'}):
            codigo, _, conectar = self.correr(self.argumentos(), cambios=cambios)
            self.assertEqual(codigo, 2)
            conectar.assert_not_called()

    def test_identidad_roles_y_privilegios_ajenos_impiden_leer_documentos(self):
        for caso in ('usuario', 'rol', 'recurso', 'sin_privilegios'):
            auth = deepcopy(self.auth)
            if caso == 'usuario': auth['authenticatedUsers'][0]['user'] = 'otra'
            if caso == 'rol': auth['authenticatedUserRoles'].append({'role': 'read', 'db': 'otra'})
            if caso == 'recurso': auth['authenticatedUserPrivileges'][0]['resource']['db'] = 'otra'
            if caso == 'sin_privilegios': auth['authenticatedUserPrivileges'] = []
            with self.subTest(caso=caso), patch.object(v, 'capturar_estado') as leer:
                self.assertEqual(self.correr(self.argumentos(), auth=auth)[0], 2)
                leer.assert_not_called()

    def test_referencia_previa_de_0018_o_incompleta_no_abre_conexion(self):
        with TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / 'anterior.json'
            antigua = self.anterior.auditar(self.anterior.copia)
            for datos in (antigua, {}, {'base': v.BASE}):
                ruta.write_text(json.dumps(datos), encoding='utf-8')
                codigo, _, conectar = self.correr(self.argumentos(False, referencia=str(ruta)), self.posterior())
                self.assertEqual(codigo, 1)
                conectar.assert_not_called()
            ruta.write_text('{', encoding='utf-8')
            codigo, _, conectar = self.correr(self.argumentos(False, referencia=str(ruta)))
            self.assertEqual(codigo, 2)
            conectar.assert_not_called()

    def test_conflictos_y_lecturas_inestables_no_guardan_referencia(self):
        with TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / 'referencia.json'
            parcial = deepcopy(self.copia)
            parcial[v.TABLA_INVITACION] = {'documentos': [], 'indices': []}
            self.assertEqual(self.correr(self.argumentos(guardar=str(ruta)), parcial)[0], 1)
            self.assertFalse(ruta.exists())
            with patch.object(v, 'capturar_estado', side_effect=[deepcopy(self.copia), {}]):
                self.assertEqual(self.correr(self.argumentos(guardar=str(ruta)))[0], 2)
            self.assertFalse(ruta.exists())

    def test_cli_rechaza_migrar_escribir_y_postverificacion_sin_referencia(self):
        for bandera in ('--ejecutar', '--fake', '--solo-0019', '--migrate', '--database'):
            with patch.object(sys, 'argv', ['verificador', '--etapa', '19', '--antes', bandera]), patch('sys.stderr', StringIO()):
                with self.assertRaises(SystemExit): v.main()
        codigo, _, conectar = self.correr(self.argumentos(False))
        self.assertEqual(codigo, 1)
        conectar.assert_not_called()
        with patch.object(sys, 'argv', ['verificador', '--etapa', '19', '--antes']), patch.object(v, 'ejecutar_verificacion_0019', return_value=0) as ejecutar:
            self.assertEqual(v.main(), 0)
            ejecutar.assert_called_once()

    def test_excepciones_del_servidor_no_muestran_credenciales(self):
        from pymongo.errors import OperationFailure
        for error in (OperationFailure('clave-no-publicar', code=18), OperationFailure('mongodb+srv://secreto', code=13),
                      RuntimeError('persona-no-publicar')):
            codigo, salida, _ = self.correr(self.argumentos(), fallo=error)
            self.assertEqual(codigo, 2)
            self.assertIn('NO SE PUDO VERIFICAR:', salida)

    def test_campos_indices_y_permisos_djongo_reales_sin_base_ni_red(self):
        codigo = r'''
import asyncio,sys
asyncio.set_event_loop(asyncio.new_event_loop())
from unittest.mock import patch
with patch('socket.socket.connect',side_effect=AssertionError('Sin red')),patch('socket.create_connection',side_effect=AssertionError('Sin red')),patch('socket.getaddrinfo',side_effect=AssertionError('Sin DNS')),patch('pymongo.MongoClient',side_effect=AssertionError('Sin Atlas')):
    from django.conf import settings
    settings.configure(SECRET_KEY='solo-local',DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}},INSTALLED_APPS=['django.contrib.auth','django.contrib.contenttypes','administracion'])
    import django
    django.setup()
    from django.db.migrations.loader import MigrationLoader
    from django.contrib.auth.management import _get_builtin_permissions
    from djongo.base import DatabaseWrapper
    from administracion.models import InvitacionTrabajador
    import verificar_integracion_0016 as v
    backend=DatabaseWrapper({'ENGINE':'djongo','NAME':'solo_simulado'},alias='solo_simulado')
    loader=MigrationLoader(None)
    historico=loader.project_state([('administracion',v.MIGRACION_INVITACION)]).apps.get_model('administracion','InvitacionTrabajador')
    with patch.object(backend,'ensure_connection',side_effect=AssertionError('Sin conexion')):
        for modelo in (historico,InvitacionTrabajador):
            tipos={f.column:f.db_type(backend) for f in modelo._meta.concrete_fields}
            assert tipos==v.CAMPOS_INVITACION,tipos
            assert modelo._meta.pk.unique and modelo._meta.get_field('codigo_hash').unique
            assert modelo._meta.get_field('emisor').db_index is False
        for nombre in ('0015_cuadrillas','0016_trazabilidad_cosecha','0017_asignacion_jefe_cuadrilla','0018_reporte_jornada','0019_invitacion_trabajador'):
            bin=loader.project_state([('administracion',nombre)]).apps.get_model('administracion','BinCuadrilla')
            assert bin._meta.get_field('tarifa_aplicada').db_type(backend)=='long'
    assert set(_get_builtin_permissions(InvitacionTrabajador._meta))=={(a+'_invitaciontrabajador','Can '+a+' invitacion trabajador') for a in ('add','change','delete','view')}
    assert not {'agrokodit.settings','agrokodit.datos'} & set(sys.modules)
'''
        resultado = subprocess.run([sys.executable, '-B', '-c', codigo], capture_output=True, text=True)
        self.assertEqual(resultado.returncode, 0, resultado.stderr[-3000:])


if __name__ == '__main__':
    unittest.main()
