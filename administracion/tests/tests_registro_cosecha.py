import uuid
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch
from collections import Counter
from copy import deepcopy

from django.apps import apps
from django.contrib.auth.models import User
from django.db import IntegrityError, connection, transaction
from django.db.migrations import RemoveField
from django.db.migrations.state import ProjectState
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext

from ..models import Cuartel, Huerto, Predio, RegistroCosecha, Tarifa, Trabajador


class RegistroCosechaTests(TestCase):
    def setUp(self):
        predio = Predio.objects.create(nombre='Prueba', ubicacion='Prueba')
        self.huerto = Huerto.objects.create(nombre='Prueba', predio=predio, tipo_unidad='CAJA', tarifa_pago=500)
        self.cuartel = Cuartel.objects.create(nombre='Prueba', huerto=self.huerto, hectareas=1)
        usuario = User.objects.create_user(username='prueba')
        self.trabajador = Trabajador.objects.create(rut='11111111-1', usuario=usuario)
        self.tarifa = Tarifa.objects.create(nombre='Tarifa existente', precio=150)

    def entrega(self, **datos):
        return RegistroCosecha.objects.create(
            trabajador=self.trabajador, cuartel=self.cuartel,
            tarifa=self.tarifa, cantidad=2, **datos,
        )

    def test_copia_unidad_y_precio_del_huerto(self):
        for unidad, _ in Huerto.UNIDADES_COSECHA:
            with self.subTest(unidad=unidad):
                self.huerto.tipo_unidad = unidad
                self.huerto.save()
                registro = self.entrega()
                registro.refresh_from_db()
                self.assertEqual(registro.unidad_aplicada, unidad)
                self.assertEqual(registro.tarifa_aplicada, 500)
                self.assertEqual(registro.tarifa_id, self.tarifa.pk)

    def test_cambiar_tarifas_no_recalcula_entrega(self):
        registro = self.entrega()
        self.huerto.tipo_unidad = 'BIN'
        self.huerto.tarifa_pago = 900
        self.huerto.save()
        self.tarifa.precio = 999
        self.tarifa.save()
        registro.refresh_from_db()
        registro.cantidad = 3
        registro.save()
        registro.refresh_from_db()
        self.assertEqual((registro.unidad_aplicada, registro.tarifa_aplicada), ('CAJA', 500))

    def test_uuid_distintos_y_uuid_del_dispositivo(self):
        primero, segundo = self.entrega(), self.entrega()
        self.assertNotEqual(primero.entrega_uuid, segundo.entrega_uuid)
        identificador = uuid.uuid4()
        registro = self.entrega(entrega_uuid=identificador)
        registro.refresh_from_db()
        self.assertEqual(registro.entrega_uuid, identificador)

    def test_uuid_duplicado_rechazado_por_la_base_aislada(self):
        registro = self.entrega()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.entrega(entrega_uuid=registro.entrega_uuid)
        self.assertEqual(RegistroCosecha.objects.count(), 1)

    def test_editar_antiguo_no_inventa_historico(self):
        registro = self.entrega()
        RegistroCosecha.objects.filter(pk=registro.pk).update(unidad_aplicada=None, tarifa_aplicada=None)
        registro.refresh_from_db()
        registro.save()
        registro.refresh_from_db()
        self.assertIsNone(registro.unidad_aplicada)
        self.assertIsNone(registro.tarifa_aplicada)


class MigracionEntregasTests(TransactionTestCase):
    def test_conserva_registros_antiguos_y_asigna_uuid_individual(self):
        # Solo ejecutar en la base de pruebas, nunca sobre la configuración de Atlas.
        estado = ProjectState.from_apps(apps)
        estado.models['administracion', 'registrocosecha'].options['db_table'] = 'prueba_entregas_antiguas'
        for campo in ('entrega_uuid', 'unidad_aplicada', 'tarifa_aplicada'):
            RemoveField('registrocosecha', campo).state_forwards('administracion', estado)
        Registro = estado.apps.get_model('administracion', 'RegistroCosecha')
        with connection.schema_editor() as editor:
            editor.create_model(Registro)
        try:
            usuario = User.objects.create(username='historico')
            predio = Predio.objects.create(nombre='Prueba', ubicacion='Prueba')
            huerto = Huerto.objects.create(nombre='Prueba', predio=predio)
            cuartel = Cuartel.objects.create(nombre='Prueba', huerto=huerto, hectareas=1)
            trabajador = Trabajador.objects.create(rut='11111111-1', usuario=usuario)
            tarifa = Tarifa.objects.create(nombre='Prueba', precio=100)
            # Las relaciones del modelo histórico requieren sus propias instancias.
            datos = dict(trabajador_id=trabajador.pk, cuartel_id=cuartel.pk, tarifa_id=tarifa.pk, cantidad=2)
            ids = [Registro.objects.create(**datos).pk for _ in range(2)]
            modulo = import_module('administracion.migrations.0011_registrocosecha_datos_entrega')
            primero, segundo = uuid.uuid4(), uuid.uuid4()
            # Provocar una colisión para comprobar que se genera otro UUID.
            generador = Mock(side_effect=[primero, primero, segundo])
            with patch.object(modulo, 'uuid', SimpleNamespace(uuid4=generador)), CaptureQueriesContext(connection) as consultas:
                with connection.schema_editor(atomic=False) as editor:
                    estado = modulo.Migration('0011_registrocosecha_datos_entrega', 'administracion').apply(estado, editor)
            self.assertEqual(generador.call_count, 3)
            self.assertFalse(any('SET DEFAULT' in consulta['sql'].upper() for consulta in consultas))
            Registro = estado.apps.get_model('administracion', 'RegistroCosecha')
            registros = list(Registro.objects.filter(pk__in=ids))
            self.assertEqual(len(registros), 2)
            self.assertNotEqual(registros[0].entrega_uuid, registros[1].entrega_uuid)
            for registro in registros:
                self.assertIsNotNone(registro.entrega_uuid)
                self.assertIsNone(registro.unidad_aplicada)
                self.assertIsNone(registro.tarifa_aplicada)
                self.assertEqual(registro.cantidad, 2)
                self.assertEqual(registro.tarifa_id, tarifa.pk)
                self.assertEqual(registro.trabajador_id, trabajador.pk)
                self.assertEqual(registro.cuartel_id, cuartel.pk)
            with self.assertRaises(IntegrityError), transaction.atomic():
                Registro.objects.create(entrega_uuid=registros[0].entrega_uuid, **datos)
            # Repetir la inicialización no cambia identificadores ni sus datos.
            with connection.schema_editor(atomic=False) as editor:
                modulo.asignar_uuid_antiguos(estado.apps, editor)
            self.assertEqual(set(Registro.objects.values_list('entrega_uuid', flat=True)), {primero, segundo})
        finally:
            with connection.schema_editor() as editor:
                editor.delete_model(Registro)


class IndiceUUIDDjongoTests(SimpleTestCase):
    def setUp(self):
        self.modulo = import_module('administracion.migrations.0011_registrocosecha_datos_entrega')
        self.registro = Mock()
        self.registro._meta.db_table = 'entregas_ficticias'
        self.apps = Mock()
        self.apps.get_model.return_value = self.registro
        self.coleccion = Mock()
        self.documentos = [
            {'_id': 'a', 'id': 1, 'trabajador_id': 'ficticio', 'cuartel_id': 4, 'tarifa_id': 9, 'cantidad': 2},
            {'_id': 'b', 'id': 2, 'trabajador_id': 'ficticio', 'cuartel_id': 4, 'tarifa_id': 9, 'cantidad': 3},
        ]
        self.indices = []
        self.esquema = {'fields': {'id': {'type_code': 'int'}}}
        self.metadatos = Mock()
        self.metadatos.find_one.side_effect = lambda *args: deepcopy(self.esquema)
        self.metadatos.update_one.side_effect = self.actualizar_metadatos
        self.coleccion.list_indexes.side_effect = lambda: deepcopy(self.indices)
        self.coleccion.create_index.side_effect = self.crear_indice
        self.coleccion.find.side_effect = self.buscar
        self.coleccion.find_one.side_effect = lambda filtro, proyeccion=None: next(iter(self.buscar(filtro, proyeccion)), None)
        self.coleccion.count_documents.side_effect = lambda filtro: len(self.buscar(filtro))
        self.coleccion.update_one.side_effect = self.actualizar_uno
        self.coleccion.update_many.side_effect = self.actualizar_varios
        self.coleccion.aggregate.side_effect = self.duplicados
        self.base = MagicMock()
        self.base.list_collection_names.return_value = ['entregas_ficticias', '__schema__']
        self.base.__getitem__.side_effect = {'entregas_ficticias': self.coleccion, '__schema__': self.metadatos}.__getitem__
        self.conexion = Mock(vendor='djongo', alias='prueba')
        self.conexion.connection = self.base
        self.editor = Mock(connection=self.conexion)

    def coincide(self, documento, filtro):
        # Simulación mínima de los filtros usados; no es un sustituto de MongoDB.
        for campo, esperado in filtro.items():
            if isinstance(esperado, dict):
                if '$exists' in esperado and (campo in documento) != esperado['$exists']:
                    return False
                if '$ne' in esperado and documento.get(campo) == esperado['$ne']:
                    return False
            elif documento.get(campo) != esperado:
                return False
        return True

    def buscar(self, filtro, proyeccion=None):
        return [deepcopy(d) for d in self.documentos if self.coincide(d, filtro)]

    def actualizar_uno(self, filtro, cambios):
        for documento in self.documentos:
            if self.coincide(documento, filtro):
                documento.update(cambios['$set'])
                return SimpleNamespace(matched_count=1)
        return SimpleNamespace(matched_count=0)

    def actualizar_varios(self, filtro, cambios):
        for documento in self.documentos:
            if self.coincide(documento, filtro):
                documento.update(cambios['$set'])

    def duplicados(self, pipeline):
        cantidades = Counter(d['entrega_uuid'] for d in self.documentos if d.get('entrega_uuid') is not None)
        return [{'_id': valor, 'cantidad': cantidad} for valor, cantidad in cantidades.items() if cantidad > 1]

    def actualizar_metadatos(self, filtro, cambios):
        for ruta, valor in cambios['$set'].items():
            self.esquema['fields'][ruta.split('.')[1]] = valor
        return SimpleNamespace(matched_count=1)

    def crear_indice(self, claves, **opciones):
        self.indices.append(dict(key=dict(claves), **opciones))

    def test_indice_nativo_sin_sql_default(self):
        originales = deepcopy(self.documentos)
        self.modulo.preparar_entregas(self.apps, self.editor)
        self.coleccion.create_index.assert_called_once_with(
            [('entrega_uuid', 1)], name='registrocosecha_entrega_uuid_uniq', unique=True,
        )
        self.editor.execute.assert_not_called()
        self.editor.alter_field.assert_not_called()
        self.editor.add_field.assert_not_called()
        self.assertFalse(self.registro.objects.mock_calls)
        self.assertNotEqual(self.documentos[0]['entrega_uuid'], self.documentos[1]['entrega_uuid'])
        for documento, original in zip(self.documentos, originales):
            self.assertTrue(all(documento[k] == v for k, v in original.items()))
            self.assertIsNone(documento['unidad_aplicada'])
            self.assertIsNone(documento['tarifa_aplicada'])

    def test_indice_existente_unico_se_conserva(self):
        self.indices = [{'key': {'entrega_uuid': 1}, 'unique': True}]
        self.modulo.preparar_entregas(self.apps, self.editor)
        self.coleccion.create_index.assert_not_called()

    def test_indice_incompatible_no_se_borra(self):
        for opciones in ({}, {'unique': True, 'sparse': True}, {'unique': True, 'partialFilterExpression': {}}):
            self.indices = [dict(key={'entrega_uuid': 1}, **opciones)]
            with self.subTest(opciones=opciones), self.assertRaises(RuntimeError):
                self.modulo.preparar_entregas(self.apps, self.editor)
        self.coleccion.create_index.assert_not_called()
        self.coleccion.drop_index.assert_not_called()

    def test_uuid_pendientes_detienen_antes_del_indice(self):
        self.coleccion.count_documents.side_effect = None
        self.coleccion.count_documents.return_value = 1
        with self.assertRaises(RuntimeError):
            self.modulo.preparar_entregas(self.apps, self.editor)
        self.coleccion.create_index.assert_not_called()

    def test_duplicados_no_silencian_error_del_indice(self):
        from pymongo.errors import DuplicateKeyError
        self.coleccion.create_index.side_effect = DuplicateKeyError('Duplicado ficticio')
        with self.assertRaises(DuplicateKeyError):
            self.modulo.preparar_entregas(self.apps, self.editor)

    def test_duplicados_previos_detienen_sin_modificar(self):
        for documento in self.documentos:
            documento['entrega_uuid'] = 'a' * 32
        originales = deepcopy(self.documentos)
        with self.assertRaises(RuntimeError):
            self.modulo.preparar_entregas(self.apps, self.editor)
        self.assertEqual(self.documentos, originales)
        self.coleccion.update_many.assert_not_called()
        self.coleccion.create_index.assert_not_called()

    def test_reanudacion_no_reescribe_uuid_ni_historico(self):
        self.documentos[0].update(entrega_uuid='a' * 32, unidad_aplicada='BIN', tarifa_aplicada=700)
        self.modulo.preparar_entregas(self.apps, self.editor)
        completos = deepcopy(self.documentos)
        self.modulo.preparar_entregas(self.apps, self.editor)
        self.assertEqual(self.documentos, completos)
        self.assertEqual(self.documentos[0]['tarifa_aplicada'], 700)
        self.coleccion.create_index.assert_called_once()

    def test_interrupcion_y_reanudacion_conserva_progreso(self):
        llamadas = [0]
        def interrumpir(filtro, cambios):
            llamadas[0] += 1
            if llamadas[0] == 2:
                raise RuntimeError('Interrupción simulada')
            return self.actualizar_uno(filtro, cambios)
        self.coleccion.update_one.side_effect = interrumpir
        with self.assertRaises(RuntimeError):
            self.modulo.preparar_entregas(self.apps, self.editor)
        primero = self.documentos[0]['entrega_uuid']
        self.assertNotIn('entrega_uuid', self.documentos[1])
        self.coleccion.create_index.assert_not_called()
        self.coleccion.update_one.side_effect = self.actualizar_uno
        self.modulo.preparar_entregas(self.apps, self.editor)
        self.assertEqual(self.documentos[0]['entrega_uuid'], primero)
        self.assertNotEqual(self.documentos[1]['entrega_uuid'], primero)

    def test_colision_generada_se_reintenta_sin_tocar_existentes(self):
        existente, nuevo = uuid.uuid4(), uuid.uuid4()
        self.documentos[0]['entrega_uuid'] = existente.hex
        with patch.object(self.modulo.uuid, 'uuid4', side_effect=[existente, nuevo]):
            self.modulo.preparar_entregas(self.apps, self.editor)
        self.assertEqual(self.documentos[0]['entrega_uuid'], existente.hex)
        self.assertEqual(self.documentos[1]['entrega_uuid'], nuevo.hex)

    def test_formato_incompatible_no_se_normaliza(self):
        self.documentos[0]['entrega_uuid'] = str(uuid.uuid4())
        original = deepcopy(self.documentos)
        with self.assertRaises(RuntimeError):
            self.modulo.preparar_entregas(self.apps, self.editor)
        self.assertEqual(self.documentos, original)
        self.coleccion.update_many.assert_not_called()

    def test_sin_metadatos_no_escribe(self):
        self.metadatos.find_one.side_effect = None
        self.metadatos.find_one.return_value = None
        with self.assertRaises(RuntimeError):
            self.modulo.preparar_entregas(self.apps, self.editor)
        self.coleccion.update_many.assert_not_called()

    def test_cambio_concurrente_detiene_sin_sobrescribir_uuid(self):
        self.coleccion.update_one.side_effect = None
        self.coleccion.update_one.return_value = SimpleNamespace(matched_count=0)
        with self.assertRaises(RuntimeError):
            self.modulo.preparar_entregas(self.apps, self.editor)
        self.coleccion.create_index.assert_not_called()

    def test_0011_y_0012_desde_estado_previo_sin_sql_djongo(self):
        # El estado se prepara en memoria: no se ejecutan migraciones antiguas
        # ni se escribe un historial ficticio en django_migrations.
        estado = ProjectState.from_apps(apps)
        for campo in ('entrega_uuid', 'unidad_aplicada', 'tarifa_aplicada'):
            RemoveField('registrocosecha', campo).state_forwards('administracion', estado)
        estado.models['administracion', 'registrocosecha'].options['db_table'] = 'entregas_ficticias'
        self.editor.collect_sql = False
        self.conexion.features.can_rollback_ddl = False
        estado = self.modulo.Migration('0011_registrocosecha_datos_entrega', 'administracion').apply(estado, self.editor)
        siguiente = import_module('administracion.migrations.0012_tarifa_unidades_cosecha')
        estado = siguiente.Migration('0012_tarifa_unidades_cosecha', 'administracion').apply(estado, self.editor)
        Registro = estado.apps.get_model('administracion', 'RegistroCosecha')
        self.assertTrue(Registro._meta.get_field('entrega_uuid').unique)
        self.assertFalse(Registro._meta.get_field('entrega_uuid').null)
        self.assertTrue(Registro._meta.get_field('unidad_aplicada').null)
        self.assertTrue(Registro._meta.get_field('tarifa_aplicada').null)
        self.editor.execute.assert_not_called()
        self.editor.add_field.assert_not_called()
        self.editor.alter_field.assert_not_called()
