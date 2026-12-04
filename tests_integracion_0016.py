"""Pruebas sin conexión ni configuración de producción."""
from copy import deepcopy
from contextlib import redirect_stdout
from io import StringIO
import json
import os
import sys
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock
import verificar_integracion_0016 as verificador
from verificar_integracion_0016 import comparar, uuids_validos, RevisionDetenida, TABLA, BASE, normalizar, huella_indices


class Referencia0016Tests(unittest.TestCase):
    def setUp(self):
        self.antes = {'base': BASE, 'etapa': 15, 'filas': {'administracion_registrocosecha': {'hashid': 'hashdatos'}, '__schema__': {'meta': 'huella'}, 'django_migrations': {'vieja': 'huella'}},
            'conteos': {'administracion_registrocosecha': 1, '__schema__': 1, 'django_migrations': 15},
            'indices': {'administracion_registrocosecha': 'indice', '__schema__': 'indice', 'django_migrations': 'indice'}, 'contadores_django': {'django_migrations': 15}}
        self.despues = deepcopy(self.antes)
        self.despues['etapa'] = 16
        self.despues['filas'][TABLA] = {}
        self.despues['filas']['__schema__']['nueva'] = 'huella'
        self.despues['filas']['django_migrations']['nueva'] = 'huella'
        self.despues['conteos'].update({TABLA: 0, '__schema__': 2, 'django_migrations': 16})
        self.despues['contadores_django']['django_migrations'] = 16

    def test_conservacion_permite_solo_las_adiciones_previstas(self):
        comparar(self.antes, self.despues)

    def test_cambio_de_cosecha_o_uuid_se_rechaza(self):
        self.despues['filas']['administracion_registrocosecha']['hashid'] = 'cambio'
        with self.assertRaises(RevisionDetenida): comparar(self.antes, self.despues)

    def test_borrado_de_cosecha_se_rechaza(self):
        self.despues['filas']['administracion_registrocosecha'].clear()
        with self.assertRaises(RevisionDetenida): comparar(self.antes, self.despues)

    def test_cambio_de_indice_se_rechaza(self):
        self.despues['indices']['administracion_registrocosecha'] = 'otro'
        with self.assertRaises(RevisionDetenida): comparar(self.antes, self.despues)

    def test_orden_de_indice_compuesto_no_se_pierde(self):
        self.assertNotEqual(huella_indices([{'key': {'trabajador': 1, 'fecha': 1}}]),
                            huella_indices([{'key': {'fecha': 1, 'trabajador': 1}}]))

    def test_incremento_de_cosechas_exige_nueva_referencia(self):
        self.despues['conteos']['administracion_registrocosecha'] = 2
        with self.assertRaises(RevisionDetenida): comparar(self.antes, self.despues)

    def test_no_se_permite_aplicar_otra_migracion_adicional(self):
        self.despues['conteos']['django_migrations'] = 17
        with self.assertRaises(RevisionDetenida): comparar(self.antes, self.despues)

    def test_uuid_logico_duplicado_en_formatos_distintos(self):
        clave = uuid.uuid4()
        with self.assertRaises(RevisionDetenida): uuids_validos([{'uuid': clave}, {'uuid': clave.hex}], 'uuid')

    def test_uuid_ausente_o_invalido(self):
        for valor in ({}, {'uuid': 'invalido'}):
            with self.assertRaises(RevisionDetenida): uuids_validos([valor], 'uuid')

    def test_no_se_omiten_contadores_de_cosechas(self):
        documento = {'name': 'administracion_registrocosecha', 'auto': {'seq': 6}}
        self.assertEqual(normalizar('__schema__', documento), documento)

    def test_contador_django_puede_avanzar_sin_ocultar_campos(self):
        self.assertEqual(normalizar('__schema__', {'name': 'django_migrations', 'auto': {'seq': 33, 'field_names': ['id']}}),
            {'name': 'django_migrations', 'auto': {'field_names': ['id']}})


class Referencia0017Tests(unittest.TestCase):
    def setUp(self):
        self.bloqueos = []
        for ruta in ('socket.socket.connect', 'socket.create_connection', 'socket.getaddrinfo'):
            bloqueo = patch(ruta, side_effect=AssertionError('Sin red'))
            bloqueo.start()
            self.addCleanup(bloqueo.stop)
        tablas = set(verificador.CAMPOS) | verificador.NUEVAS | {
            '__schema__', 'django_migrations', 'auth_user', 'administracion_predio',
            'administracion_huerto', 'administracion_cuartel', 'administracion_tarifa', verificador.TABLA}
        self.copia = {t: {'documentos': [], 'indices': []} for t in tablas}
        self.metadata = []
        for tabla in tablas - {'__schema__', 'django_migrations'}:
            campos = {c: {'type_code': tipo} for c, (_, tipo) in verificador.CAMPOS.get(tabla, {}).items()}
            self.metadata.append({'_id': tabla, 'name': tabla, 'fields': campos})
        traza = next(d for d in self.metadata if d['name'] == verificador.TABLA)
        traza['fields'] = {c: {'type_code': tipo} for c, tipo in {
            'entrega_uuid': 'string', 'recibida_en': 'date', 'planillera_identificador': 'long',
            'ubicacion_historica': 'string', 'estado': 'string'}.items()}
        for tabla, campo in [('administracion_registrocosecha', 'entrega_uuid'), ('administracion_trabajador', 'qr_uuid'), (verificador.TABLA, 'entrega_uuid')]:
            self.copia[tabla]['indices'].append({'name': 'unico', 'key': {campo: 1}, 'unique': True})
        for tabla in verificador.NUEVAS:
            campo = 'trabajador_id' if tabla.endswith('miembrocuadrilla') else 'id'
            self.copia[tabla]['indices'].append({'name': 'pk', 'key': {campo: 1}, 'unique': True})
        self.copia['administracion_registrocosecha']['indices'].append(
            {'name': 'jornada', 'key': {'jornada_cuadrilla_id': 1}})
        for tabla, campos in {
            'administracion_trabajador': [('usuario_id', True)],
            'administracion_huerto': [('predio_id', False)],
            'administracion_cuartel': [('huerto_id', False)],
            'administracion_registrocosecha': [('trabajador_id', False), ('cuartel_id', False), ('tarifa_id', False)],
            'administracion_cuadrilla': [('cuartel_id', False), ('planillera_id', False)],
            'administracion_miembrocuadrilla': [('cuadrilla_id', False)],
            'administracion_jornadacuadrilla': [('cuadrilla_id', False), ('cerrada_por_id', False)],
            'administracion_bincuadrilla': [('jornada_id', False), ('planillera_id', False)],
        }.items():
            for campo, unico in campos:
                self.copia[tabla]['indices'].insert(0, {'name': campo, 'key': {campo: 1}, 'unique': unico})
        self.copia['__schema__']['documentos'] = self.metadata
        clave = uuid.uuid4()
        self.copia['auth_user']['documentos'] = [{'_id': 'usuario', 'id': 1}]
        self.copia['administracion_trabajador']['documentos'] = [
            {'_id': 'trabajador', 'rut': 'solo-ficticio', 'usuario_id': 1, 'cuartel_asignado_id': 1, 'qr_uuid': uuid.uuid4()}]
        self.copia['administracion_cuartel']['documentos'] = [{'_id': 'cuartel', 'id': 1}]
        self.copia['administracion_tarifa']['documentos'] = [{'_id': 'tarifa', 'id': 1}]
        self.copia['administracion_registrocosecha']['documentos'] = [
            {'_id': 'cosecha', 'entrega_uuid': clave, 'trabajador_id': 'solo-ficticio', 'cuartel_id': 1, 'tarifa_id': 1}]
        self.copia[verificador.TABLA]['documentos'] = [
            {'_id': 'traza-previa', 'entrega_uuid': clave, 'estado': 'CONFIRMADO', 'planillera_identificador': 1}]
        rutas = Path(__file__).parent / 'administracion/migrations'
        self.copia['django_migrations']['documentos'] = [{'_id': p.stem, 'app': 'administracion', 'name': p.stem}
            for p in rutas.glob('*.py') if p.stem[:4].isdigit() and int(p.stem[:4]) <= 16]

    def auditar(self, copia, despues=False, etapa=17):
        with patch.object(verificador, 'capturar_estado', return_value=deepcopy(copia)), \
                patch.object(verificador, 'permisos_limitados', return_value=True):
            return verificador.auditar(SimpleNamespace(name=BASE), {}, despues, etapa=etapa)

    def posterior(self):
        copia = deepcopy(self.copia)
        copia[verificador.TABLA_JEFE] = {'documentos': [], 'indices': [
            {'name': 'pk', 'key': {'cuadrilla_id': 1}, 'unique': True},
            {'name': 'jefe', 'key': {'jefe_id': 1}}]}
        copia['__schema__']['documentos'].append({'_id': 'jefe', 'name': verificador.TABLA_JEFE,
            'fields': {'cuadrilla_id': {'type_code': 'string'}, 'jefe_id': {'type_code': 'int'}}})
        copia['django_migrations']['documentos'].append({'_id': '0017', 'app': 'administracion', 'name': verificador.MIGRACION_JEFE})
        return copia

    def test_0017_compara_referencia_actual_con_trazas_anteriores(self):
        antes = self.auditar(self.copia)
        despues = self.auditar(self.posterior(), despues=True)
        self.assertEqual((antes['etapa'], despues['etapa']), (16, 17))
        self.assertEqual(antes['conteos'][verificador.TABLA], 1)
        comparar(antes, despues)

    def test_no_admite_cambios_en_trazas_o_registros_anteriores(self):
        antes = self.auditar(self.copia)
        mal = self.posterior()
        mal[verificador.TABLA]['documentos'][0]['estado'] = 'ALTERADO'
        with self.assertRaises(RevisionDetenida):
            comparar(antes, self.auditar(mal, despues=True))

    def test_rechaza_esquemas_parciales_indices_incorrectos_y_asignaciones_prematuras(self):
        for caso in ('antes', 'sin_indice', 'jefe_unico', 'datos'):
            with self.subTest(caso=caso):
                mal = self.posterior()
                if caso == 'sin_indice': mal[verificador.TABLA_JEFE]['indices'] = []
                if caso == 'jefe_unico': mal[verificador.TABLA_JEFE]['indices'][1]['unique'] = True
                if caso == 'datos': mal[verificador.TABLA_JEFE]['documentos'].append({'_id': 'prematuro'})
                with self.assertRaises(RevisionDetenida):
                    self.auditar(mal, despues=caso != 'antes')

    def test_0016_conserva_su_restriccion_anterior_sin_regresiones(self):
        with self.assertRaises(RevisionDetenida):
            self.auditar(self.copia, despues=True, etapa=16)

    def test_inspeccion_informa_indice_faltante_y_bloquea_referencia_para_migrar(self):
        self.copia['administracion_registrocosecha']['indices'].pop()
        copia = deepcopy(self.copia)
        resultado = self.auditar(self.copia)
        self.assertEqual(resultado['indice_jornada']['estado'], 'ausente')
        self.assertFalse(resultado['indices_previos_verificados'])
        propuesta = resultado['correccion_propuesta_no_ejecutada']
        self.assertEqual(propuesta['base'], BASE)
        self.assertEqual(propuesta['clave'], [('jornada_cuadrilla_id', 1)])
        self.assertEqual(propuesta['opciones'], {'name': 'registrocosecha_jornada_cuadrilla_idx', 'unique': False, 'sparse': False})
        self.assertTrue(propuesta['requiere_autorizacion'])
        self.assertEqual(propuesta['documentos_a_modificar'], 0)
        self.assertEqual(copia, self.copia)
        with self.assertRaises(RevisionDetenida):
            verificador.exigir_referencia_apta(resultado)
        with self.assertRaises(RevisionDetenida):
            self.auditar(self.posterior(), despues=True)

    def test_detecta_indice_unico_sparse_o_filtrado_sin_reemplazarlo(self):
        for opciones in ({'unique': True}, {'sparse': True}, {'partialFilterExpression': {}}):
            with self.subTest(opciones=opciones):
                indice = {'key': {'jornada_cuadrilla_id': 1}, **opciones}
                self.assertEqual(verificador.estado_indice_jornada([indice])['estado'], 'incompatible')

    def test_informa_otros_indices_de_relaciones_faltantes_y_bloquea_el_plan(self):
        self.copia['administracion_huerto']['indices'] = []
        resultado = self.auditar(self.copia)
        self.assertEqual(resultado['indices_relaciones_pendientes'], [
            {'coleccion': 'administracion_huerto', 'campo': 'predio_id', 'unico': False}])
        with self.assertRaises(RevisionDetenida):
            verificador.exigir_referencia_apta(resultado)

    def test_rechaza_cambio_del_archivo_0017_despues_de_la_referencia(self):
        antes = self.auditar(self.copia)
        despues = self.auditar(self.posterior(), despues=True)
        despues['huella_migracion_0017'] = 'distinta'
        with self.assertRaises(RevisionDetenida):
            comparar(antes, despues)

    def test_relaciones_huerfanas_o_trazas_confirmadas_sin_cosecha_se_rechazan(self):
        for tabla, campo, valor in (('administracion_trabajador', 'usuario_id', 999),
                                    ('administracion_registrocosecha', 'trabajador_id', 'ajeno'),
                                    (verificador.TABLA, 'entrega_uuid', uuid.uuid4()),
                                    (verificador.TABLA, 'planillera_identificador', 999)):
            with self.subTest(tabla=tabla, campo=campo):
                mal = deepcopy(self.copia)
                mal[tabla]['documentos'][0][campo] = valor
                with self.assertRaises(RevisionDetenida):
                    self.auditar(mal)

    def test_traza_recibida_se_informa_sin_borrarla_ni_inventar_una_cosecha(self):
        self.copia[verificador.TABLA]['documentos'][0].update(estado='RECIBIDO', entrega_uuid=uuid.uuid4())
        original = deepcopy(self.copia)
        resultado = self.auditar(self.copia)
        self.assertEqual(resultado['relaciones_actuales']['trazas_recibidas_pendientes'], 1)
        self.assertEqual(self.copia, original)


class Referencia0018Tests(unittest.TestCase):
    """Datos ficticios en memoria; el cliente de pruebas rechaza cualquier escritura."""
    def setUp(self):
        Referencia0017Tests.setUp(self)
        self.copia = Referencia0017Tests.posterior(self)
        bloqueo = patch('pymongo.MongoClient', side_effect=AssertionError('Atlas prohibido'))
        bloqueo.start(); self.addCleanup(bloqueo.stop)
        self.origen = 'a' * 64
        self.auth = {'authenticatedUsers': [{'user': 'cuenta-ficticia-no-publicar', 'db': 'admin'}],
            'authenticatedUserRoles': [{'role': 'readWrite', 'db': BASE}],
            'authenticatedUserPrivileges': [{'resource': {'db': BASE, 'collection': ''}, 'actions': [
                'find', 'insert', 'update', 'remove', 'listCollections', 'listIndexes', 'createCollection', 'createIndex', 'dropCollection']}]}
        self.copia['__schema__']['indices'] = [{'name': 'name_1', 'key': {'name': 1}, 'unique': True},
                                              {'name': 'auto_1', 'key': {'auto': 1}}]
        self.copia['auth_user']['documentos'][0].update(username='persona-no-publicar', password='hash-no-publicar', is_staff=True)
        self.copia['administracion_predio']['documentos'] = [{'_id': 'predio', 'id': 1, 'nombre': 'ubicacion-no-publicar'}]
        self.copia['administracion_huerto']['documentos'] = [{'_id': 'huerto', 'id': 1, 'predio_id': 1}]
        self.copia['administracion_cuartel']['documentos'][0]['huerto_id'] = 1
        self.copia['administracion_tarifa']['documentos'][0]['precio'] = 600
        self.copia['administracion_registrocosecha']['documentos'][0].update(cantidad=2, tarifa_aplicada=600, unidad_aplicada='CAPACHO')
        grupo, jornada, bin_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        self.copia['administracion_cuadrilla']['documentos'] = [{'_id': 'grupo', 'id': grupo, 'cuartel_id': 1, 'planillera_id': 1}]
        self.copia['administracion_miembrocuadrilla']['documentos'] = [{'_id': 'miembro', 'trabajador_id': 'solo-ficticio', 'cuadrilla_id': grupo}]
        self.copia['administracion_jornadacuadrilla']['documentos'] = [{'_id': 'jornada', 'id': jornada, 'cuadrilla_id': grupo, 'cerrada_por_id': 1}]
        self.copia['administracion_bincuadrilla']['documentos'] = [{'_id': 'bin', 'id': bin_id, 'jornada_id': jornada, 'planillera_id': 1, 'tarifa_aplicada': 12000}]
        self.copia[verificador.TABLA_JEFE]['documentos'] = [{'_id': 'jefe', 'cuadrilla_id': grupo, 'jefe_id': 1}]
        tipos = {
            'administracion_cuadrilla': dict(id='string', nombre='string', modalidad_pago='string', cuartel_id='int', planillera_id='int'),
            'administracion_miembrocuadrilla': dict(trabajador_id='string', cuadrilla_id='string'),
            'administracion_jornadacuadrilla': dict(id='string', fecha='date', modalidad_pago='string', cerrada_en='date', bloqueo='string', cuadrilla_id='string', cerrada_por_id='int'),
            'administracion_bincuadrilla': dict(id='string', registrada_en='date', tarifa_aplicada='long', jornada_id='string', planillera_id='int'),
            'django_migrations': dict(id='int', app='string', name='string', applied='date'),
            'auth_permission': dict(id='int', name='string', content_type_id='int', codename='string'),
            'django_content_type': dict(id='int', app_label='string', model='string'),
        }
        self.copia['django_migrations']['documentos'].append({'_id': 'auth', 'app': 'auth', 'name': '0001_initial'})
        for numero, fila in enumerate(self.copia['django_migrations']['documentos'], 1): fila['id'] = numero
        self.copia['auth_permission'] = {'documentos': [{'_id': 'permiso', 'id': 1, 'content_type_id': 1, 'codename': 'view_user', 'name': 'Can view user'}], 'indices': []}
        self.copia['django_content_type'] = {'documentos': [{'_id': 'contenido', 'id': 1, 'app_label': 'auth', 'model': 'user'}], 'indices': []}
        metadata = self.copia['__schema__']['documentos']
        for tabla, campos in tipos.items():
            definicion = next((d for d in metadata if d['name'] == tabla), None)
            if definicion is None:
                definicion = {'_id': tabla, 'name': tabla}; metadata.append(definicion)
            definicion['fields'] = {c: {'type_code': t} for c, t in campos.items()}
            if tabla in ('django_migrations', 'auth_permission', 'django_content_type'):
                definicion['auto'] = {'field_names': ['id'], 'seq': len(self.copia[tabla]['documentos'])}
                self.copia[tabla]['indices'].append({'name': 'id_pk', 'key': {'id': 1}, 'unique': True})

    def posterior(self):
        from datetime import datetime, timezone
        copia = deepcopy(self.copia)
        copia[verificador.TABLA_REPORTE] = {'documentos': [], 'indices': [
            {'name': '_id_', 'key': {'_id': 1}}, {'name': '__primary_key__', 'key': {'jornada_id': 1}, 'unique': True}]}
        copia['__schema__']['documentos'].append({'_id': 'meta_reporte', 'name': verificador.TABLA_REPORTE,
            'fields': {c: {'type_code': t} for c, t in verificador.CAMPOS_REPORTE.items()}})
        copia['django_migrations']['documentos'].append({'_id': '0018', 'id': len(copia['django_migrations']['documentos']) + 1,
            'app': 'administracion', 'name': verificador.MIGRACION_REPORTE, 'applied': datetime.now(timezone.utc)})
        copia['django_content_type']['documentos'].append({'_id': 'tipo_reporte', 'id': 2, 'app_label': 'administracion', 'model': 'reportejornada'})
        for n, accion in enumerate(('add', 'change', 'delete', 'view'), 2):
            copia['auth_permission']['documentos'].append({'_id': 'permiso_' + accion, 'id': n, 'content_type_id': 2,
                'codename': accion + '_reportejornada', 'name': 'Can ' + accion + ' reporte jornada'})
        for tabla in ('django_migrations', 'auth_permission', 'django_content_type'):
            next(d for d in copia['__schema__']['documentos'] if d['name'] == tabla)['auto']['seq'] += verificador.ALTAS_0018[tabla]
        return copia

    def auditar(self, copia, despues=False):
        return verificador.auditar(SimpleNamespace(name=BASE), self.auth, despues, etapa=18, copia=deepcopy(copia), origen=self.origen)

    def test_conservacion_0018_admite_jefes_y_produccion_anteriores(self):
        antes, despues = self.auditar(self.copia), self.auditar(self.posterior(), True)
        comparar(antes, despues)
        self.assertEqual((antes['etapa'], despues['etapa']), (17, 18))
        self.assertEqual(despues['conteos'][verificador.TABLA_REPORTE], 0)
        self.assertEqual(antes['conteos'][verificador.TABLA_JEFE], 1)
        self.assertEqual(set(antes['archivos']), set(despues['archivos']))

    def test_referencia_no_contiene_documentos_identificadores_ni_secretos(self):
        contenido = json.dumps(self.auditar(self.copia))
        for dato in ('persona-no-publicar', 'hash-no-publicar', 'ubicacion-no-publicar', 'solo-ficticio',
                     'cuenta-ficticia-no-publicar', str(self.copia['administracion_registrocosecha']['documentos'][0]['entrega_uuid'])):
            self.assertNotIn(dato, contenido)

    def test_cambio_cantidad_tarifa_usuario_qr_jefe_y_pagos_se_rechaza(self):
        antes = self.auditar(self.copia)
        for tabla, campo, valor in [('administracion_registrocosecha', 'cantidad', 3),
                ('administracion_registrocosecha', 'tarifa_aplicada', 1000), ('administracion_tarifa', 'precio', 900),
                ('auth_user', 'is_staff', False), ('auth_user', 'password', 'otro-hash'),
                ('administracion_trabajador', 'qr_uuid', uuid.uuid4()), ('administracion_bincuadrilla', 'tarifa_aplicada', 1),
                ('administracion_jornadacuadrilla', 'modalidad_pago', 'INDIVIDUAL'),
                (verificador.TABLA_JEFE, 'dato', 'cambio'), (verificador.TABLA, 'ubicacion_historica', 'otra')]:
            with self.subTest(tabla=tabla, campo=campo):
                mal = self.posterior(); mal[tabla]['documentos'][0][campo] = valor
                with self.assertRaises(RevisionDetenida): comparar(antes, self.auditar(mal, True))

    def test_eliminaciones_altas_ajenas_indices_y_contadores_se_rechazan(self):
        antes = self.auditar(self.copia)
        for caso in ('borrado', 'usuario_nuevo', 'permiso_ajeno', 'tipo_ajeno', 'coleccion', 'indice', 'contador', 'otra_migracion'):
            with self.subTest(caso=caso):
                mal = self.posterior()
                if caso == 'borrado': mal[verificador.TABLA]['documentos'].clear()
                if caso == 'usuario_nuevo': mal['auth_user']['documentos'].append({'_id': 'otro', 'id': 99})
                if caso == 'permiso_ajeno': mal['auth_permission']['documentos'].append({'_id': 'ajeno', 'id': 99, 'content_type_id': 1})
                if caso == 'tipo_ajeno': mal['django_content_type']['documentos'].append({'_id': 'ajeno', 'id': 99})
                if caso == 'coleccion': mal['coleccion_extra'] = {'documentos': [], 'indices': []}
                if caso == 'indice': mal['auth_user']['indices'].append({'name': 'nuevo', 'key': {'email': 1}})
                if caso == 'contador': next(d for d in mal['__schema__']['documentos'] if d['name'] == 'auth_permission')['auto']['seq'] += 1
                if caso == 'otra_migracion': mal['django_migrations']['documentos'].append({'_id': 'otra', 'id': 99, 'app': 'otra', 'name': '0001_initial'})
                with self.assertRaises(RevisionDetenida): comparar(antes, self.auditar(mal, True))

    def test_fallos_parciales_e_indices_sparse_filtrados_o_no_unicos(self):
        for caso in ('parcial_antes', 'sin_tabla', 'sin_metadata', 'sin_historial', 'sin_contenido', 'sin_permiso',
                     'permiso_incorrecto', 'metadatos', 'contador_propio', 'datos', 'sin_indice', 'no_unico', 'sparse', 'filtrado', 'indice_extra'):
            with self.subTest(caso=caso):
                mal = self.posterior()
                if caso == 'sin_tabla': mal.pop(verificador.TABLA_REPORTE)
                if caso == 'sin_metadata': mal['__schema__']['documentos'] = [d for d in mal['__schema__']['documentos'] if d['name'] != verificador.TABLA_REPORTE]
                if caso == 'sin_historial': mal['django_migrations']['documentos'] = [d for d in mal['django_migrations']['documentos'] if d.get('name') != verificador.MIGRACION_REPORTE]
                if caso == 'sin_contenido': mal['django_content_type']['documentos'].pop()
                if caso == 'sin_permiso': mal['auth_permission']['documentos'].pop()
                if caso == 'permiso_incorrecto': mal['auth_permission']['documentos'][-1]['name'] = 'otro'
                if caso == 'metadatos': mal['__schema__']['documentos'][-1]['fields']['responsable_id']['type_code'] = 'string'
                if caso == 'contador_propio': mal['__schema__']['documentos'][-1]['auto'] = {'seq': 0}
                if caso == 'datos': mal[verificador.TABLA_REPORTE]['documentos'].append({'_id': 'reporte'})
                if caso == 'sin_indice': mal[verificador.TABLA_REPORTE]['indices'].pop()
                if caso == 'no_unico': mal[verificador.TABLA_REPORTE]['indices'][-1]['unique'] = False
                if caso == 'sparse': mal[verificador.TABLA_REPORTE]['indices'][-1]['sparse'] = True
                if caso == 'filtrado': mal[verificador.TABLA_REPORTE]['indices'][-1]['partialFilterExpression'] = {}
                if caso == 'indice_extra': mal[verificador.TABLA_REPORTE]['indices'].append({'name': 'extra', 'key': {'estado': 1}})
                with self.assertRaises(RevisionDetenida): self.auditar(mal, caso != 'parcial_antes')

    def test_relaciones_historial_e_indices_anteriores_incompletos_bloquean(self):
        for caso in ('relacion', 'uuid', 'duplicado', 'jornada_indice', 'jefe_indice', 'cuadrilla_metadata', 'contador', 'historial_duplicado', 'auth'):
            with self.subTest(caso=caso):
                mal = deepcopy(self.copia)
                if caso == 'relacion': mal[verificador.TABLA_JEFE]['documentos'][0]['jefe_id'] = 99
                if caso == 'uuid': mal['administracion_registrocosecha']['documentos'][0]['entrega_uuid'] = 'invalido'
                if caso == 'duplicado': mal['administracion_trabajador']['documentos'].append(dict(mal['administracion_trabajador']['documentos'][0], _id='otro'))
                if caso == 'jornada_indice': mal['administracion_registrocosecha']['indices'] = [i for i in mal['administracion_registrocosecha']['indices'] if i['key'] != {'jornada_cuadrilla_id': 1}]
                if caso == 'jefe_indice': mal[verificador.TABLA_JEFE]['indices'][1]['unique'] = True
                if caso == 'cuadrilla_metadata': next(d for d in mal['__schema__']['documentos'] if d['name'] == 'administracion_cuadrilla')['fields'] = {}
                if caso == 'contador': next(d for d in mal['__schema__']['documentos'] if d['name'] == 'auth_permission')['auto']['seq'] = 0
                if caso == 'historial_duplicado': mal['django_migrations']['documentos'].append(dict(mal['django_migrations']['documentos'][0], _id='duplicada'))
                if caso == 'auth': mal['django_migrations']['documentos'] = [d for d in mal['django_migrations']['documentos'] if d['app'] != 'auth']
                with self.assertRaises(RevisionDetenida): self.auditar(mal)

    def test_referencia_otro_origen_etapa_codigo_o_formato_no_se_acepta(self):
        antes, despues = self.auditar(self.copia), self.auditar(self.posterior(), True)
        for campo, valor in [('origen', 'b' * 64), ('base', 'agrokodit_ensayo'), ('etapa', 16), ('formato', 'otro'),
                             ('archivos', {'otra': 'b' * 64}), ('filas', {}), ('altas_permitidas', {})]:
            with self.subTest(campo=campo):
                mal = deepcopy(antes); mal[campo] = valor
                with self.assertRaises(RevisionDetenida): comparar(mal, despues)

    def test_hash_conserva_tipos_bson_y_orden_del_indice(self):
        from bson.int64 import Int64
        self.assertNotEqual(verificador.huella_0018({'cantidad': 1}), verificador.huella_0018({'cantidad': Int64(1)}))
        antes, despues = self.auditar(self.copia), self.auditar(self.posterior(), True)
        mal = deepcopy(self.posterior()); mal['auth_user']['indices'] = [{'name': 'compuesto', 'key': {'a': 1, 'b': 1}}]
        foto = self.auditar(mal, True)
        mal['auth_user']['indices'][0]['key'] = {'b': 1, 'a': 1}
        self.assertNotEqual(foto['indices']['auth_user'], self.auditar(mal, True)['indices']['auth_user'])
        comparar(antes, despues)

    def cliente(self, copia, auth=None):
        """Solo expone las tres lecturas admitidas de MongoDB; ningún método de escritura."""
        class ColeccionLectura:
            def __init__(self, datos): self.datos = datos
            def find(self, filtro): return iter(deepcopy(self.datos['documentos']))
            def list_indexes(self): return iter(deepcopy(self.datos['indices']))
            def __getattr__(self, nombre): raise AssertionError('Escritura u operación inesperada: ' + nombre)
        class BaseLectura:
            name = BASE
            def list_collection_names(self): return list(copia)
            def __getitem__(self, nombre): return ColeccionLectura(copia[nombre])
            def __getattr__(self, nombre): raise AssertionError('Operación inesperada: ' + nombre)
        base = BaseLectura()
        cliente = Mock()
        cliente.__enter__ = Mock(return_value=cliente); cliente.__exit__ = Mock(return_value=False)
        cliente.__getitem__ = Mock(side_effect=lambda nombre: base if nombre == BASE else (_ for _ in ()).throw(AssertionError('Otra base')))
        def comando(nombre, **opciones):
            self.assertEqual((nombre, opciones), ('connectionStatus', {'showPrivileges': True}))
            return {'authInfo': deepcopy(self.auth if auth is None else auth)}
        cliente.admin.command.side_effect = comando
        return cliente

    def argumentos(self, antes=True, referencia=None, guardar=None):
        return SimpleNamespace(antes=antes, despues=not antes, referencia=referencia, guardar_referencia=guardar, plan=False, etapa=18)

    def correr(self, args, copia=None, auth=None, config_cambios=None, fallo=None):
        from types import ModuleType
        config = ModuleType('agrokodit.settings')
        config.DATABASES = {'default': {'ENGINE': 'djongo', 'NAME': BASE, 'CLIENT': {
            'host': 'mongodb+srv://cluster.ficticio.mongodb.net/agrokodit', 'username': 'cuenta-ficticia-no-publicar', 'password': 'clave-no-publicar'}}}
        if config_cambios:
            for nombre, valor in config_cambios.items(): setattr(config, nombre, valor)
        cliente = self.cliente(self.copia if copia is None else copia, auth)
        salida = StringIO()
        with patch.dict(sys.modules, {'agrokodit.settings': config}), patch('pymongo.MongoClient', return_value=cliente) as conectar, \
                patch.dict(os.environ, {'DJANGO_SETTINGS_MODULE': ''}), redirect_stdout(salida), \
                patch('django.core.management.call_command', side_effect=AssertionError('No ejecutar comandos Django')):
            if fallo: conectar.side_effect = fallo
            codigo = verificador.ejecutar_verificacion_0018(args)
        for secreto in ('clave-no-publicar', 'cuenta-ficticia-no-publicar', 'persona-no-publicar', 'hash-no-publicar', 'mongodb+srv://'):
            self.assertNotIn(secreto, salida.getvalue())
        return codigo, salida.getvalue(), conectar

    def test_cli_previa_y_posterior_guardan_solo_referencia_explicita(self):
        original = deepcopy(self.copia)
        with tempfile.TemporaryDirectory() as temporal:
            ruta = str(Path(temporal) / 'referencia.json')
            self.assertEqual(self.correr(self.argumentos())[0], 0)
            self.assertFalse(Path(ruta).exists())
            argumentos = self.argumentos(guardar=ruta); argumentos.plan = True
            codigo, salida, _ = self.correr(argumentos)
            self.assertEqual(codigo, 0, salida)
            self.assertIn('CORRECTO:', salida); self.assertIn('Plan esperado:', salida)
            contenido = Path(ruta).read_bytes()
            codigo, salida, conectar = self.correr(self.argumentos(guardar=ruta))
            self.assertEqual(codigo, 1); conectar.assert_not_called()
            self.assertEqual(Path(ruta).read_bytes(), contenido)
            codigo, salida, _ = self.correr(self.argumentos(False, referencia=ruta), self.posterior())
            self.assertEqual(codigo, 0, salida)
            self.assertEqual(Path(ruta).read_bytes(), contenido)
        self.assertEqual(self.copia, original)
        self.assertNotIn('agrokodit.settings', sys.modules)

    def test_conflictos_son_no_listo_y_no_crean_referencia(self):
        with tempfile.TemporaryDirectory() as temporal:
            ruta = str(Path(temporal) / 'referencia.json')
            for caso in ('parcial', 'indice'):
                with self.subTest(caso=caso):
                    mal = deepcopy(self.copia)
                    if caso == 'parcial': mal[verificador.TABLA_REPORTE] = {'documentos': [], 'indices': []}
                    if caso == 'indice': mal[verificador.TABLA_JEFE]['indices'] = []
                    codigo, salida, _ = self.correr(self.argumentos(guardar=ruta), mal)
                    self.assertEqual(codigo, 1); self.assertIn('NO LISTO:', salida)
                    self.assertFalse(Path(ruta).exists())

    def test_destino_reportes_activos_y_permisos_incorrectos_se_detienen(self):
        for configuracion in ({'DATABASES': {'default': {'ENGINE': 'djongo', 'NAME': 'agrokodit_ensayo'}}},
                              {'COSECHA_REPORTES_ACTIVOS': True}, {'DATABASE_ROUTERS': ['otra']}):
            with self.subTest(configuracion=configuracion):
                codigo, salida, conectar = self.correr(self.argumentos(), config_cambios=configuracion)
                self.assertEqual(codigo, 2); self.assertIn('NO SE PUDO VERIFICAR:', salida)
                conectar.assert_not_called()
        for caso in ('identidad', 'rol', 'privilegio'):
            auth = deepcopy(self.auth)
            if caso == 'identidad': auth['authenticatedUsers'][0]['user'] = 'otra'
            if caso == 'rol': auth['authenticatedUserRoles'].append({'role': 'read', 'db': 'agrokodit_ensayo'})
            if caso == 'privilegio': auth['authenticatedUserPrivileges'][0]['resource']['db'] = 'otra'
            with self.subTest(caso=caso), patch.object(verificador, 'capturar_estado', side_effect=AssertionError('No leer documentos')):
                self.assertEqual(self.correr(self.argumentos(), auth=auth)[0], 2)

    def test_fallo_red_cambio_concurrente_y_referencia_ausente_son_no_verificados(self):
        from pymongo.errors import ServerSelectionTimeoutError
        codigo, salida, _ = self.correr(self.argumentos(), fallo=ServerSelectionTimeoutError('clave-no-publicar'))
        self.assertEqual(codigo, 2); self.assertIn('NO SE PUDO VERIFICAR:', salida)
        with patch.object(verificador, 'capturar_estado', side_effect=[deepcopy(self.copia), {}]):
            codigo, salida, _ = self.correr(self.argumentos())
            self.assertEqual(codigo, 2); self.assertIn('cambiaron durante las lecturas', salida)
        with tempfile.TemporaryDirectory() as temporal:
            codigo, _, conectar = self.correr(self.argumentos(False, str(Path(temporal) / 'ausente.json')))
            self.assertEqual(codigo, 2); conectar.assert_not_called()

    def test_cli_rechaza_flags_de_escritura_y_referencia_posterior_ausente(self):
        for bandera in ('--ejecutar', '--fake', '--solo-0018', '--crear-indice-jornada', '--database'):
            with self.subTest(bandera=bandera), patch.object(sys, 'argv', ['verificar_integracion_0016.py', '--etapa', '18', '--antes', bandera]), \
                    patch('sys.stderr', StringIO()):
                with self.assertRaises(SystemExit) as error: verificador.main()
                self.assertEqual(error.exception.code, 2)
        codigo, salida, conectar = self.correr(self.argumentos(False))
        self.assertEqual(codigo, 1); self.assertIn('referencia previa', salida); conectar.assert_not_called()

    def test_diagnosticos_de_autenticacion_y_formatos_no_revelan_secretos(self):
        from pymongo.errors import OperationFailure, ConfigurationError
        for error, texto in ((OperationFailure('clave-no-publicar', 18), 'autenticar'),
                             (OperationFailure('clave-no-publicar', 13), 'permisos'),
                             (ConfigurationError('clave-no-publicar'), 'configuración')):
            with self.subTest(tipo=type(error).__name__):
                codigo, salida, _ = self.correr(self.argumentos(), fallo=error)
                self.assertEqual(codigo, 2); self.assertIn(texto, salida)
        with tempfile.TemporaryDirectory() as temporal:
            ruta = Path(temporal) / 'incompleta.json'; ruta.write_text('{', encoding='utf-8')
            codigo, salida, conectar = self.correr(self.argumentos(False, str(ruta)))
            self.assertEqual(codigo, 2); self.assertIn('JSON completo', salida); conectar.assert_not_called()

    def test_aparicion_simultanea_de_referencia_no_la_sobrescribe(self):
        with tempfile.TemporaryDirectory() as temporal:
            ruta = Path(temporal) / 'referencia.json'
            abierto = Path.open
            def abrir(archivo, mode='r', *args, **kwargs):
                if archivo == ruta and mode == 'x':
                    with abierto(ruta, 'w', encoding='utf-8') as previo: previo.write('REFERENCIA ANTERIOR')
                return abierto(archivo, mode, *args, **kwargs)
            with patch.object(Path, 'open', abrir):
                codigo, salida, _ = self.correr(self.argumentos(guardar=str(ruta)))
            self.assertEqual(codigo, 2); self.assertIn('no se sobrescribió', salida)
            self.assertEqual(ruta.read_text(encoding='utf-8'), 'REFERENCIA ANTERIOR')

    def test_bines_metadatos_reales_0015_0016_0017_sin_conexion(self):
        codigo = r'''
import asyncio,sys
asyncio.set_event_loop(asyncio.new_event_loop())
from copy import deepcopy
from unittest.mock import patch
from django.conf import settings
with patch('socket.socket.connect',side_effect=AssertionError('Sin red')), patch('socket.create_connection',side_effect=AssertionError('Sin red')), patch('socket.getaddrinfo',side_effect=AssertionError('Sin DNS')), patch('pymongo.MongoClient',side_effect=AssertionError('Sin Atlas')):
    settings.configure(SECRET_KEY='solo-prueba',DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}},INSTALLED_APPS=['django.contrib.auth','django.contrib.contenttypes','administracion'])
    import django
    django.setup()
    from django.db.migrations.loader import MigrationLoader
    from djongo.base import DatabaseWrapper
    from tests_integracion_0016 import Referencia0018Tests
    import verificar_integracion_0016 as v
    backend=DatabaseWrapper({'NAME':'solo_simulado','ENGINE':'djongo'},alias='solo_simulado')
    cargador=MigrationLoader(None)
    prueba=Referencia0018Tests('test_conservacion_0018_admite_jefes_y_produccion_anteriores')
    try:
        prueba.setUp()
        tabla='administracion_bincuadrilla'
        originales=deepcopy(prueba.copia)
        esquemas=[]
        with patch.object(backend,'ensure_connection',side_effect=AssertionError('Sin conexion')):
            for etapa in ('0015_cuadrillas','0016_trazabilidad_cosecha','0017_asignacion_jefe_cuadrilla'):
                modelo=cargador.project_state([('administracion',etapa)]).apps.get_model('administracion','BinCuadrilla')
                campos={f.column:{'type_code':f.db_type(backend)} for f in modelo._meta.concrete_fields}
                assert campos['tarifa_aplicada']=={'type_code':'long'},etapa
                esquemas.append(campos)
                copia=deepcopy(originales)
                next(d for d in copia['__schema__']['documentos'] if d['name']==tabla)['fields']=campos
                resultado=prueba.auditar(copia)
                assert resultado['etapa']==17
                assert copia==originales,'Los metadatos ficticios deben coincidir con Djongo real'
                # No admitir ambos tipos ni omitir campos para conseguir un resultado correcto.
                for caso in ('int','decimal','sin_campo','otra_relacion','auto','campo_extra'):
                    mal=deepcopy(copia)
                    meta=next(d for d in mal['__schema__']['documentos'] if d['name']==tabla)
                    if caso in ('int','decimal'): meta['fields']['tarifa_aplicada']['type_code']=caso
                    if caso=='sin_campo': meta['fields'].pop('tarifa_aplicada')
                    if caso=='otra_relacion': meta['fields']['jornada_id']['type_code']='int'
                    if caso=='auto': meta['auto']={'seq':0}
                    if caso=='campo_extra': meta['fields']['campo_extra']={'type_code':'int'}
                    try: prueba.auditar(mal)
                    except v.RevisionDetenida: pass
                    else: raise AssertionError('Se acepto '+caso+' en '+etapa)
        assert esquemas[0]==esquemas[1]==esquemas[2]
        assert prueba.copia==originales
        assert not getattr(settings,'COSECHA_REPORTES_ACTIVOS',False)
        assert not {'agrokodit.settings','agrokodit.datos'} & set(sys.modules)
    finally:
        prueba.doCleanups()
'''
        resultado = subprocess.run([sys.executable, '-B', '-c', codigo], capture_output=True, text=True)
        self.assertEqual(resultado.returncode, 0, resultado.stderr[-3500:])

    def test_campos_y_permisos_reales_de_django_djongo_sin_conexion(self):
        codigo = r'''
import asyncio,sys
asyncio.set_event_loop(asyncio.new_event_loop())
from unittest.mock import patch
from django.conf import settings
with patch('socket.socket.connect',side_effect=AssertionError('Sin red')), patch('socket.getaddrinfo',side_effect=AssertionError('Sin DNS')), patch('pymongo.MongoClient',side_effect=AssertionError('Sin Atlas')):
    settings.configure(SECRET_KEY='solo-prueba',DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}},INSTALLED_APPS=['django.contrib.auth','django.contrib.contenttypes','administracion'])
    import django
    django.setup()
    from administracion.models import ReporteJornada
    from django.contrib.auth.management import _get_builtin_permissions
    from djongo.base import DatabaseWrapper
    import verificar_integracion_0016 as v
    backend=DatabaseWrapper({'NAME':'solo_simulado','ENGINE':'djongo'},alias='solo_simulado')
    with patch.object(backend,'ensure_connection',side_effect=AssertionError('Sin conexion')):
        campos={f.column:f.db_type(backend) for f in ReporteJornada._meta.concrete_fields}
        assert campos==v.CAMPOS_REPORTE,campos
    esperados={(a+'_reportejornada','Can '+a+' reporte jornada') for a in ('add','change','delete','view')}
    assert set(_get_builtin_permissions(ReporteJornada._meta))==esperados
    assert not getattr(settings,'COSECHA_REPORTES_ACTIVOS',False)
    assert not {'agrokodit.settings','agrokodit.datos'} & set(sys.modules)
'''
        resultado = subprocess.run([sys.executable, '-B', '-c', codigo], capture_output=True, text=True)
        self.assertEqual(resultado.returncode, 0, resultado.stderr[-2500:])


if __name__ == '__main__': unittest.main()
