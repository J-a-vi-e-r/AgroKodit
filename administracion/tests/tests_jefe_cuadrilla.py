from .apoyo_administrador import administrador_ficticio
"""Pruebas con datos ficticios; ejecutar solo con la configuración local aislada."""
import importlib
import re
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from ..forms import CuadrillaForm
from ..models import (AsignacionJefeCuadrilla, BinCuadrilla, Cuadrilla, JornadaCuadrilla,
                     MiembroCuadrilla, RegistroCosecha, Tarifa, Trabajador)
from ..panel_jefe import asignaciones_disponibles, cuadrillas_del_jefe
from ..permisos import es_jefe_cuadrilla
from ..services import registrar_cosecha
from ..servicios_cuadrillas import guardar_cuadrilla, obtener_jornada, registrar_bin


@override_settings(COSECHA_INTERVALO_SEGUNDOS=0)
class JefeCuadrillaTests(TestCase):
    def setUp(self):
        from .tests_cuadrillas import CuadrillaTests
        CuadrillaTests.setUp(self)
        self.jefe = User.objects.create_user(username='jefe-local', password='Solo-local-2026!', first_name='Jefe ficticio')
        self.perfil_jefe = Trabajador.objects.create(rut='44444444-4', usuario=self.jefe, cargo='Jefe/a de Cuadrilla')
        self.otro_jefe = User.objects.create_user(username='otro-jefe', first_name='Jefe ajeno')
        Trabajador.objects.create(rut='55555555-5', usuario=self.otro_jefe, cargo='Jefe de Cuadrilla/a')
        self.admin = User.objects.create_user(username='admin-local', is_staff=True)
        administrador_ficticio(self.admin)
        self.ajena = Cuadrilla.objects.create(nombre='Cuadrilla ajena reservada', cuartel=self.cuadrilla.cuartel, planillera=self.usuario)
        AsignacionJefeCuadrilla.objects.create(cuadrilla=self.cuadrilla, jefe=self.jefe)
        AsignacionJefeCuadrilla.objects.create(cuadrilla=self.ajena, jefe=self.otro_jefe)
        self.url = reverse('jefe_cuadrilla')
        self.client.force_login(self.jefe)

    def entrega(self, **cambios):
        datos = dict(usuario=self.usuario, trabajador_rut=self.cosechador.pk, cantidad=1, entrega_uuid=uuid.uuid4())
        datos.update(cambios)
        return registrar_cosecha(**datos)[0]

    def datos_cuadrilla(self, **cambios):
        datos = {'nombre': self.cuadrilla.nombre, 'cuartel': self.cuadrilla.cuartel_id,
                 'modalidad_pago': self.cuadrilla.modalidad_pago, 'planillera': self.usuario.pk,
                 'trabajadores': [self.cosechador.pk, self.otro.pk], 'jefe': self.jefe.pk}
        datos.update(cambios)
        return datos

    def test_login_panel_y_next_seguros_sin_permisos_administrativos(self):
        self.client.logout()
        for destino in ('/planillera/', '/cuadrillas/', 'https://otro.invalid/', '/accounts/login/'):
            respuesta = self.client.post(reverse('login'), {'username': self.jefe.username, 'password': 'Solo-local-2026!', 'next': destino})
            self.assertEqual(respuesta.url, self.url)
            self.client.logout()
        respuesta = self.client.post(reverse('login'), {'username': self.jefe.username, 'password': 'Solo-local-2026!', 'next': self.url + '?fecha=2026-01-02'})
        self.assertEqual(respuesta.url, self.url + '?fecha=2026-01-02')
        self.assertRedirects(self.client.get(reverse('inicio')), self.url)
        self.jefe.refresh_from_db()
        self.assertFalse(self.jefe.is_staff)
        self.assertFalse(self.jefe.is_superuser)
        self.assertFalse(self.jefe.user_permissions.exists())

    def test_variantes_existentes_del_cargo_y_cuenta_inactiva(self):
        for cargo in ('Jefe/a de Cuadrilla', 'Jefe de Cuadrilla/a', ' JEFE DE CUADRILLA '):
            self.perfil_jefe.cargo = cargo
            self.perfil_jefe.save()
            self.assertTrue(es_jefe_cuadrilla(self.jefe))
            self.assertEqual(self.client.get(self.url).status_code, 200)
        self.jefe.is_active = False
        self.assertFalse(es_jefe_cuadrilla(self.jefe))
        self.assertFalse(es_jefe_cuadrilla(AnonymousUser()))

    def test_sesion_y_roles_obligatorios(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        for usuario in (self.usuario, self.cosechador.usuario, self.admin):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            with self.assertRaises(PermissionDenied):
                list(cuadrillas_del_jefe(usuario))

    def test_solo_cuadrillas_asignadas_y_rechazo_de_identificadores_ajenos(self):
        respuesta = self.client.get(self.url)
        self.assertContains(respuesta, self.cuadrilla.nombre)
        self.assertNotContains(respuesta, self.ajena.nombre)
        for clave in (self.ajena.pk, uuid.uuid4(), 'no-es-uuid'):
            self.assertEqual(self.client.get(self.url, {'cuadrilla': clave}).status_code, 404)
        self.assertEqual(list(cuadrillas_del_jefe(self.jefe)), [self.cuadrilla])

    def test_varias_cuadrillas_para_un_mismo_jefe(self):
        AsignacionJefeCuadrilla.objects.filter(cuadrilla=self.ajena).update(jefe=self.jefe)
        respuesta = self.client.get(self.url, {'cuadrilla': self.ajena.pk})
        self.assertEqual(len(respuesta.context['asignadas']), 2)
        self.assertEqual(respuesta.context['cuadrilla_actual'].pk, self.ajena.pk)

    def test_integrantes_sin_rut_ni_qr_y_sin_funciones_de_administracion(self):
        respuesta = self.client.get(self.url)
        self.assertContains(respuesta, 'Cosechador de prueba')
        self.assertContains(respuesta, 'Otra persona')
        self.assertNotContains(respuesta, self.cosechador.rut)
        self.assertNotContains(respuesta, str(self.cosechador.qr_uuid))
        self.assertNotContains(respuesta, 'Gestión de Cuadrillas')
        self.assertNotContains(respuesta, 'Sincronizar pendientes')
        self.assertEqual(self.client.get(reverse('cuadrillas')).status_code, 403)
        self.assertEqual(self.client.get(reverse('planillera')).status_code, 403)

    def test_consulta_no_escribe_y_respuestas_no_cacheables(self):
        self.entrega()
        registrar_bin(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, entrega_uuid=uuid.uuid4())
        modelos = (RegistroCosecha, BinCuadrilla, JornadaCuadrilla, Tarifa, Trabajador)
        antes = [list(m.objects.values()) for m in modelos]
        with CaptureQueriesContext(connection) as consultas:
            respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('no-store', respuesta['Cache-Control'])
        self.assertFalse(any(q['sql'].lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE', 'CREATE')) for q in consultas))
        self.assertFalse(any(re.search(r'\bJOIN\b', q['sql'], re.I) for q in consultas))
        self.assertEqual(antes, [list(m.objects.values()) for m in modelos])
        self.assertEqual(self.client.post(self.url, {}).status_code, 405)
        seguro = Client(enforce_csrf_checks=True)
        seguro.force_login(self.jefe)
        self.assertEqual(seguro.post(self.url, {}).status_code, 403)

    def test_resumen_diario_semanal_unidades_y_modalidad_historica(self):
        hoy = datetime(2026, 11, 18, 12, tzinfo=timezone.utc)
        with patch('django.utils.timezone.now', return_value=hoy):
            aporte = self.entrega()
            registrar_bin(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, entrega_uuid=uuid.uuid4())
            jornada = obtener_jornada(self.cuadrilla, hoy.date() - timedelta(days=1), crear=True)
            RegistroCosecha.objects.create(trabajador=self.cosechador, cuartel=self.cuadrilla.cuartel,
                tarifa=aporte.tarifa, cantidad=2.5, unidad_aplicada='KG', tarifa_aplicada=600,
                jornada_cuadrilla=jornada)
            JornadaCuadrilla.objects.filter(pk=jornada.pk).update(modalidad_pago='INDIVIDUAL')
            vieja = obtener_jornada(self.cuadrilla, hoy.date() - timedelta(days=8), crear=True)
            BinCuadrilla.objects.create(jornada=vieja, planillera=self.usuario, tarifa_aplicada=10000)
            BinCuadrilla.objects.create(jornada=jornada, planillera=self.usuario, tarifa_aplicada=0)
            ajena = obtener_jornada(self.ajena, crear=True)
            BinCuadrilla.objects.create(jornada=ajena, planillera=self.usuario, tarifa_aplicada=99999)
            respuesta = self.client.get(self.url)
        resumen = respuesta.context['resumen']
        self.assertEqual((resumen['dia']['bines'], resumen['dia']['entregas']), (1, 1))
        self.assertEqual((resumen['semana']['bines'], resumen['semana']['entregas']), (2, 2))
        cantidades = {f['unidad']: f['cantidad'] for f in resumen['semana']['produccion']}
        self.assertEqual(cantidades, {'Capachos': 1, 'Kilos': 2.5})
        self.assertEqual(sum(f['aporte'] for f in resumen['historial']), 1)

    def test_historial_conserva_cuadrilla_aunque_cambie_el_integrante(self):
        self.entrega()
        MiembroCuadrilla.objects.filter(trabajador=self.cosechador).update(cuadrilla=self.ajena)
        jornada_ajena = obtener_jornada(self.ajena, crear=True)
        registro = RegistroCosecha.objects.first()
        RegistroCosecha.objects.create(trabajador=self.cosechador, cuartel=self.cuadrilla.cuartel,
            tarifa=registro.tarifa, cantidad=1, jornada_cuadrilla=jornada_ajena)
        respuesta = self.client.get(self.url)
        resumen = respuesta.context['resumen']
        self.assertEqual(resumen['semana']['entregas'], 1)
        self.assertEqual(resumen['integrantes'], [{'nombre': 'Otra persona'}])
        self.assertEqual(resumen['historial'][0]['nombre'], 'Cosechador de prueba')

    def test_no_inventa_atribucion_ni_unidad_de_entregas_antiguas(self):
        registro = self.entrega()
        RegistroCosecha.objects.filter(pk=registro.pk).update(unidad_aplicada=None, tarifa_aplicada=None, registrada_en=None)
        RegistroCosecha.objects.create(trabajador=self.cosechador, cuartel=self.cuadrilla.cuartel,
            tarifa=registro.tarifa, cantidad=7)
        respuesta = self.client.get(self.url)
        resumen = respuesta.context['resumen']
        self.assertEqual(resumen['semana']['entregas'], 1)
        self.assertEqual(resumen['semana']['sin_unidad'], 1)
        self.assertEqual(resumen['semana']['produccion'], [])
        self.assertContains(respuesta, 'Unidad desconocida')
        self.assertContains(respuesta, 'Desconocida')

    def test_fechas_invalidas_y_panel_vacio(self):
        for fecha in ('mal-formada', '2026-02-30', '9999-12-31'):
            self.assertEqual(self.client.get(self.url, {'fecha': fecha}).status_code, 400)
        AsignacionJefeCuadrilla.objects.filter(jefe=self.jefe).delete()
        self.assertContains(self.client.get(self.url), 'No tienes cuadrillas asignadas')

    def test_hora_de_chile_y_cantidades_sin_redondeos_arbitrarios(self):
        self.cuadrilla.modalidad_pago = 'INDIVIDUAL'
        self.cuadrilla.save()
        self.huerto.tipo_unidad = 'KG'
        self.huerto.save()
        momento = datetime(2026, 11, 18, 3, 30, tzinfo=timezone.utc)
        with patch('django.utils.timezone.now', return_value=momento):
            self.entrega(cantidad=0.1255)
            respuesta = self.client.get(self.url)
        self.assertContains(respuesta, '00:30:00')
        self.assertContains(respuesta, '0.1255')
        self.assertEqual(respuesta.context['resumen']['historial'][0]['cantidad_texto'], '0.1255')

    def test_ruta_antigua_de_eliminar_desactiva_y_conserva_la_asignacion_del_jefe(self):
        registro = self.entrega()
        self.client.force_login(self.admin)
        respuesta = self.client.get(reverse('trabajadores'))
        self.assertContains(respuesta, 'value="Jefe/a de Cuadrilla" selected')
        self.assertRedirects(self.client.post(reverse('eliminar_trabajador', args=[self.perfil_jefe.pk])), reverse('trabajadores'))
        self.assertTrue(AsignacionJefeCuadrilla.objects.filter(cuadrilla=self.cuadrilla, jefe=self.jefe).exists())
        self.jefe.refresh_from_db()
        self.assertFalse(self.jefe.is_active)
        self.assertTrue(Trabajador.objects.filter(pk=self.perfil_jefe.pk).exists())
        self.assertTrue(Cuadrilla.objects.filter(pk=self.cuadrilla.pk).exists())
        self.assertTrue(RegistroCosecha.objects.filter(pk=registro.pk).exists())
        self.assertEqual(MiembroCuadrilla.objects.filter(cuadrilla=self.cuadrilla).count(), 2)

    def test_paginacion_de_historial_y_bines(self):
        registro = self.entrega()
        for _ in range(26):
            RegistroCosecha.objects.create(trabajador=self.cosechador, cuartel=self.cuadrilla.cuartel,
                tarifa=registro.tarifa, cantidad=1, unidad_aplicada='CAPACHO', tarifa_aplicada=0,
                jornada_cuadrilla=registro.jornada_cuadrilla)
            BinCuadrilla.objects.create(jornada=registro.jornada_cuadrilla, planillera=self.usuario, tarifa_aplicada=10000)
        respuesta = self.client.get(self.url, {'pagina': 2, 'pagina_bines': 2})
        self.assertEqual(len(respuesta.context['pagina']), 2)
        self.assertEqual(len(respuesta.context['pagina_bines']), 1)
        self.assertEqual(respuesta.context['resumen']['semana']['entregas'], 27)

    def test_admin_asigna_cambia_y_quita_jefe_sin_tocar_cosechas(self):
        registro = self.entrega()
        self.client.force_login(self.admin)
        url = reverse('editar_cuadrilla', args=[self.cuadrilla.pk])
        self.assertEqual(self.client.get(url).context['formulario'].initial['jefe'], self.jefe.pk)
        for jefe in (self.otro_jefe.pk, self.jefe.pk, ''):
            self.assertRedirects(self.client.post(url, self.datos_cuadrilla(jefe=jefe)), reverse('cuadrillas'))
            asignacion = AsignacionJefeCuadrilla.objects.filter(cuadrilla=self.cuadrilla).first()
            self.assertEqual(asignacion.jefe_id if asignacion else '', jefe)
            registro.refresh_from_db()
            self.assertEqual((registro.cantidad, registro.tarifa_aplicada), (1, 0))
        self.assertEqual(MiembroCuadrilla.objects.filter(cuadrilla=self.cuadrilla).count(), 2)

    def test_post_antiguo_sin_campo_jefe_conserva_su_asignacion(self):
        datos = self.datos_cuadrilla()
        datos.pop('jefe')
        guardar_cuadrilla(usuario=self.admin, datos=datos, instancia=self.cuadrilla)
        self.assertEqual(AsignacionJefeCuadrilla.objects.get(cuadrilla=self.cuadrilla).jefe_id, self.jefe.pk)

    def test_no_permite_asignar_otro_cargo_o_inactivo_y_no_dos_jefes(self):
        for usuario in (self.usuario, self.cosechador.usuario, self.admin):
            self.assertFalse(CuadrillaForm(self.datos_cuadrilla(jefe=usuario.pk), instancia=self.cuadrilla).is_valid())
            with self.assertRaises(ValidationError):
                AsignacionJefeCuadrilla(cuadrilla=self.cuadrilla, jefe=usuario).clean()
        self.jefe.is_active = False
        self.jefe.save()
        self.assertFalse(CuadrillaForm(self.datos_cuadrilla(), instancia=self.cuadrilla).is_valid())
        with self.assertRaises(IntegrityError), transaction.atomic():
            AsignacionJefeCuadrilla.objects.create(cuadrilla=self.cuadrilla, jefe=self.otro_jefe)
        with self.assertRaises(PermissionDenied):
            guardar_cuadrilla(usuario=self.otro_jefe, datos=self.datos_cuadrilla())

    def test_migracion_pendiente_no_rompe_las_funciones_actuales(self):
        with patch('administracion.panel_jefe.asignaciones_disponibles', return_value=False):
            respuesta = self.client.get(self.url)
            self.assertContains(respuesta, 'pendiente de habilitación')
            self.client.force_login(self.admin)
            self.assertContains(self.client.get(reverse('cuadrillas')), 'Las demás funciones siguen disponibles')
            datos = self.datos_cuadrilla()
            datos.pop('jefe')
            guardar_cuadrilla(usuario=self.admin, datos=datos, instancia=self.cuadrilla)
            self.assertEqual(AsignacionJefeCuadrilla.objects.get(cuadrilla=self.cuadrilla).jefe_id, self.jefe.pk)
            self.assertFalse(CuadrillaForm(self.datos_cuadrilla(), instancia=self.cuadrilla).is_valid())

    def test_traduccion_djongo_de_migracion_y_consultas_sin_conexion(self):
        import djongo
        from djongo.base import DatabaseWrapper
        from djongo.sql2mongo.query import Query
        self.assertEqual(djongo.__version__, '1.3.7')
        migracion = importlib.import_module('administracion.migrations.0017_asignacion_jefe_cuadrilla').Migration('0017', 'administracion')
        self.assertEqual(len(migracion.operations), 1)
        self.assertEqual(migracion.operations[0].name, 'AsignacionJefeCuadrilla')
        self.assertIn(('administracion', '0016_trazabilidad_cosecha'), migracion.dependencies)
        backend = DatabaseWrapper({'NAME': 'solo_simulado', 'ENGINE': 'djongo'}, alias='solo_simulado')
        from django.apps import apps
        from django.db.migrations.state import ProjectState
        from django.db.migrations import DeleteModel
        estado = ProjectState.from_apps(apps)
        DeleteModel('AsignacionJefeCuadrilla').state_forwards('administracion', estado)
        nuevo = migracion.mutate_state(estado).apps.get_model('administracion', 'AsignacionJefeCuadrilla')
        base = MagicMock()
        propiedades = SimpleNamespace(enforce_schema=False, cached_collections={'__schema__'})
        with patch.object(backend, 'ensure_connection', side_effect=AssertionError('Sin conexión real')):
            with backend.schema_editor(collect_sql=True, atomic=False) as editor:
                editor.create_model(nuevo)
            for sql in editor.collected_sql:
                self.assertNotIn('SET DEFAULT', sql)
                # collect_sql añade «;» para un archivo; execute entrega el SQL sin ese sufijo.
                Query(MagicMock(), base, propiedades, sql.rstrip(';'), ())
            for consulta in (AsignacionJefeCuadrilla.objects.filter(jefe_id=self.jefe.pk),
                             Cuadrilla.objects.filter(pk__in=[self.cuadrilla.pk]),
                             JornadaCuadrilla.objects.filter(cuadrilla_id=self.cuadrilla.pk),
                             RegistroCosecha.objects.filter(jornada_cuadrilla_id__in=[uuid.uuid4()]),
                             BinCuadrilla.objects.filter(jornada_id__in=[uuid.uuid4()])):
                sql, parametros = consulta.query.get_compiler(connection=backend).as_sql()
                self.assertNotIn('JOIN', sql.upper())
                list(Query(MagicMock(), base, propiedades, sql, parametros))
        base[AsignacionJefeCuadrilla._meta.db_table].create_index.assert_any_call('cuadrilla_id', unique=True, name='__primary_key__')

    def test_comprobacion_esquema_djongo_exige_indice_unico_y_metadatos(self):
        tabla = AsignacionJefeCuadrilla._meta.db_table
        base = MagicMock()
        base.list_collection_names.return_value = [tabla]
        base['__schema__'].find_one.return_value = {'fields': {'cuadrilla_id': {}, 'jefe_id': {}}}
        base[tabla].index_information.return_value = {'__primary_key__': {'key': [('cuadrilla_id', 1)], 'unique': True}}
        conexion = SimpleNamespace(vendor='djongo', connection=base, ensure_connection=lambda: None)
        with patch('administracion.panel_jefe.connection', conexion):
            self.assertTrue(asignaciones_disponibles())
            base[tabla].index_information.return_value = {}
            self.assertFalse(asignaciones_disponibles())
            base.list_collection_names.return_value = []
            self.assertFalse(asignaciones_disponibles())
        base.create_collection.assert_not_called()
