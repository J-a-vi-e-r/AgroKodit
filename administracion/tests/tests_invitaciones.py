from .apoyo_administrador import administrador_ficticio
"""Invitaciones ficticias en SQLite y MongoDB simulado; red y Atlas deshabilitados."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
import importlib
from threading import Barrier, Lock
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import uuid

from django.apps import apps
from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, IntegrityError, transaction
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.state import ProjectState
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.utils import timezone

from .. import invitaciones as servicio
from ..models import InvitacionTrabajador, Trabajador


class InvitacionesTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username='administrador-invitaciones', is_staff=True)
        administrador_ficticio(self.admin)
        self.ahora = timezone.now()

    def emitir(self, **datos):
        with patch.object(servicio.timezone, 'now', return_value=self.ahora):
            return servicio.emitir_invitacion(usuario=datos.pop('usuario', self.admin), rut='12.345.678-5', **datos)

    def test_codigo_aleatorio_se_guarda_solo_como_huella_y_sin_datos_en_etiqueta(self):
        primera, codigo = self.emitir()
        segunda, otro = self.emitir()
        self.assertNotEqual(codigo, otro)
        self.assertEqual(len(codigo), 43)
        self.assertEqual(primera.codigo_hash, servicio.huella_codigo(codigo))
        self.assertEqual((primera.rut, primera.emisor_id, primera.cargo), ('12345678-5', self.admin.pk, 'Temporero/a'))
        self.assertEqual(primera.vence_en - primera.creada_en, timedelta(hours=24))
        self.assertNotIn('codigo', {f.name for f in primera._meta.fields})
        self.assertNotIn(codigo, str(primera)); self.assertNotIn(primera.rut, str(primera))
        self.assertNotIn(codigo, repr(primera))
        self.assertNotEqual(primera.pk, segunda.pk)
        self.assertEqual(User.objects.count(), 1)
        self.assertFalse(Trabajador.objects.exists())

    def test_rrhh_puede_emitir_y_otros_roles_no(self):
        for cargo in ('Recursos Humanos', 'Planillera/o', 'Temporero/a', 'Jefe/a de Cuadrilla'):
            with self.subTest(cargo=cargo):
                usuario = User.objects.create_user(username=cargo)
                Trabajador.objects.create(rut='perfil-' + str(usuario.pk), usuario=usuario, cargo=cargo)
                if cargo == 'Recursos Humanos':
                    self.emitir(usuario=usuario)
                else:
                    with self.assertRaises(PermissionDenied): self.emitir(usuario=usuario)
        self.admin.is_active = False
        with self.assertRaises(PermissionDenied): self.emitir()
        with self.assertRaises(PermissionDenied): self.emitir(usuario=AnonymousUser())

    def test_rut_invalido_cuenta_existente_e_inactiva_no_reciben_invitacion(self):
        for rut in ('12345678-0', '', 'texto'):
            with self.subTest(rut=rut), self.assertRaises(ValidationError):
                servicio.emitir_invitacion(usuario=self.admin, rut=rut)
        User.objects.create_user(username='12.345.678-5', is_active=False)
        with self.assertRaises(ValidationError): self.emitir()
        self.assertFalse(InvitacionTrabajador.objects.exists())

    def test_vigencia_invalida_no_guarda(self):
        for vigencia in (timedelta(0), timedelta(seconds=-1), 24, None):
            with self.subTest(vigencia=vigencia), self.assertRaises(ValidationError): self.emitir(vigencia=vigencia)
        self.assertFalse(InvitacionTrabajador.objects.exists())

    def test_colision_reintenta_sin_devolver_un_codigo_duplicado(self):
        primera, codigo = self.emitir()
        otro = 'A' * 43
        with patch.object(servicio.secrets, 'token_urlsafe', side_effect=[codigo, otro]) as generar:
            segunda, nuevo = self.emitir()
        self.assertEqual(generar.call_count, 2)
        self.assertEqual(nuevo, otro)
        self.assertNotEqual(primera.codigo_hash, segunda.codigo_hash)
        with patch.object(servicio.secrets, 'token_urlsafe', return_value=codigo), self.assertRaises(ValidationError): self.emitir()
        self.assertEqual(InvitacionTrabajador.objects.count(), 2)

    def test_indice_unico_impide_duplicados_aunque_se_omita_el_servicio(self):
        primera, _ = self.emitir()
        with self.assertRaises(IntegrityError), transaction.atomic():
            InvitacionTrabajador.objects.create(codigo_hash=primera.codigo_hash, rut=primera.rut,
                emisor=self.admin, vence_en=primera.vence_en)
        self.assertEqual(InvitacionTrabajador.objects.count(), 1)

    def test_reserva_uso_y_reintentos_no_reutilizan_el_codigo(self):
        original, codigo = self.emitir()
        identificador, reserva = servicio.reservar_invitacion(codigo=codigo, rut='12345678-5')
        self.assertEqual(identificador, original.pk)
        with self.assertRaises(ValidationError): servicio.reservar_invitacion(codigo=codigo, rut=original.rut)
        with self.assertRaises(ValidationError): servicio.confirmar_uso(invitacion_id=identificador, reserva_uuid=uuid.uuid4())
        servicio.confirmar_uso(invitacion_id=identificador, reserva_uuid=reserva)
        original.refresh_from_db()
        self.assertEqual(original.estado, 'UTILIZADA')
        primera_fecha = original.utilizada_en
        with self.assertRaises(ValidationError): servicio.confirmar_uso(invitacion_id=identificador, reserva_uuid=reserva)
        with self.assertRaises(ValidationError): servicio.reservar_invitacion(codigo=codigo, rut=original.rut)
        original.refresh_from_db()
        self.assertEqual(original.utilizada_en, primera_fecha)
        self.assertEqual(User.objects.count(), 1)

    def test_codigo_y_rut_incorrectos_no_consumen_ni_revelan_secretos(self):
        original, codigo = self.emitir()
        for entrada, rut in ((codigo, '11111111-1'), ('invalido', original.rut), ('Z' * 43, original.rut)):
            with self.subTest(entrada=len(entrada)), self.assertRaises(ValidationError) as error:
                servicio.reservar_invitacion(codigo=entrada, rut=rut)
            self.assertNotIn(codigo, str(error.exception))
            self.assertNotIn(original.rut, str(error.exception))
        original.refresh_from_db()
        self.assertEqual(original.estado, 'PENDIENTE')
        self.assertIsNone(original.reserva_uuid)

    def test_caducidad_exacta_revocacion_y_cambio_de_cargo_se_rechazan(self):
        original, codigo = self.emitir()
        with patch.object(servicio.timezone, 'now', return_value=original.vence_en), self.assertRaises(ValidationError):
            servicio.reservar_invitacion(codigo=codigo, rut=original.rut)
        for cambios in ({'estado': 'REVOCADA'}, {'cargo': 'Administrador'}):
            with self.subTest(cambios=cambios):
                InvitacionTrabajador.objects.filter(pk=original.pk).update(**cambios)
                with self.assertRaises(ValidationError): servicio.reservar_invitacion(codigo=codigo, rut=original.rut)

    def test_reserva_caducada_no_se_libera_ni_confirma_automaticamente(self):
        original, codigo = self.emitir()
        identificador, reserva = servicio.reservar_invitacion(codigo=codigo, rut=original.rut)
        with patch.object(servicio.timezone, 'now', return_value=original.vence_en + timedelta(seconds=1)):
            with self.assertRaises(ValidationError): servicio.confirmar_uso(invitacion_id=identificador, reserva_uuid=reserva)
            with self.assertRaises(ValidationError): servicio.reservar_invitacion(codigo=codigo, rut=original.rut)
        original.refresh_from_db()
        self.assertEqual(original.estado, 'EN_PROCESO')
        self.assertIsNone(original.utilizada_en)

    def test_modelo_valida_rut_cargo_huella_fechas_y_estados(self):
        for cambios in ({'rut': '12345678-0'}, {'cargo': 'Recursos Humanos'}, {'codigo_hash': 'codigo-original'},
                        {'vence_en': self.ahora}, {'estado': 'UTILIZADA'}, {'estado': 'EN_PROCESO'},
                        {'reserva_uuid': uuid.uuid4()}, {'utilizada_en': self.ahora}, {'emisor_id': 999999}):
            with self.subTest(cambios=cambios):
                datos = dict(codigo_hash='a' * 64, rut='12345678-5', emisor_id=self.admin.pk,
                    creada_en=self.ahora, vence_en=self.ahora + timedelta(days=1))
                datos.update(cambios)
                with self.assertRaises(ValidationError): InvitacionTrabajador(**datos).full_clean()


class ColeccionAtomica:
    """Simula la actualización condicional atómica; el bloqueo solo existe en la prueba."""
    def __init__(self, documento):
        self.documento = documento
        self.cerrojo = Lock()

    def list_indexes(self):
        return iter([{'key': {c: 1}, 'unique': True} for c in ('id', 'codigo_hash')])

    def find_one_and_update(self, filtro, actualizacion):
        with self.cerrojo:
            for campo, valor in filtro.items():
                actual = self.documento.get(campo)
                if isinstance(valor, dict):
                    if '$gt' in valor and (actual is None or actual <= valor['$gt']): return None
                    if '$ne' in valor and actual == valor['$ne']: return None
                    if '$in' in valor and actual not in valor['$in']: return None
                elif actual != valor:
                    return None
            anterior = deepcopy(self.documento)
            self.documento.update(actualizacion['$set'])
            return anterior


class InvitacionesMongoSimuladoTests(SimpleTestCase):
    def setUp(self):
        from djongo.base import DatabaseWrapper
        self.backend = DatabaseWrapper({'NAME': 'solo_simulado', 'ENGINE': 'djongo'}, alias='solo_simulado')
        self.ahora = timezone.now()
        self.codigo = 'A' * 43
        self.documento = dict(id=uuid.uuid4(), codigo_hash=servicio.huella_codigo(self.codigo), rut='12345678-5',
            cargo='Temporero/a', estado='PENDIENTE', vence_en=servicio._fecha_mongo(self.ahora + timedelta(days=1)),
            reserva_uuid=None, reservada_en=None, utilizada_en=None)
        self.coleccion = ColeccionAtomica(self.documento)
        self.tabla = InvitacionTrabajador._meta.db_table
        self.metadata = {'name': self.tabla, 'fields': {f.column: {'type_code': f.db_type(self.backend)}
                                                      for f in InvitacionTrabajador._meta.concrete_fields}}
        meta = SimpleNamespace(find_one=lambda consulta: deepcopy(self.metadata))
        base = MagicMock()
        base.list_collection_names.return_value = [self.tabla, '__schema__']
        base.__getitem__.side_effect = lambda n: meta if n == '__schema__' else self.coleccion if n == self.tabla else None
        self.base = base
        self.backend.connection = base
        for contexto in (patch.object(servicio, 'connection', self.backend), patch.object(self.backend, 'ensure_connection'),
                         patch.object(servicio, '_rut_disponible'), patch('socket.socket.connect', side_effect=AssertionError('Sin red')),
                         patch('socket.getaddrinfo', side_effect=AssertionError('Sin DNS')), patch('pymongo.MongoClient', side_effect=AssertionError('Sin Atlas'))):
            contexto.start(); self.addCleanup(contexto.stop)

    def test_ocho_intentos_simultaneos_solo_logran_una_reserva(self):
        barrera = Barrier(8)
        def intentar(_):
            barrera.wait(timeout=10)
            try: return servicio.reservar_invitacion(codigo=self.codigo, rut=self.documento['rut'])
            except ValidationError: return None
        with ThreadPoolExecutor(max_workers=8) as ejecutor:
            resultados = list(ejecutor.map(intentar, range(8)))
        ganadores = [r for r in resultados if r is not None]
        self.assertEqual(len(ganadores), 1)
        identificador, reserva = ganadores[0]
        servicio.confirmar_uso(invitacion_id=identificador, reserva_uuid=reserva)
        foto = deepcopy(self.documento)
        with self.assertRaises(ValidationError): servicio.reservar_invitacion(codigo=self.codigo, rut=self.documento['rut'])
        with self.assertRaises(ValidationError): servicio.confirmar_uso(invitacion_id=identificador, reserva_uuid=reserva)
        self.assertEqual(self.documento, foto)

    def test_confirmaciones_concurrentes_solo_consumen_una_vez(self):
        identificador, reserva = servicio.reservar_invitacion(codigo=self.codigo, rut=self.documento['rut'])
        barrera = Barrier(4)
        def confirmar(_):
            barrera.wait(timeout=10)
            try:
                servicio.confirmar_uso(invitacion_id=identificador, reserva_uuid=reserva)
                return True
            except ValidationError: return False
        with ThreadPoolExecutor(max_workers=4) as ejecutor:
            self.assertEqual(sum(ejecutor.map(confirmar, range(4))), 1)

    def test_indices_metadatos_y_tabla_incompletos_impiden_escrituras(self):
        original = deepcopy(self.documento)
        for caso in ('tabla', 'metadatos', 'indice', 'sparse', 'parcial'):
            with self.subTest(caso=caso), patch.object(self.coleccion, 'find_one_and_update') as escribir:
                self.base.list_collection_names.return_value = [] if caso == 'tabla' else [self.tabla, '__schema__']
                self.metadata['fields']['codigo_hash']['type_code'] = 'int' if caso == 'metadatos' else 'string'
                indices = [{'key': {c: 1}, 'unique': True} for c in ('id', 'codigo_hash')]
                if caso == 'indice': indices.pop()
                if caso == 'sparse': indices[-1]['sparse'] = True
                if caso == 'parcial': indices[-1]['partialFilterExpression'] = {}
                with patch.object(self.coleccion, 'list_indexes', return_value=iter(indices)), self.assertRaises(ValidationError):
                    servicio.reservar_invitacion(codigo=self.codigo, rut=self.documento['rut'])
                escribir.assert_not_called()
        self.assertEqual(self.documento, original)


class MigracionInvitacionTests(TransactionTestCase):
    def test_0019_aislada_conserva_cuentas_y_crea_indices_unicos(self):
        self.assertEqual(connection.vendor, 'sqlite')
        usuario = User.objects.create_user(username='cuenta-anterior-0019', is_staff=True)
        administrador_ficticio(usuario)
        antes = list(User.objects.values())
        with connection.schema_editor(atomic=False) as editor: editor.delete_model(InvitacionTrabajador)
        estado = ProjectState.from_apps(apps)
        estado.remove_model('administracion', 'invitaciontrabajador')
        modulo = importlib.import_module('administracion.migrations.0019_invitacion_trabajador')
        self.assertEqual(modulo.Migration.dependencies[0], ('administracion', '0018_reporte_jornada'))
        try:
            with connection.schema_editor(atomic=False) as editor:
                modulo.Migration('0019_invitacion_trabajador', 'administracion').apply(estado, editor)
            with connection.cursor() as cursor:
                indices = connection.introspection.get_constraints(cursor, InvitacionTrabajador._meta.db_table)
            self.assertTrue(any(i.get('unique') and i['columns'] == ['codigo_hash'] for i in indices.values()))
            self.assertEqual(antes, list(User.objects.values()))
            self.assertEqual(InvitacionTrabajador.objects.count(), 0)
        finally:
            if InvitacionTrabajador._meta.db_table not in connection.introspection.table_names():
                with connection.schema_editor(atomic=False) as editor: editor.create_model(InvitacionTrabajador)

    def test_alta_actual_funciona_sin_coleccion_0019(self):
        from ..personal import registrar_personal
        admin = User.objects.create_user(username='administrador-sin-0019', is_staff=True)
        administrador_ficticio(admin)
        with connection.schema_editor(atomic=False) as editor: editor.delete_model(InvitacionTrabajador)
        try:
            trabajador = registrar_personal(usuario=admin, datos=dict(rut='12345678-5', nombre='Alta', apellido='Actual',
                password='ClaveLocal-2026-fuerte!', cargo='Temporero/a', cuartel_id=''))
            trabajador.usuario.refresh_from_db()
            self.assertTrue(trabajador.usuario.is_active)
            self.assertIsNotNone(trabajador.qr_uuid)
            with self.assertRaises(ValidationError): servicio.emitir_invitacion(usuario=admin, rut='11111111-1')
            self.assertNotIn(InvitacionTrabajador._meta.db_table, connection.introspection.table_names())
        finally:
            with connection.schema_editor(atomic=False) as editor: editor.create_model(InvitacionTrabajador)

    def test_sql_djongo_real_solo_crea_invitacion_y_coincide_con_modelo(self):
        from djongo.base import DatabaseWrapper
        from djongo.sql2mongo.query import Query
        backend = DatabaseWrapper({'NAME': 'solo_simulado', 'ENGINE': 'djongo'}, alias='solo_simulado')
        # El ejecutor local desactiva el historial de administracion; cargarlo solo para inspección.
        from django.test import override_settings
        with override_settings(MIGRATION_MODULES={}):
            cargador = MigrationLoader(None)
        estado = cargador.project_state([('administracion', '0018_reporte_jornada')])
        modulo = importlib.import_module('administracion.migrations.0019_invitacion_trabajador')
        nuevo = modulo.Migration('0019_invitacion_trabajador', 'administracion').mutate_state(estado)
        modelo = nuevo.apps.get_model('administracion', 'InvitacionTrabajador')
        self.assertEqual([f.deconstruct()[1:] for f in modelo._meta.concrete_fields],
                         [f.deconstruct()[1:] for f in InvitacionTrabajador._meta.concrete_fields])
        base = MagicMock()
        with patch.object(backend, 'ensure_connection', side_effect=AssertionError('Sin MongoDB')):
            with backend.schema_editor(collect_sql=True, atomic=False) as editor: editor.create_model(modelo)
            for sql in editor.collected_sql:
                self.assertTrue(sql.startswith('CREATE TABLE '), sql)
                self.assertNotIn('ALTER ', sql)
                Query(MagicMock(), base, SimpleNamespace(enforce_schema=False, cached_collections={'__schema__'}), sql.rstrip(';'), ())
        tabla = InvitacionTrabajador._meta.db_table
        self.assertLessEqual({c.args[0] for c in base.__getitem__.call_args_list}, {tabla, '__schema__'})
        self.assertTrue(any(c.args[0] == 'codigo_hash' and c.kwargs.get('unique') for c in base[tabla].create_index.call_args_list))
