from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import uuid

from django.contrib.auth.models import User
from django.test import TestCase, SimpleTestCase
from django.utils.html import strip_tags
from django.urls import reverse
from django.utils import timezone

from ..models import Cuadrilla, JornadaCuadrilla, BinCuadrilla, RegistroCosecha, Tarifa, Trabajador
from ..resumen_temporero import resumen_trabajador, consulta_entregas


class PanelTemporeroTests(TestCase):
    def setUp(self):
        from .tests_planillera import PlanilleraTests
        PlanilleraTests.setUp(self)
        self.hoy = date(2026, 11, 14)
        self.ahora = datetime(2026, 11, 14, 15, tzinfo=timezone.utc)
        reloj = patch('django.utils.timezone.now', return_value=self.ahora)
        reloj.start()
        self.addCleanup(reloj.stop)
        self.tarifa = Tarifa.objects.create(nombre='Histórica ficticia', precio=600, tipo_unidad='capacho')
        self.client.force_login(self.cosechador.usuario)

    def entrega(self, cantidad=1, unidad='CAPACHO', precio=600, fecha=None, momento=None, jornada=None, trabajador=None):
        trabajador = trabajador or self.cosechador
        registro = RegistroCosecha.objects.create(trabajador=trabajador, cuartel=trabajador.cuartel_asignado,
            tarifa=self.tarifa, cantidad=cantidad, unidad_aplicada=unidad, tarifa_aplicada=precio,
            registrada_en=momento or self.ahora, jornada_cuadrilla=jornada)
        if fecha is not None:
            # Corregir únicamente el dato ficticio local para fechas deterministas.
            RegistroCosecha.objects.filter(pk=registro.pk).update(fecha=fecha)
        return registro

    def produccion(self, resultado, periodo='hoy'):
        return {fila['unidad']: fila['cantidad'] for fila in resultado['produccion_' + periodo]}

    def test_regresion_tres_capachos_600_produccion_y_pago_coherentes(self):
        self.entrega()
        self.entrega()
        respuesta = self.client.get(reverse('inicio'))
        self.assertEqual(respuesta.context['ganancia_hoy'], 1200)
        self.entrega()
        respuesta = self.client.get(reverse('inicio'))
        self.assertEqual(respuesta.context['ganancia_hoy'], 1800)
        self.assertEqual(respuesta.context['ganancia_semana'], 1800)
        self.assertEqual(self.produccion(respuesta.context), {'CAPACHO': 3})
        self.assertEqual(self.produccion(respuesta.context, 'semana'), {'CAPACHO': 3})
        self.cosechador.refresh_from_db()
        self.assertEqual(self.cosechador.recolectado_hoy, 0)
        self.assertContains(respuesta, 'capachos')
        self.assertNotContains(respuesta, '+0%')
        self.assertNotContains(respuesta, '>Presente<')

    def test_secciones_reutilizan_resumen_qr_y_semana_sin_duplicar_tarjeta(self):
        respuesta = self.client.get(reverse('inicio'))
        self.assertContains(respuesta, 'id="miQR"', count=1)
        for seccion in ('resumen', 'qr'):
            self.assertContains(respuesta, 'data-panel="' + seccion + '"')
        self.assertNotContains(respuesta, 'data-panel="semana"')
        self.assertNotContains(respuesta, 'data-panel-enlace="semana"')
        self.assertNotContains(respuesta, 'Resumen semanal')
        self.assertNotContains(respuesta, 'Abrir mi QR en pantalla')
        self.assertNotContains(respuesta, 'Con entregas hoy')
        self.assertNotContains(respuesta, 'Menú Temporero/a')
        for tarjeta in ('produccionHoy', 'gananciaHoy', 'produccionSemana', 'gananciaSemana'):
            self.assertContains(respuesta, 'id="' + tarjeta + '"', count=1)
        self.assertContains(respuesta, 'Secciones del temporero')
        self.assertNotContains(respuesta, 'data-panel="historial"')
        self.assertEqual(RegistroCosecha.objects.count(), 0)

    def test_tarjetas_separan_unidades_y_formatean_sin_modificar_registros(self):
        self.entrega(1, 'CAPACHO', 600)
        self.entrega(1, 'BIN', 12000)
        anteriores = list(RegistroCosecha.objects.values())
        respuesta = self.client.get(reverse('inicio'))
        texto = strip_tags(respuesta.content.decode())
        self.assertIn('1 capacho', texto)
        self.assertIn('1 bin', texto)
        self.assertIn('$12.600', texto)
        self.assertNotIn('$12600.0', texto)
        self.assertEqual(respuesta.context['ganancia_hoy'], 12600)
        self.assertEqual(self.produccion(respuesta.context), {'CAPACHO': 1, 'BIN': 1})
        self.assertEqual(anteriores, list(RegistroCosecha.objects.values()))

    def test_unidades_historicas_separadas_sin_usar_contadores_o_tarifa_actual(self):
        for unidad, cantidad, precio in (('CAPACHO', 1, 600), ('KG', 2.5, 250), ('CAJA', 3, 300), ('BIN', 1, 400)):
            self.entrega(cantidad, unidad, precio)
        self.huerto.tipo_unidad, self.huerto.tarifa_pago = 'KG', 99999
        self.huerto.save()
        self.cosechador.recolectado_hoy = 999
        self.cosechador.recolectado_semana = 999
        self.cosechador.save()
        resumen = resumen_trabajador(self.cosechador, self.hoy)
        self.assertEqual(self.produccion(resumen), {'CAPACHO': 1, 'KG': Decimal('2.5'), 'CAJA': 3, 'BIN': 1})
        self.assertEqual(resumen['ganancia_hoy'], 2525)

    def test_semana_desde_lunes_excluye_domingo_anterior_y_fechas_futuras(self):
        for fecha, cantidad in ((date(2026,11,8), 10), (date(2026,11,9), 2), (self.hoy, 1), (date(2026,11,15), 20)):
            instante = datetime.combine(fecha, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=15)
            self.entrega(cantidad, 'CAJA', 100, fecha=fecha, momento=instante)
        resumen = resumen_trabajador(self.cosechador, self.hoy)
        self.assertEqual(self.produccion(resumen), {'CAJA': 1})
        self.assertEqual(self.produccion(resumen, 'semana'), {'CAJA': 3})
        self.assertEqual((resumen['ganancia_hoy'], resumen['ganancia_semana']), (100, 300))
        self.assertEqual(resumen['inicio_semana'], date(2026,11,9))

    def test_dia_local_prefiere_hora_real_y_usa_fecha_si_hora_desconocida(self):
        # 02:00 UTC del día 15 aún corresponde al día 14 en Santiago.
        self.entrega(momento=datetime(2026,11,15,2,tzinfo=timezone.utc), fecha=date(2026,11,15))
        self.entrega(momento=datetime(2026,11,14,2,tzinfo=timezone.utc), fecha=self.hoy)
        antiguo = self.entrega(fecha=self.hoy)
        RegistroCosecha.objects.filter(pk=antiguo.pk).update(registrada_en=None)
        resumen = resumen_trabajador(self.cosechador, self.hoy)
        self.assertEqual(self.produccion(resumen), {'CAPACHO': 2})
        self.assertEqual(self.produccion(resumen, 'semana'), {'CAPACHO': 3})
        self.assertEqual(resumen['ganancia_hoy'], 1200)

    def test_datos_historicos_desconocidos_no_se_inventan(self):
        antiguo = self.entrega(2)
        RegistroCosecha.objects.filter(pk=antiguo.pk).update(unidad_aplicada=None, tarifa_aplicada=None)
        resumen = resumen_trabajador(self.cosechador, self.hoy)
        self.assertEqual(self.produccion(resumen), {'DESCONOCIDA': 2})
        self.assertEqual(resumen['ganancia_hoy'], 0)
        self.assertEqual(resumen['pendientes_hoy'], 1)

    def jornada(self, modo='COLECTIVO_BIN', fecha=None):
        cuadrilla = Cuadrilla.objects.create(nombre='Cuadrilla ficticia', cuartel=self.cosechador.cuartel_asignado,
            planillera=self.usuario, modalidad_pago=modo)
        return JornadaCuadrilla.objects.create(id=uuid.uuid4(), cuadrilla=cuadrilla, fecha=fecha or self.hoy, modalidad_pago=modo)

    def test_colectivo_produccion_real_reparto_provisional_y_cierre_sin_doble_pago(self):
        jornada = self.jornada()
        otra_persona = User.objects.create_user(username='otra-persona')
        otro = Trabajador.objects.create(rut='33333333-3', usuario=otra_persona, cuartel_asignado=self.cosechador.cuartel_asignado)
        self.entrega(jornada=jornada, precio=0)
        self.entrega(jornada=jornada, precio=0)
        self.entrega(jornada=jornada, precio=0, trabajador=otro)
        self.entrega(precio=600)
        BinCuadrilla.objects.create(jornada=jornada, planillera=self.usuario, tarifa_aplicada=10001)
        resumen = resumen_trabajador(self.cosechador, self.hoy)
        self.assertEqual(self.produccion(resumen), {'CAPACHO': 3})
        self.assertEqual((resumen['ganancia_hoy'], resumen['provisional_hoy']), (600, 6667))
        self.assertTrue(resumen['colectiva_pendiente_hoy'])
        texto = strip_tags(self.client.get(reverse('inicio')).content.decode())
        self.assertIn('Ganancia confirmada hoy', texto)
        self.assertIn('$600', texto)
        self.assertIn('Pendiente de cierre: $6.667', texto)
        self.assertNotIn('$7.267', texto)
        JornadaCuadrilla.objects.filter(pk=jornada.pk).update(cerrada_en=self.ahora, cerrada_por=self.usuario)
        self.cosechador.cuartel_asignado = None
        self.cosechador.save()
        resumen = resumen_trabajador(self.cosechador, self.hoy)
        self.assertEqual(resumen['ganancia_hoy'], 7267)
        self.assertEqual(resumen['ganancia_semana'], 7267)
        self.assertFalse(resumen['colectiva_pendiente_hoy'])
        texto = strip_tags(self.client.get(reverse('inicio')).content.decode())
        self.assertIn('$7.267', texto)
        self.assertNotIn('Pendiente de cierre:', texto)

    def test_individual_en_cuadrilla_no_suma_bines_de_estadisticas(self):
        jornada = self.jornada('INDIVIDUAL')
        self.entrega(2, 'CAJA', 700, jornada=jornada)
        BinCuadrilla.objects.create(jornada=jornada, planillera=self.usuario, tarifa_aplicada=0)
        resumen = resumen_trabajador(self.cosechador, self.hoy)
        self.assertEqual(self.produccion(resumen), {'CAJA': 2})
        self.assertEqual(resumen['ganancia_hoy'], 1400)
        self.assertFalse(resumen['colectiva_pendiente_hoy'])

    def test_fecha_de_jornada_es_la_referencia_del_reparto(self):
        jornada = self.jornada(fecha=date(2026,11,8))
        self.entrega(jornada=jornada, precio=0)
        resumen = resumen_trabajador(self.cosechador, self.hoy)
        self.assertEqual(self.produccion(resumen, 'semana'), {})
        self.assertEqual(resumen['ganancia_semana'], 0)

    def test_no_mezcla_registros_ajenos_y_no_escribe_al_consultar(self):
        self.entrega()
        otra_persona = User.objects.create_user(username='persona-ajena')
        otro = Trabajador.objects.create(rut='33333333-3', usuario=otra_persona, cuartel_asignado=self.cosechador.cuartel_asignado)
        self.entrega(50, 'KG', 500, trabajador=otro)
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as consultas:
            resumen = resumen_trabajador(self.cosechador, self.hoy)
        self.assertEqual(self.produccion(resumen), {'CAPACHO': 1})
        self.assertEqual(resumen['ganancia_hoy'], 600)
        self.assertTrue(all(consulta['sql'].lstrip().upper().startswith('SELECT') for consulta in consultas))

    def test_consulta_de_fechas_traducible_por_djongo_sin_join(self):
        from djongo.base import DatabaseWrapper
        from djongo.sql2mongo.query import Query
        backend = DatabaseWrapper({'NAME': 'solo_simulado', 'ENGINE': 'djongo', 'TIME_ZONE': None}, alias='solo_simulado')
        consulta = consulta_entregas(self.cosechador.pk, date(2026,11,9), self.hoy, [uuid.uuid4()]).query
        with patch.object(backend, 'ensure_connection', side_effect=AssertionError('Sin conexión')):
            sql, parametros = consulta.get_compiler(connection=backend).as_sql()
            base = MagicMock()
            resultado = Query(MagicMock(), base, SimpleNamespace(enforce_schema=False, cached_collections=set()), sql, parametros)
            list(resultado)
        self.assertNotIn('JOIN', sql)
        self.assertIn('IS NULL', sql)
        self.assertIn('OR', sql)


class FormatoPresentacionTests(SimpleTestCase):
    def test_formato_chileno_conserva_el_valor_y_quita_solo_ceros_sobrantes(self):
        from ..templatetags.presentacion import moneda_cl, cantidad_cl
        for valor, esperado in ((20000, '$20.000'), (Decimal('1200.00'), '$1.200'),
                                (Decimal('1250.50'), '$1.250,5'), (0, '$0')):
            self.assertEqual(moneda_cl(valor), esperado)
        self.assertEqual(cantidad_cl(Decimal('2.50')), '2,5')
        self.assertEqual(moneda_cl(None), 'Por confirmar')
        self.assertEqual(moneda_cl(float('nan')), 'Por confirmar')

    def test_singular_plural_y_unidades_desconocidas(self):
        from ..templatetags.presentacion import unidad_cosecha
        for unidad, singular, plural in (('CAPACHO', 'capacho', 'capachos'), ('BIN', 'bin', 'bines'),
                                         ('CAJA', 'caja', 'cajas'), ('KG', 'kilo', 'kilos')):
            self.assertEqual(unidad_cosecha(unidad, Decimal('1.0')), singular)
            self.assertEqual(unidad_cosecha(unidad, 2), plural)
        self.assertIn('desconocida', unidad_cosecha(None, 1))
