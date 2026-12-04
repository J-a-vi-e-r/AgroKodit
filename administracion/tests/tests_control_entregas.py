from datetime import timedelta
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock, patch
import uuid
from copy import deepcopy

from django.apps import apps
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import connection
from django.db.migrations import RemoveField
from django.db.migrations.state import ProjectState
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from .. import control_entregas
from ..forms import RegistroCosechaForm
from ..models import Cuartel, Huerto, Predio, RegistroCosecha, Tarifa, Trabajador
from ..services import registrar_cosecha
from .tests_planillera import PlanilleraTests


@override_settings(COSECHA_INTERVALO_SEGUNDOS=30)
class ReglasEntregasTests(TestCase):
    def setUp(self):
        PlanilleraTests.setUp(self)
        self.ahora = timezone.now()

    def registrar(self, segundos=0, **datos):
        with patch('administracion.services.timezone.now', return_value=self.ahora + timedelta(seconds=segundos)):
            return registrar_cosecha(usuario=self.usuario, trabajador_rut=self.cosechador.pk,
                                     cantidad=datos.pop('cantidad', 1), **datos)

    def formulario(self, cantidad, identificador=None):
        return RegistroCosechaForm({'trabajador': self.cosechador.pk, 'cantidad': cantidad,
                                   'entrega_uuid': str(identificador or uuid.uuid4())})

    def test_capacho_uno_valido_y_cantidades_distintas_rechazadas(self):
        self.huerto.tipo_unidad = 'CAPACHO'
        self.huerto.save()
        self.assertTrue(self.formulario(1).is_valid())
        for cantidad in (0.5, 2, 10):
            with self.subTest(cantidad=cantidad):
                self.assertFalse(self.formulario(cantidad).is_valid())
                with self.assertRaises(ValidationError):
                    self.registrar(cantidad=cantidad)
        registro, creado = self.registrar()
        self.assertTrue(creado)
        self.assertEqual((registro.cantidad, registro.unidad_aplicada), (1, 'CAPACHO'))

    def test_bloqueo_29_segundos_y_entrega_legitima_a_los_30(self):
        primero, _ = self.registrar()
        with self.assertRaisesMessage(ValidationError, 'Espera 1 segundo'):
            self.registrar(segundos=29)
        segundo, creado = self.registrar(segundos=30)
        self.assertTrue(creado)
        self.assertNotEqual(primero.entrega_uuid, segundo.entrega_uuid)
        self.assertEqual(RegistroCosecha.objects.count(), 2)
        self.assertEqual(segundo.registrada_en - primero.registrada_en, timedelta(seconds=30))

    def test_uuid_reintento_tiene_prioridad_sobre_cooldown_y_asignacion(self):
        identificador = uuid.uuid4()
        primero, _ = self.registrar(entrega_uuid=identificador, cantidad=2)
        self.huerto.tipo_unidad = 'CAPACHO'
        self.huerto.tarifa_pago = 900
        self.huerto.save()
        self.assertTrue(self.formulario(2, identificador).is_valid())
        repetido, creado = self.registrar(segundos=1, entrega_uuid=identificador, cantidad=2)
        self.assertFalse(creado)
        self.assertEqual(repetido.pk, primero.pk)
        self.assertEqual((repetido.unidad_aplicada, repetido.tarifa_aplicada), ('CAJA', 500))
        trabajador = self.cosechador
        trabajador.cuartel_asignado = None
        trabajador.save()
        repetido, creado = self.registrar(segundos=2, entrega_uuid=identificador, cantidad=2)
        self.assertFalse(creado)
        self.assertEqual(repetido.pk, primero.pk)

    def test_uuid_con_carga_diferente_no_es_reintento(self):
        identificador = uuid.uuid4()
        self.registrar(entrega_uuid=identificador)
        with self.assertRaisesMessage(ValidationError, 'otra entrega'):
            self.registrar(entrega_uuid=identificador, cantidad=2)

    def test_intervalo_configurable_por_trabajador(self):
        self.registrar()
        with override_settings(COSECHA_INTERVALO_SEGUNDOS=5):
            with self.assertRaises(ValidationError):
                self.registrar(segundos=4)
            self.assertTrue(self.registrar(segundos=5)[1])
        otro = Trabajador.objects.create(rut='33333333-3', usuario=self.perfil.usuario.__class__.objects.create_user(username='otro'),
                                         cargo='Temporero/a', cuartel_asignado=self.cosechador.cuartel_asignado)
        with patch('administracion.services.timezone.now', return_value=self.ahora):
            self.assertTrue(registrar_cosecha(usuario=self.usuario, trabajador_rut=otro.pk, cantidad=1)[1])

    def test_errores_no_consumen_el_intervalo(self):
        with patch('administracion.tarifas_automaticas.obtener_tarifa_automatica', side_effect=RuntimeError('Fallo simulado')) as obtener:
            with self.assertRaises(RuntimeError):
                self.registrar()
            obtener.assert_called_once()
        self.cosechador.refresh_from_db()
        self.assertIsNone(self.cosechador.ultima_entrega_en)
        self.assertIsNone(self.cosechador.ultima_entrega_uuid)
        self.assertTrue(self.registrar()[1])

    def test_otra_reserva_no_puede_sobrescribirse_ni_liberarse(self):
        primero, segundo = uuid.uuid4(), uuid.uuid4()
        anterior = control_entregas.reservar_entrega(self.cosechador, primero, self.ahora, 30)
        with self.assertRaises(ValidationError):
            control_entregas.reservar_entrega(self.cosechador, segundo, self.ahora, 30)
        control_entregas.liberar_reserva(self.cosechador, segundo, self.ahora, anterior)
        self.cosechador.refresh_from_db()
        self.assertEqual(self.cosechador.ultima_entrega_uuid, primero)

    def test_fecha_hora_estable_e_historico_sin_conversion(self):
        registro, _ = self.registrar(cantidad=2.5)
        registro.refresh_from_db()
        self.assertEqual(registro.registrada_en, self.ahora)
        self.huerto.tarifa_pago = 999
        self.huerto.save()
        registro.cantidad = 3
        registro.save()
        registro.refresh_from_db()
        self.assertEqual(registro.registrada_en, self.ahora)
        self.assertEqual(registro.tarifa_aplicada, 500)

    def test_entrega_directa_reciente_tambien_bloquea(self):
        tarifa = Tarifa.objects.create(nombre='Prueba', precio=1)
        RegistroCosecha.objects.create(trabajador=self.cosechador, cuartel=self.cosechador.cuartel_asignado,
                                      tarifa=tarifa, cantidad=1, registrada_en=self.ahora)
        with self.assertRaises(ValidationError):
            self.registrar(segundos=1)

    def test_pagina_muestra_aceptacion_y_rechazo(self):
        self.client.force_login(self.usuario)
        with patch('administracion.services.timezone.now', return_value=self.ahora):
            datos = {'trabajador': self.cosechador.pk, 'cantidad': 1, 'entrega_uuid': str(uuid.uuid4())}
            respuesta = self.client.post(self.url, datos, follow=True)
            self.assertContains(respuesta, 'Entrega registrada')
            datos['entrega_uuid'] = str(uuid.uuid4())
            self.assertContains(self.client.post(self.url, datos), 'Espera 30 segundos')
        self.assertEqual(RegistroCosecha.objects.count(), 1)

    def test_confirmacion_capacho_singular_y_cantidades_manuales_otras_unidades(self):
        self.client.force_login(self.usuario)
        for i, unidad in enumerate(('CAPACHO', 'KG', 'CAJA', 'BIN')):
            with self.subTest(unidad=unidad):
                self.huerto.tipo_unidad = unidad
                self.huerto.save()
                cantidad = 1 if unidad == 'CAPACHO' else 2.5
                datos = {'trabajador': self.cosechador.pk, 'cantidad': cantidad, 'entrega_uuid': str(uuid.uuid4())}
                with patch('administracion.services.timezone.now', return_value=self.ahora + timedelta(seconds=i * 31)):
                    respuesta = self.client.post(self.url, datos, follow=True)
                registro = RegistroCosecha.objects.order_by('-pk').first()
                self.assertEqual((registro.cantidad, registro.unidad_aplicada), (cantidad, unidad))
                if unidad == 'CAPACHO':
                    self.assertContains(respuesta, 'Entrega registrada: 1 capacho')
                    self.assertNotContains(respuesta, 'Entrega registrada: 1 Capachos')


class ControlNativoTests(SimpleTestCase):
    def setUp(self):
        self.ahora = timezone.now()
        self.trabajador = SimpleNamespace(pk='11111111-1')
        self.registros = Mock()
        self.registros.find_one.return_value = None
        self.trabajadores = Mock()
        self.trabajadores.find_one_and_update.return_value = {'ultima_entrega_en': None, 'ultima_entrega_uuid': None}
        self.metadatos = Mock()
        self.metadatos.find_one.side_effect = lambda filtro: {'fields': {
            'registrada_en': {'type_code': 'date'}, 'ultima_entrega_en': {'type_code': 'date'},
            'ultima_entrega_uuid': {'type_code': 'string'},
        }}
        self.conexion = Mock(vendor='djongo')
        self.conexion.connection = {
            RegistroCosecha._meta.db_table: self.registros, Trabajador._meta.db_table: self.trabajadores,
            '__schema__': self.metadatos,
        }

    def test_reserva_atomica_nativa_y_conflicto(self):
        identificador = uuid.uuid4()
        with patch.object(control_entregas, 'connection', self.conexion):
            self.assertEqual(control_entregas.reservar_entrega(self.trabajador, identificador, self.ahora, 30), (None, None))
            filtro, cambios = self.trabajadores.find_one_and_update.call_args.args
            self.assertEqual(filtro['rut'], self.trabajador.pk)
            self.assertIn('$or', filtro)
            self.assertEqual(cambios['$set']['ultima_entrega_uuid'], identificador.hex)
            self.trabajadores.find_one_and_update.return_value = None
            self.trabajadores.find_one.return_value = {'ultima_entrega_en': control_entregas.fecha_mongo(self.ahora)}
            with self.assertRaises(ValidationError):
                control_entregas.reservar_entrega(self.trabajador, uuid.uuid4(), self.ahora, 30)

    def test_migracion_pendiente_impide_escribir(self):
        self.metadatos.find_one.side_effect = None
        self.metadatos.find_one.return_value = None
        with patch.object(control_entregas, 'connection', self.conexion), self.assertRaisesMessage(ValidationError, '0013'):
            control_entregas.reservar_entrega(self.trabajador, uuid.uuid4(), self.ahora, 30)
        self.trabajadores.find_one_and_update.assert_not_called()

    def test_configuracion_invalida_falla_cerrada(self):
        for valor in (-1, True, 'texto', 1.5):
            with self.subTest(valor=valor), override_settings(COSECHA_INTERVALO_SEGUNDOS=valor), self.assertRaises(ImproperlyConfigured):
                control_entregas.intervalo_minimo()


class MigracionHoraTests(TransactionTestCase):
    def test_horas_antiguas_desconocidas_y_relaciones_conservadas(self):
        from django.contrib.auth.models import User
        estado = ProjectState.from_apps(apps)
        for modelo, campo in (('registrocosecha', 'registrada_en'), ('trabajador', 'ultima_entrega_en'), ('trabajador', 'ultima_entrega_uuid')):
            RemoveField(modelo, campo).state_forwards('administracion', estado)
        estado.models['administracion', 'trabajador'].options['db_table'] = 'prueba_trabajador_hora'
        estado.models['administracion', 'registrocosecha'].options['db_table'] = 'prueba_registro_hora'
        TrabajadorAnterior = estado.apps.get_model('administracion', 'Trabajador')
        RegistroAnterior = estado.apps.get_model('administracion', 'RegistroCosecha')
        with connection.schema_editor() as editor:
            editor.create_model(TrabajadorAnterior)
            editor.create_model(RegistroAnterior)
        try:
            usuario = User.objects.create(username='historico')
            predio = Predio.objects.create(nombre='Prueba', ubicacion='Prueba')
            huerto = Huerto.objects.create(nombre='Prueba', predio=predio)
            cuartel = Cuartel.objects.create(nombre='Prueba', huerto=huerto, hectareas=1)
            tarifa = Tarifa.objects.create(nombre='Prueba', precio=100)
            trabajador = TrabajadorAnterior.objects.create(rut='11111111-1', usuario_id=usuario.pk)
            registro = RegistroAnterior.objects.create(trabajador=trabajador, cuartel_id=cuartel.pk, tarifa_id=tarifa.pk, cantidad=2)
            modulo = import_module('administracion.migrations.0013_hora_y_control_entregas')
            with connection.schema_editor(atomic=False) as editor:
                estado = modulo.Migration('0013_hora_y_control_entregas', 'administracion').apply(estado, editor)
            TrabajadorAnterior = estado.apps.get_model('administracion', 'Trabajador')
            RegistroAnterior = estado.apps.get_model('administracion', 'RegistroCosecha')
            nuevo = RegistroAnterior.objects.get(pk=registro.pk)
            self.assertIsNone(nuevo.registrada_en)
            self.assertEqual(nuevo.entrega_uuid, registro.entrega_uuid)
            self.assertEqual(nuevo.trabajador_id, trabajador.pk)
            self.assertIsNone(TrabajadorAnterior.objects.get(pk=trabajador.pk).ultima_entrega_en)
        finally:
            with connection.schema_editor() as editor:
                editor.delete_model(RegistroAnterior)
                editor.delete_model(TrabajadorAnterior)


class MigracionHoraNativaTests(SimpleTestCase):
    def setUp(self):
        from tests_ejecutor_migraciones import BaseSimulada
        self.base = BaseSimulada()
        for nombre in ('__schema__', RegistroCosecha._meta.db_table, Trabajador._meta.db_table):
            self.base.create_collection(nombre)
        for nombre in (RegistroCosecha._meta.db_table, Trabajador._meta.db_table):
            self.base['__schema__'].insert_one({'name': nombre, 'fields': {}})
        self.base[RegistroCosecha._meta.db_table].insert_one({'id': 1, 'cantidad': 2})
        self.base[Trabajador._meta.db_table].insert_one({'rut': '11111111-1'})
        self.conexion = Mock(vendor='djongo', connection=self.base)
        self.editor = Mock(connection=self.conexion)
        self.modulo = import_module('administracion.migrations.0013_hora_y_control_entregas')

    def test_migracion_nativa_reanudable_no_inventa_horas_ni_genera_sql(self):
        self.modulo.preparar_hora(apps, self.editor)
        registro = self.base[RegistroCosecha._meta.db_table].find_one({'id': 1})
        self.assertIsNone(registro['registrada_en'])
        self.assertEqual(registro['cantidad'], 2)
        trabajador = self.base[Trabajador._meta.db_table].find_one({'rut': '11111111-1'})
        self.assertIsNone(trabajador['ultima_entrega_en'])
        self.assertIsNone(trabajador['ultima_entrega_uuid'])
        instante = control_entregas.fecha_mongo(timezone.now())
        self.base[RegistroCosecha._meta.db_table].update_one({'id': 1}, {'$set': {'registrada_en': instante}})
        antes = {nombre: deepcopy(coleccion.documentos) for nombre, coleccion in self.base.colecciones.items()}
        self.modulo.preparar_hora(apps, self.editor)
        self.assertEqual({n: c.documentos for n, c in self.base.colecciones.items()}, antes)
        self.editor.execute.assert_not_called()
        self.editor.add_field.assert_not_called()

    def test_metadata_incompatible_detiene_todo_antes_de_escribir(self):
        self.base['__schema__'].update_one(
            {'name': Trabajador._meta.db_table}, {'$set': {'fields.ultima_entrega_en': {'type_code': 'string'}}},
        )
        antes = {nombre: deepcopy(coleccion.documentos) for nombre, coleccion in self.base.colecciones.items()}
        with self.assertRaises(RuntimeError):
            self.modulo.preparar_hora(apps, self.editor)
        self.assertEqual({n: c.documentos for n, c in self.base.colecciones.items()}, antes)
