from .apoyo_administrador import administrador_ficticio
"""Datos ficticios en SQLite y traducción real Djongo con conexión Mongo simulada."""
import importlib
import json
import re
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.apps import apps
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, IntegrityError, transaction
from django.db.migrations.state import ProjectState
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from .. import reportes_jornada as reportes
from ..models import ReporteJornada, RegistroCosecha, BinCuadrilla, JornadaCuadrilla, Trabajador
from ..servicios_cuadrillas import cerrar_jornada, obtener_jornada, resumen_jornada


@override_settings(COSECHA_REPORTES_ACTIVOS=True, COSECHA_INTERVALO_SEGUNDOS=0)
class ReportesJornadaTests(TestCase):
    def setUp(self):
        from .tests_cuadrillas import CuadrillaTests
        CuadrillaTests.setUp(self)
        self.bin, _ = CuadrillaTests.bin(self)
        self.aporte, _ = CuadrillaTests.aporte(self)
        self.jornada = obtener_jornada(self.cuadrilla)
        self.client.force_login(self.usuario)

    def revision(self):
        return reportes.preparar_revision(self.usuario, self.jornada.pk)[2]

    def finalizar(self, **cambios):
        datos = dict(usuario=self.usuario, jornada_id=self.jornada.pk, token=cambios.get('token') or self.revision(),
                     confirmado=True, pendientes_dispositivo=0, otros_dispositivos_revisados=True)
        datos.update(cambios)
        return reportes.finalizar_con_reporte(**datos)

    def fotografia(self):
        return {m.__name__: list(m.objects.order_by('pk').values())
                for m in (RegistroCosecha, BinCuadrilla, JornadaCuadrilla, Trabajador)}

    def test_instante_unico_conserva_tarifas_produccion_y_reparto(self):
        registro, bin = list(RegistroCosecha.objects.values()), list(BinCuadrilla.objects.values())
        reporte = self.finalizar()
        datos = reportes.datos_reporte(reporte)
        self.assertEqual(ReporteJornada.objects.count(), 1)
        self.assertEqual((datos['entregas_registradas'], len(datos['bines']), datos['total']), (1, 1, '10001'))
        self.assertEqual((datos['entregas'][0]['tarifa'], datos['bines'][0]['tarifa']), (0, 10001))
        self.assertEqual(datos['reparto'][0]['monto'], '10001')
        self.assertEqual(reporte.estado, 'CONFIRMADO')
        self.assertEqual(registro, list(RegistroCosecha.objects.values()))
        self.assertEqual(bin, list(BinCuadrilla.objects.values()))

    def test_reintento_no_vuelve_a_cerrar_recalcular_ni_cambiar_fecha(self):
        token = self.revision()
        reporte = self.finalizar(token=token)
        original = list(ReporteJornada.objects.values())
        antes = self.fotografia()
        with patch('administracion.reportes_jornada.resumen_jornada', side_effect=AssertionError('No recalcular')):
            with patch('administracion.reportes_jornada.cerrar_jornada', side_effect=AssertionError('No repetir cierre')):
                repetido = reportes.finalizar_con_reporte(usuario=self.usuario, jornada_id=self.jornada.pk,
                    token=token, confirmado=True, pendientes_dispositivo=0, otros_dispositivos_revisados=True)
        self.assertEqual(repetido.pk, reporte.pk)
        self.assertEqual(original, list(ReporteJornada.objects.values()))
        self.assertEqual(antes, self.fotografia())

    def test_una_fila_por_jornada_indice_unico(self):
        reporte = self.finalizar()
        with self.assertRaises(IntegrityError), transaction.atomic():
            ReporteJornada.objects.create(jornada=self.jornada, responsable=self.usuario,
                                         instantanea=reporte.instantanea, huella=reporte.huella)
        self.assertEqual(ReporteJornada.objects.count(), 1)

    def test_pendientes_confirmacion_y_revision_de_otros_equipos_obligatorias(self):
        antes = self.fotografia()
        for cambio in ({'pendientes_dispositivo': 1}, {'pendientes_dispositivo': -1},
                       {'pendientes_dispositivo': True}, {'confirmado': False}, {'otros_dispositivos_revisados': False}):
            with self.assertRaises(ValidationError):
                self.finalizar(**cambio)
        self.assertEqual(antes, self.fotografia())
        self.assertEqual(ReporteJornada.objects.count(), 0)

    def test_revision_vencida_ajena_y_produccion_cambiada_no_cierran(self):
        from ..servicios_cuadrillas import registrar_bin
        token = self.revision()
        with self.assertRaises(ValidationError):
            self.finalizar(token='alterado')
        registrar_bin(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, entrega_uuid=uuid.uuid4())
        with self.assertRaisesMessage(ValidationError, 'Cambió la producción'):
            self.finalizar(token=token)
        self.jornada.refresh_from_db()
        self.assertIsNone(self.jornada.cerrada_en)
        self.assertIsNone(self.jornada.bloqueo)
        self.assertEqual(ReporteJornada.objects.count(), 0)

    def test_fallo_de_instantanea_no_cierra_ni_altera_cosechas(self):
        antes = self.fotografia()
        with patch('administracion.reportes_jornada.ReporteJornada.objects.update_or_create', side_effect=RuntimeError('Fallo ficticio')):
            with self.assertRaises(RuntimeError):
                self.finalizar()
        self.assertEqual(antes, self.fotografia())
        self.assertEqual(ReporteJornada.objects.count(), 0)

    def test_reportes_no_dependen_de_nombres_y_tarifas_actuales(self):
        reporte = self.finalizar()
        original = reporte.instantanea
        pdf = reportes.generar_pdf(reportes.datos_reporte(reporte))
        self.huerto.tarifa_pago = 99999
        self.huerto.save()
        self.cosechador.usuario.first_name = 'Nombre posterior'
        self.cosechador.usuario.save()
        self.cuadrilla.nombre = 'Cuadrilla posterior'
        self.cuadrilla.save()
        reporte.refresh_from_db()
        self.assertEqual(original, reporte.instantanea)
        self.assertEqual(pdf, reportes.generar_pdf(reportes.datos_reporte(reporte)))
        self.assertNotIn(b'Nombre posterior', pdf)
        self.assertIn(b'10.001', pdf)

    def test_cierre_y_copia_conservan_la_precision_real_de_bson(self):
        from bson import BSON
        from bson.codec_options import CodecOptions
        from django.utils import timezone
        ahora = timezone.now().replace(microsecond=123456)
        with patch('administracion.servicios_cuadrillas.timezone.now', return_value=ahora):
            reporte = self.finalizar()
        datos = reportes.datos_reporte(reporte)
        fecha = BSON.encode({'cierre': reporte.jornada.cerrada_en}).decode(codec_options=CodecOptions(tz_aware=True))['cierre']
        self.assertEqual(fecha.microsecond, 123000)
        self.assertEqual(datos['cerrada_en'], fecha.isoformat())

    def test_pdf_siempre_muestra_chile_aunque_cambie_zona_del_servidor(self):
        datos = reportes.datos_reporte(self.finalizar())
        normal = reportes.generar_pdf(datos)
        with override_settings(TIME_ZONE='UTC'):
            self.assertEqual(normal, reportes.generar_pdf(datos))

    def test_preliminar_get_y_descarga_no_crean_reportes_ni_cierran(self):
        antes = self.fotografia()
        url = reverse('revisar_cierre_jornada', args=[self.jornada.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        pdf = self.client.get(url, {'formato': 'pdf'})
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf['Content-Type'], 'application/pdf')
        self.assertIn(b'PRELIMINAR', pdf.content)
        self.assertEqual(antes, self.fotografia())
        self.assertEqual(ReporteJornada.objects.count(), 0)
        self.assertEqual(self.client.get(reverse('finalizar_jornada_reporte', args=[self.jornada.pk])).status_code, 405)

    def test_pdf_fallido_conserva_cierre_y_puede_reintentarse(self):
        url = reverse('finalizar_jornada_reporte', args=[self.jornada.pk])
        cuerpo = {'revision': self.revision(), 'confirmar': 'on', 'otros_dispositivos': 'on', 'pendientes_dispositivo': 0}
        with patch('administracion.reportes_jornada.generar_pdf', side_effect=RuntimeError('Error PDF ficticio')):
            with self.assertLogs('administracion.reportes_views', level='ERROR'):
                respuesta = self.client.post(url, cuerpo)
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(respuesta.json()['cerrada'])
        self.assertIn('instantánea', respuesta.json()['aviso'])
        antes = self.fotografia()
        self.assertEqual(self.client.post(url, cuerpo).status_code, 200)
        self.assertEqual(antes, self.fotografia())
        self.assertEqual(ReporteJornada.objects.count(), 1)
        pdf = self.client.get(reverse('reporte_jornada_pdf', args=[self.jornada.pk]))
        self.assertEqual(pdf.status_code, 200)
        self.assertIn('no-store', pdf['Cache-Control'])

    def test_permisos_por_responsable_y_admin_sin_cambios_de_asignacion(self):
        reporte = self.finalizar()
        url = reverse('reporte_jornada_pdf', args=[reporte.pk])
        otra = User.objects.create_user(username='reporte-ajeno')
        Trabajador.objects.create(rut='reporte-ajeno', usuario=otra, cargo='Planillera/o')
        self.client.force_login(otra)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertNotContains(self.client.get(reverse('reportes_jornada')), self.cuadrilla.nombre)
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.client.get(url).status_code, 403)
        admin = User.objects.create_user(username='admin-reporte', is_staff=True)
        administrador_ficticio(admin)
        self.client.force_login(admin)
        self.assertContains(self.client.get(reverse('reportes_jornada')), self.cuadrilla.nombre)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_csrf_y_servicio_de_cierre_actual_no_son_un_atajo(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.usuario)
        url = reverse('finalizar_jornada_reporte', args=[self.jornada.pk])
        self.assertEqual(cliente.post(url, {'confirmar': 'on'}).status_code, 403)
        antes = self.fotografia()
        self.client.post(reverse('planillera'), {'accion': 'cerrar', 'cuadrilla': self.cuadrilla.pk,
            'entrega_uuid': uuid.uuid4(), 'confirmar': 'on'})
        self.assertEqual(antes, self.fotografia())

    def test_despues_de_cerrar_no_se_anaden_aportes_ni_bines(self):
        from .tests_cuadrillas import CuadrillaTests
        self.finalizar()
        antes = self.fotografia()
        with self.assertRaises(ValidationError):
            CuadrillaTests.aporte(self)
        with self.assertRaises(ValidationError):
            CuadrillaTests.bin(self)
        self.assertEqual(antes, self.fotografia())

    def test_historico_cerrado_sin_reporte_no_se_reconstruye(self):
        cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
        with self.assertRaisesMessage(ValidationError, 'no se reconstruirá'):
            self.finalizar(token='cierre-antiguo-sin-reporte')
        self.assertEqual(ReporteJornada.objects.count(), 0)

    def test_datos_desconocidos_individuales_permanecen_nulos(self):
        JornadaCuadrilla.objects.filter(pk=self.jornada.pk).update(modalidad_pago='INDIVIDUAL')
        RegistroCosecha.objects.filter(pk=self.aporte.pk).update(unidad_aplicada=None, tarifa_aplicada=None, registrada_en=None)
        BinCuadrilla.objects.filter(pk=self.bin.pk).update(tarifa_aplicada=0)
        reporte = self.finalizar()
        datos = reportes.datos_reporte(reporte)
        self.assertIsNone(datos['entregas'][0]['tarifa'])
        self.assertIsNone(datos['entregas'][0]['unidad'])
        self.assertIsNone(datos['entregas'][0]['capturada_en'])
        self.assertEqual(datos['pendientes_tarifa'], 1)
        self.assertIn(b'tarifas', reportes.generar_pdf(datos))

    def test_integridad_impide_publicar_instantanea_alterada(self):
        reporte = self.finalizar()
        ReporteJornada.objects.filter(pk=reporte.pk).update(instantanea='{}')
        self.assertEqual(self.client.get(reverse('reporte_jornada_pdf', args=[reporte.pk])).status_code, 409)

    def test_relacion_protegida_y_responsable_no_se_eliminan_con_el_reporte(self):
        from django.db.models.deletion import ProtectedError
        from datetime import timedelta
        from django.utils import timezone
        jornada = obtener_jornada(self.cuadrilla, fecha=timezone.localdate() + timedelta(days=1), crear=True)
        usuario = User.objects.create_user(username='responsable-sin-otras-relaciones')
        reporte = ReporteJornada.objects.create(jornada=jornada, responsable=usuario, instantanea='{}', huella='0' * 64)
        for objeto in (jornada, usuario):
            with self.assertRaises(ProtectedError) as error:
                objeto.delete()
            self.assertIn(reporte, error.exception.protected_objects)
        self.assertEqual(ReporteJornada.objects.count(), 1)

    def test_cierre_de_fecha_anterior_no_se_aplica_accidentalmente_a_hoy(self):
        from datetime import timedelta
        from django.utils import timezone
        ayer = obtener_jornada(self.cuadrilla, fecha=timezone.localdate() - timedelta(days=1), crear=True)
        with self.assertRaisesMessage(ValidationError, 'jornada de hoy'):
            reportes.preparar_revision(self.usuario, ayer.pk)
        self.jornada.refresh_from_db()
        self.assertIsNone(self.jornada.cerrada_en)
        self.assertEqual(ReporteJornada.objects.count(), 0)

    def test_rechaza_indice_mongo_ausente_parcial_o_sin_unicidad(self):
        from djongo.base import DatabaseWrapper
        backend = DatabaseWrapper({'NAME': 'simulado', 'ENGINE': 'djongo'}, alias='reporte_indices')
        tabla = ReporteJornada._meta.db_table
        esquema, coleccion, base = MagicMock(), MagicMock(), MagicMock()
        backend.connection = base
        base.__getitem__.side_effect = lambda nombre: esquema if nombre == '__schema__' else coleccion
        esquema.find_one.return_value = {'fields': {f.column: {'type_code': f.db_type(backend)} for f in ReporteJornada._meta.concrete_fields}}
        with patch('administracion.reportes_jornada.connection', backend), patch.object(backend.introspection, 'table_names', return_value=[tabla]):
            for indice in ({}, {'key': [('jornada_id', 1)], 'unique': False},
                           {'key': [('jornada_id', 1)], 'unique': True, 'sparse': True},
                           {'key': [('jornada_id', 1)], 'unique': True, 'partialFilterExpression': {'estado': 'CONFIRMADO'}}):
                coleccion.index_information.return_value = {'prueba': indice}
                with self.assertRaises(ValidationError):
                    reportes.comprobar_esquema()
            coleccion.index_information.return_value = {'completo': {'key': [('jornada_id', 1)], 'unique': True}}
            reportes.comprobar_esquema()
        coleccion.insert_one.assert_not_called()
        coleccion.update_one.assert_not_called()

    def test_pdf_paginado_tiene_referencias_validas_y_texto_espanol(self):
        datos = reportes.datos_reporte(self.finalizar())
        datos['cuadrilla']['nombre'] = 'José Muñoz (Norte) \\ Chile'
        datos['entregas'] *= 70
        pdf = reportes.generar_pdf(datos)
        self.assertTrue(pdf.startswith(b'%PDF-1.4'))
        self.assertTrue(pdf.endswith(b'%%EOF\n'))
        self.assertIn('José Muñoz'.encode('cp1252'), pdf)
        self.assertIn(b'\\(Norte\\)', pdf)
        xref = int(re.search(rb'startxref\n(\d+)', pdf).group(1))
        self.assertEqual(pdf[xref:xref + 4], b'xref')
        posiciones = re.findall(rb'(\d{10}) 00000 n', pdf[xref:])
        for numero, posicion in enumerate(posiciones, 1):
            self.assertTrue(pdf[int(posicion):].startswith(f'{numero} 0 obj'.encode()))
        self.assertIn(b'/Count 2', pdf)

    @override_settings(COSECHA_REPORTES_ACTIVOS=False)
    def test_apagado_no_consulta_coleccion_y_cierre_actual_funciona(self):
        with patch('administracion.reportes_jornada.comprobar_esquema', side_effect=AssertionError('No depender de 0018')):
            self.assertContains(self.client.get(reverse('planillera')), 'Cerrar jornada')
            self.assertNotContains(self.client.get(reverse('planillera')), 'Finalizar jornada')
            self.assertEqual(self.client.get(reverse('reportes_jornada')).status_code, 404)
            self.assertEqual(self.client.post(reverse('finalizar_jornada_reporte', args=[self.jornada.pk])).status_code, 404)
            cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
        self.assertEqual(ReporteJornada.objects.count(), 0)

    def test_verificacion_falla_antes_de_escribir_si_falta_esquema(self):
        with patch.object(connection.introspection, 'table_names', return_value=[]):
            with self.assertRaises(ValidationError):
                self.finalizar()
            self.assertEqual(self.client.get(reverse('reportes_jornada')).status_code, 503)
        self.jornada.refresh_from_db()
        self.assertIsNone(self.jornada.cerrada_en)
        self.assertEqual(ReporteJornada.objects.count(), 0)

    def test_traduccion_djongo_137_crea_solo_reporte_sin_alter(self):
        from djongo.base import DatabaseWrapper
        from djongo.sql2mongo.query import Query
        backend = DatabaseWrapper({'NAME': 'simulado', 'ENGINE': 'djongo'}, alias='reporte_simulado')
        base = MagicMock()
        with patch.object(backend, 'ensure_connection', side_effect=AssertionError('No conectar MongoDB')):
            with backend.schema_editor(collect_sql=True, atomic=False) as editor:
                editor.create_model(ReporteJornada)
            for sql in editor.collected_sql:
                self.assertNotIn('ALTER ', sql.upper())
                self.assertNotIn('SET DEFAULT', sql.upper())
                Query(MagicMock(), base, SimpleNamespace(enforce_schema=False, cached_collections={'__schema__'}), sql.rstrip(';'), ())
            consulta = ReporteJornada.objects.filter(pk=self.jornada.pk, estado='CONFIRMADO')
            sql, parametros = consulta.query.get_compiler(connection=backend).as_sql()
            self.assertNotIn('JOIN', sql.upper())
            list(Query(MagicMock(), base, SimpleNamespace(enforce_schema=False, cached_collections=set()), sql, parametros))
        usados = {llamada.args[0] for llamada in base.__getitem__.call_args_list}
        self.assertLessEqual(usados, {ReporteJornada._meta.db_table, '__schema__'})
        self.assertTrue(any(c.kwargs.get('unique') for c in base[ReporteJornada._meta.db_table].create_index.call_args_list))


class MigracionReporteLocalTests(TransactionTestCase):
    @override_settings(COSECHA_REPORTES_ACTIVOS=False)
    def test_aplicacion_y_cierre_actual_con_coleccion_nueva_ausente(self):
        from .tests_cuadrillas import CuadrillaTests
        self.assertEqual(connection.vendor, 'sqlite')
        self.assertEqual(ReporteJornada.objects.count(), 0)
        with connection.schema_editor(atomic=False) as editor:
            editor.delete_model(ReporteJornada)
        try:
            CuadrillaTests.setUp(self)
            CuadrillaTests.bin(self)
            CuadrillaTests.aporte(self)
            self.assertContains(self.client.get(reverse('planillera')), 'Cerrar jornada')
            self.assertEqual(self.client.get(reverse('reportes_jornada')).status_code, 404)
            jornada = cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
            self.assertIsNotNone(jornada.cerrada_en)
            self.assertEqual(RegistroCosecha.objects.count(), 1)
            self.assertEqual(BinCuadrilla.objects.count(), 1)
        finally:
            with connection.schema_editor(atomic=False) as editor:
                editor.create_model(ReporteJornada)

    def test_0018_crea_indice_y_conserva_datos_previos_en_sqlite_aislado(self):
        self.assertEqual(connection.vendor, 'sqlite')
        usuario = User.objects.create_user(username='migracion-reporte-ficticia')
        anteriores = list(User.objects.values())
        # El ejecutor usa exclusivamente SQLite en memoria; la tabla nueva está vacía.
        self.assertEqual(ReporteJornada.objects.count(), 0)
        with connection.schema_editor(atomic=False) as editor:
            editor.delete_model(ReporteJornada)
        estado = ProjectState.from_apps(apps)
        estado.remove_model('administracion', 'reportejornada')
        modulo = importlib.import_module('administracion.migrations.0018_reporte_jornada')
        self.assertEqual(modulo.Migration.dependencies[0], ('administracion', '0017_asignacion_jefe_cuadrilla'))
        self.assertEqual([type(op).__name__ for op in modulo.Migration.operations], ['CreateModel'])
        with connection.schema_editor(atomic=False) as editor:
            modulo.Migration('0018_reporte_jornada', 'administracion').apply(estado, editor)
        self.assertEqual(anteriores, list(User.objects.values()))
        self.assertTrue(User.objects.filter(pk=usuario.pk).exists())
        with connection.cursor() as cursor:
            indices = connection.introspection.get_constraints(cursor, ReporteJornada._meta.db_table)
        self.assertTrue(any(i.get('primary_key') and i.get('columns') == ['jornada_id'] for i in indices.values()))
