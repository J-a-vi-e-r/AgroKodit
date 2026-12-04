import importlib
import uuid
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from ..models import Cuadrilla, MiembroCuadrilla, JornadaCuadrilla, BinCuadrilla, Trabajador, RegistroCosecha
from ..services import registrar_cosecha
from ..servicios_cuadrillas import registrar_bin, cerrar_jornada, obtener_jornada, resumen_jornada, reservar_jornada


@override_settings(COSECHA_INTERVALO_SEGUNDOS=0)
class CuadrillaTests(TestCase):
    def setUp(self):
        from .tests_planillera import PlanilleraTests
        PlanilleraTests.setUp(self)
        self.huerto.tipo_unidad = 'BIN'
        self.huerto.tarifa_pago = 10001
        self.huerto.save()
        self.cuadrilla = Cuadrilla.objects.create(nombre='Cuadrilla ficticia', cuartel=self.cosechador.cuartel_asignado, planillera=self.usuario)
        MiembroCuadrilla.objects.create(trabajador=self.cosechador, cuadrilla=self.cuadrilla)
        otro = User.objects.create_user(username='tercero', first_name='Otra persona')
        self.otro = Trabajador.objects.create(rut='33333333-3', usuario=otro, cargo='Temporero/a', cuartel_asignado=self.cuadrilla.cuartel)
        MiembroCuadrilla.objects.create(trabajador=self.otro, cuadrilla=self.cuadrilla)
        self.client.force_login(self.usuario)

    def aporte(self, trabajador=None, **cambios):
        datos = dict(usuario=self.usuario, trabajador_rut=(trabajador or self.cosechador).pk, cantidad=1, entrega_uuid=uuid.uuid4())
        datos.update(cambios)
        return registrar_cosecha(**datos)

    def bin(self, **cambios):
        datos = dict(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, entrega_uuid=uuid.uuid4())
        datos.update(cambios)
        return registrar_bin(**datos)

    def resumen(self):
        return resumen_jornada(obtener_jornada(self.cuadrilla))

    def test_nombres_en_lote_solo_de_aportantes_con_orden_y_cuenta_inactiva(self):
        participantes = [self.cosechador, self.otro]
        for n in range(8):
            cuenta = User.objects.create_user(username='nombre-lote-' + str(n), first_name='Persona ' + str(n))
            trabajador = Trabajador.objects.create(rut='5000000' + str(n) + '-0', usuario=cuenta,
                cuartel_asignado=self.cuadrilla.cuartel, cargo='Temporero/a')
            MiembroCuadrilla.objects.create(trabajador=trabajador, cuadrilla=self.cuadrilla)
            participantes.append(trabajador)
        self.otro.usuario.first_name, self.otro.usuario.last_name = '<Ana> & Ñ', 'Ficticia'
        self.otro.usuario.save(update_fields=['first_name', 'last_name'])
        participantes[-1].usuario.first_name = ''
        participantes[-1].usuario.save(update_fields=['first_name'])
        nombres = {t.pk: t.usuario.get_full_name() or 'Nombre no disponible' for t in participantes}
        self.bin()
        jornada = obtener_jornada(self.cuadrilla)
        anteriores = 0
        for cantidad in (1, 2, 10):
            for trabajador in participantes[anteriores:cantidad]:
                self.aporte(trabajador)
            self.aporte(self.cosechador)  # Repetir aportes no requiere volver a leer su nombre.
            if cantidad >= 2:
                User.objects.filter(pk=self.otro.usuario_id).update(is_active=False)
            with self.subTest(participantes=cantidad), patch.object(
                    User.objects, 'in_bulk', wraps=User.objects.in_bulk) as obtener, CaptureQueriesContext(connection) as consultas:
                resultado = resumen_jornada(jornada)
            obtener.assert_called_once_with({t.usuario_id for t in participantes[:cantidad]})
            self.assertEqual(len(consultas), 4)
            self.assertTrue(all(c['sql'].lstrip().upper().startswith('SELECT') for c in consultas))
            self.assertEqual([f['trabajador_id'] for f in resultado['reparto']], sorted(t.pk for t in participantes[:cantidad]))
            self.assertEqual({f['trabajador_id']: f['nombre'] for f in resultado['reparto']},
                             {t.pk: nombres[t.pk] for t in participantes[:cantidad]})
            por_uuid = {str(r.entrega_uuid): nombres[r.trabajador_id] for r in RegistroCosecha.objects.filter(jornada_cuadrilla=jornada)}
            self.assertEqual({f['uuid']: f['nombre'] for f in resultado['registros']}, por_uuid)
            self.assertEqual(sum(f['monto'] for f in resultado['reparto']), 10001)
            anteriores = cantidad

    def test_resumen_vacio_no_consulta_usuarios(self):
        self.bin()
        jornada = obtener_jornada(self.cuadrilla)
        with patch.object(User.objects, 'in_bulk', wraps=User.objects.in_bulk) as obtener, self.assertNumQueries(2):
            resultado = resumen_jornada(jornada)
        obtener.assert_not_called()
        self.assertEqual((resultado['reparto'], resultado['registros']), ([], []))
        with self.assertNumQueries(0):
            self.assertEqual(resumen_jornada(None)['reparto'], [])

    def test_nombres_se_vuelven_a_leer_en_la_siguiente_consulta(self):
        self.aporte()
        jornada = obtener_jornada(self.cuadrilla)
        primero = resumen_jornada(jornada)
        User.objects.filter(pk=self.cosechador.usuario_id).update(first_name='Nombre actualizado', last_name='Ficticio')
        segundo = resumen_jornada(jornada)
        self.assertNotEqual(primero['reparto'][0]['nombre'], segundo['reparto'][0]['nombre'])
        self.assertEqual(segundo['reparto'][0]['nombre'], 'Nombre actualizado Ficticio')
        self.assertEqual(segundo['registros'][0]['nombre'], 'Nombre actualizado Ficticio')

    def test_usuario_faltante_conserva_la_excepcion_del_descriptor(self):
        self.aporte()
        jornada = obtener_jornada(self.cuadrilla)
        original = self.cosechador.usuario_id
        inexistente = max(User.objects.values_list('pk', flat=True)) + 1000
        try:
            # FK diferida únicamente en esta transacción SQLite ficticia.
            Trabajador.objects.filter(pk=self.cosechador.pk).update(usuario_id=inexistente)
            with self.assertRaises(User.DoesNotExist):
                resumen_jornada(jornada)
        finally:
            Trabajador.objects.filter(pk=self.cosechador.pk).update(usuario_id=original)

    def test_trabajador_faltante_conserva_key_error(self):
        aporte, _ = self.aporte()
        jornada = obtener_jornada(self.cuadrilla)
        try:
            RegistroCosecha.objects.filter(pk=aporte.pk).update(trabajador_id='sin-perfil')
            with self.assertRaises(KeyError) as error:
                resumen_jornada(jornada)
            self.assertEqual(error.exception.args, ('sin-perfil',))
        finally:
            RegistroCosecha.objects.filter(pk=aporte.pk).update(trabajador_id=self.cosechador.pk)

    def test_aporte_no_genera_pago_individual_ni_cambia_qr(self):
        qr = self.cosechador.qr_uuid
        registro, creado = self.aporte()
        self.assertTrue(creado)
        self.assertEqual((registro.unidad_aplicada, registro.cantidad, registro.tarifa_aplicada), ('CAPACHO', 1, 0))
        self.assertEqual(registro.tarifa.precio, 0)
        self.assertEqual(registro.jornada_cuadrilla.cuadrilla_id, self.cuadrilla.pk)
        self.cosechador.refresh_from_db()
        self.assertEqual(self.cosechador.qr_uuid, qr)
        with self.assertRaises(ValidationError):
            self.aporte(cantidad=2)

    def test_bines_uuid_tarifa_y_horas_historicas(self):
        clave = uuid.uuid4()
        primero, creado = self.bin(entrega_uuid=clave)
        self.assertTrue(creado)
        self.huerto.tarifa_pago = 20000
        self.huerto.save()
        repetido, creado = self.bin(entrega_uuid=clave)
        self.assertFalse(creado)
        self.assertEqual(repetido.pk, primero.pk)
        self.assertEqual(repetido.tarifa_aplicada, 10001)
        self.bin()
        resumen = self.resumen()
        self.assertEqual((resumen['cantidad_bines'], resumen['total']), (2, 30001))
        self.assertIsNotNone(primero.registrada_en)
        self.assertEqual(primero.planillera_id, self.usuario.pk)
        self.assertEqual(primero.jornada.fecha, timezone.localdate())

    def test_reparto_proporcional_y_redondeo_sin_perder_pesos(self):
        self.bin()
        self.aporte()
        self.aporte()
        self.aporte(self.otro)
        resumen = self.resumen()
        montos = {fila['trabajador_id']: fila['monto'] for fila in resumen['reparto']}
        self.assertEqual(montos, {self.cosechador.pk: 6667, self.otro.pk: 3334})
        self.assertEqual(sum(montos.values()), 10001)
        self.assertEqual(resumen['estado'], 'Provisional')

    def test_pendiente_y_confirmacion_de_cierre_obligatoria(self):
        self.bin()
        self.assertIn('Pendiente', self.resumen()['estado'])
        with self.assertRaises(ValidationError):
            cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
        self.aporte()
        with self.assertRaises(ValidationError):
            cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=False)
        jornada = cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
        self.assertIsNotNone(jornada.cerrada_en)
        self.assertEqual(jornada.cerrada_por_id, self.usuario.pk)
        self.assertEqual(self.resumen()['estado'], 'Confirmado')
        with self.assertRaises(ValidationError): self.bin()
        with self.assertRaises(ValidationError): self.aporte()
        self.assertIsNone(JornadaCuadrilla.objects.get(pk=jornada.pk).bloqueo)

    def test_reintentos_de_bin_y_aporte_tras_cierre(self):
        aporte, _ = self.aporte()
        bin, _ = self.bin()
        cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
        self.assertFalse(self.aporte(entrega_uuid=aporte.entrega_uuid)[1])
        self.assertFalse(self.bin(entrega_uuid=bin.pk)[1])
        self.assertEqual(RegistroCosecha.objects.count(), 1)
        self.assertEqual(BinCuadrilla.objects.count(), 1)

    def test_permisos_asignacion_y_cuartel(self):
        otro = User.objects.create_user(username='otra-planillera')
        Trabajador.objects.create(rut='44444444-4', usuario=otro, cargo='Planillera/o')
        with self.assertRaises(PermissionDenied): self.bin(usuario=otro)
        with self.assertRaises(PermissionDenied): self.aporte(usuario=otro)
        with self.assertRaises(PermissionDenied): self.bin(usuario=self.otro.usuario)
        self.cosechador.cuartel_asignado = None
        self.cosechador.save()
        with self.assertRaises(ValidationError): self.aporte()

    def test_bloqueo_compartido_impide_cierre_y_entregas_simultaneas(self):
        self.bin()
        self.aporte()
        jornada = obtener_jornada(self.cuadrilla)
        with reservar_jornada(jornada):
            with self.assertRaises(ValidationError): self.bin()
            with self.assertRaises(ValidationError): self.aporte()
            with self.assertRaises(ValidationError): cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
        self.assertIsNone(JornadaCuadrilla.objects.get(pk=jornada.pk).bloqueo)

    @override_settings(COSECHA_INTERVALO_SEGUNDOS=30)
    def test_aporte_qr_conserva_cooldown_y_prioridad_uuid(self):
        identificador = uuid.uuid4()
        primero, _ = self.aporte(trabajador_qr=self.cosechador.qr_uuid, entrega_uuid=identificador)
        self.assertFalse(self.aporte(trabajador_qr=self.cosechador.qr_uuid, entrega_uuid=identificador)[1])
        with self.assertRaises(ValidationError): self.aporte()
        with patch('administracion.services.timezone.now', return_value=primero.registrada_en + timedelta(seconds=30)):
            self.assertTrue(self.aporte()[1])

    def test_solo_aportes_misma_jornada_y_asignacion_historica(self):
        self.aporte()
        anterior = timezone.localdate() - timedelta(days=1)
        with patch('administracion.servicios_cuadrillas.timezone.localdate', return_value=anterior):
            self.aporte(self.otro)
            self.bin()
        self.assertEqual((self.resumen()['capachos'], self.resumen()['cantidad_bines']), (1, 0))
        MiembroCuadrilla.objects.filter(trabajador=self.cosechador).delete()
        self.assertEqual(self.resumen()['capachos'], 1)
        # Sin pertenencia actual se conserva el registro individual de BIN.
        individual, _ = self.aporte(cantidad=2)
        self.assertIsNone(individual.jornada_cuadrilla_id)
        self.assertEqual(individual.unidad_aplicada, 'BIN')

    def test_interfaz_post_qr_y_csrf(self):
        respuesta = self.client.get(reverse('planillera') + '?pestana=cuadrillas')
        self.assertContains(respuesta, 'Cuadrilla ficticia')
        self.assertContains(respuesta, '+1 bin')
        datos = respuesta.context['datos_trabajadores'][self.cosechador.pk]
        self.assertEqual((datos['tipo_unidad'], datos['aporte']), ('CAPACHO', True))
        datos_qr = self.client.get(reverse('identificar_qr'), {'identificador': self.cosechador.qr_uuid}).json()
        self.assertEqual((datos_qr['tipo_unidad'], datos_qr['tarifa']), ('CAPACHO', 0))
        clave = uuid.uuid4()
        datos = {'accion': 'bin', 'cuadrilla': str(self.cuadrilla.pk), 'entrega_uuid': str(clave)}
        self.assertEqual(self.client.post(reverse('planillera'), datos).status_code, 302)
        self.assertEqual(self.client.post(reverse('planillera'), datos).status_code, 302)
        self.assertEqual(BinCuadrilla.objects.count(), 1)
        from django.test import Client
        seguro = Client(enforce_csrf_checks=True)
        seguro.force_login(self.usuario)
        self.assertEqual(seguro.post(reverse('planillera'), datos).status_code, 403)

    def test_panel_trabajador_no_duplica_pago_de_capachos(self):
        self.bin()
        self.aporte()
        self.cosechador.recolectado_hoy = 100
        self.cosechador.recolectado_semana = 100
        self.cosechador.save()
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.client.get(reverse('inicio')).context['ganancia_hoy'], 0)
        cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
        self.assertEqual(self.client.get(reverse('inicio')).context['ganancia_hoy'], 10001)

    def test_migracion_aportes_nativa_no_altera_entregas_anteriores(self):
        migracion = importlib.import_module('administracion.migrations.0015_cuadrillas')
        editor = MagicMock()
        editor.connection.vendor = 'djongo'
        base, registros, esquema = MagicMock(), MagicMock(), MagicMock()
        editor.connection.connection = base
        tabla = RegistroCosecha._meta.db_table
        base.list_collection_names.return_value = [tabla, '__schema__']
        base.__getitem__.side_effect = lambda nombre: esquema if nombre == '__schema__' else registros
        esquema.find_one.return_value = {'fields': {}}
        esquema.update_one.return_value.matched_count = 1
        apps = MagicMock()
        apps.get_model.return_value = RegistroCosecha
        migracion.preparar_aportes(apps, editor)
        registros.update_many.assert_called_once_with({'jornada_cuadrilla_id': {'$exists': False}}, {'$set': {'jornada_cuadrilla_id': None}})
        editor.execute.assert_not_called()
        esquema.find_one.return_value = {'fields': {'jornada_cuadrilla_id': {'type_code': 'int'}}}
        registros.reset_mock()
        with self.assertRaises(RuntimeError): migracion.preparar_aportes(apps, editor)
        registros.update_many.assert_not_called()

    def test_configuracion_administrativa_valida(self):
        self.cuadrilla.full_clean()
        MiembroCuadrilla.objects.get(trabajador=self.cosechador).full_clean()
        self.huerto.tipo_unidad = 'CAPACHO'
        self.huerto.save()
        self.cuadrilla.refresh_from_db()
        with self.assertRaises(ValidationError): self.cuadrilla.full_clean()
        with self.assertRaises(ValidationError): self.bin()

    def test_filtros_y_reserva_traducibles_por_djongo(self):
        from djongo.base import DatabaseWrapper
        from djongo.sql2mongo.query import Query
        from django.db.models.sql.subqueries import UpdateQuery
        backend = DatabaseWrapper({'NAME': 'solo_simulado', 'ENGINE': 'djongo'}, alias='solo_simulado')
        jornada = obtener_jornada(self.cuadrilla, crear=True)
        consulta = JornadaCuadrilla.objects.filter(pk=jornada.pk, bloqueo__isnull=True, cerrada_en__isnull=True).query.chain(UpdateQuery)
        consulta.add_update_values({'bloqueo': uuid.uuid4()})
        with patch.object(backend, 'ensure_connection', side_effect=AssertionError('Sin conexión')):
            sql, parametros = consulta.get_compiler(connection=backend).as_sql()
            base = MagicMock()
            resultado = Query(MagicMock(), base, SimpleNamespace(enforce_schema=False, cached_collections=set()), sql, parametros)
            resultado.count()
            self.assertIn('IS NULL', sql)
            self.assertNotIn('JOIN', sql)


class MigracionCuadrillasLocalTests(TransactionTestCase):
    def test_0015_local_conserva_registros_individuales(self):
        from copy import deepcopy
        from django.apps import apps
        from django.db import connection
        from django.db.migrations import RemoveField, DeleteModel, CreateModel
        from django.db.migrations.state import ProjectState
        from ..models import Predio, Huerto, Cuartel, Tarifa
        estado = ProjectState.from_apps(apps)
        estado.models['administracion', 'registrocosecha'].options['db_table'] = 'prueba_entregas_pre_cuadrilla'
        RemoveField('registrocosecha', 'jornada_cuadrilla').state_forwards('administracion', estado)
        for nombre in ('reportejornada', 'asignacionjefecuadrilla', 'bincuadrilla', 'miembrocuadrilla', 'jornadacuadrilla', 'cuadrilla'):
            DeleteModel(nombre).state_forwards('administracion', estado)
        Anterior = estado.apps.get_model('administracion', 'RegistroCosecha')
        with connection.schema_editor() as editor:
            editor.create_model(Anterior)
        migracion = importlib.import_module('administracion.migrations.0015_cuadrillas').Migration('0015_cuadrillas', 'administracion')
        migracion.operations = deepcopy(migracion.operations)
        for operacion in migracion.operations:
            if isinstance(operacion, CreateModel):
                operacion.options['db_table'] = 'prueba_nuevo_' + operacion.name.lower()
        try:
            usuario = User.objects.create(username='historico-cuadrilla')
            predio = Predio.objects.create(nombre='Prueba', ubicacion='Ficticia')
            huerto = Huerto.objects.create(nombre='Prueba', predio=predio)
            cuartel = Cuartel.objects.create(nombre='Prueba', huerto=huerto, hectareas=1)
            trabajador = Trabajador.objects.create(rut='historico-1', usuario=usuario)
            tarifa = Tarifa.objects.create(nombre='Histórica', precio=100)
            clave = uuid.uuid4()
            registro = Anterior.objects.create(trabajador_id=trabajador.pk, cuartel_id=cuartel.pk, tarifa_id=tarifa.pk,
                cantidad=2, tarifa_aplicada=100, unidad_aplicada='CAPACHO', entrega_uuid=clave)
            with connection.schema_editor(atomic=False) as editor:
                estado = migracion.apply(estado, editor)
            Actual = estado.apps.get_model('administracion', 'RegistroCosecha')
            antiguo = Actual.objects.get(pk=registro.pk)
            self.assertEqual((antiguo.entrega_uuid, antiguo.cantidad, antiguo.tarifa_aplicada), (clave, 2, 100))
            self.assertIsNone(antiguo.jornada_cuadrilla_id)
            CuadrillaLocal = estado.apps.get_model('administracion', 'Cuadrilla')
            CuadrillaLocal.objects.create(nombre='Nueva', cuartel_id=cuartel.pk, planillera_id=usuario.pk)
            self.assertEqual(CuadrillaLocal.objects.count(), 1)
        finally:
            with connection.schema_editor() as editor:
                editor.delete_model(estado.apps.get_model('administracion', 'RegistroCosecha'))
                for nombre in ('BinCuadrilla', 'MiembroCuadrilla', 'JornadaCuadrilla', 'Cuadrilla'):
                    if ('administracion', nombre.lower()) in estado.models:
                        editor.delete_model(estado.apps.get_model('administracion', nombre))
