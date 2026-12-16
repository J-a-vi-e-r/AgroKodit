"""Consultas por periodo y equivalencia con el reparto directo por jornada."""
from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from pymongo.collection import Collection

from ..models import BinCuadrilla, JornadaCuadrilla, Trabajador
from ..resumen_temporero import historial_periodo
from ..servicios_cuadrillas import cargar_operaciones_jornadas, resumen_jornada
from . import tests_panel_temporero as panel


class HistorialLotesTests(TestCase):
    setUp = panel.PanelTemporeroTests.setUp
    entrega = panel.PanelTemporeroTests.entrega
    jornada = panel.PanelTemporeroTests.jornada

    def colectiva(self, fecha, otro=None):
        jornada = self.jornada(fecha=fecha)
        self.entrega(jornada=jornada, precio=0)
        if otro:
            self.entrega(jornada=jornada, precio=0)
            self.entrega(jornada=jornada, precio=0, trabajador=otro)
        BinCuadrilla.objects.create(jornada=jornada, planillera=self.usuario, tarifa_aplicada=10001)
        return jornada

    def medir(self, inicio, fin):
        with patch.object(Collection, 'aggregate', autospec=True, side_effect=Collection.aggregate) as llamadas:
            periodo = historial_periodo(self.cosechador, inicio, fin)
        return periodo, [args.args[0].name for args in llamadas.call_args_list]

    def test_vacio_e_individual_sin_cargar_repartos(self):
        vacio, consultas = self.medir(self.hoy, self.hoy)
        self.assertEqual(vacio[self.hoy]['cantidad_entregas'], 0)
        self.assertNotIn(BinCuadrilla._meta.db_table, consultas)
        self.entrega(precio=725)
        individual, consultas = self.medir(self.hoy, self.hoy)
        self.assertEqual(individual[self.hoy]['confirmada'], 725)
        self.assertNotIn(BinCuadrilla._meta.db_table, consultas)

    def test_una_semana_y_mes_con_consultas_acotadas(self):
        fin = date(2026, 10, 31)
        for n in range(31):
            self.colectiva(fin - timedelta(days=n))
        for dias in (1, 7, 31):
            with self.subTest(dias=dias):
                periodo, consultas = self.medir(fin - timedelta(days=dias - 1), fin)
                self.assertEqual(len(periodo), dias)
                self.assertEqual(sum(d['provisional'] for d in periodo.values()), dias * 10001)
                self.assertEqual(consultas.count(BinCuadrilla._meta.db_table), 1)
                self.assertLessEqual(len(consultas), 7)

    def test_repartos_mixtos_equivalentes_y_privados(self):
        otro = Trabajador.objects.create(
            rut='33333333-3', usuario=User.objects.create_user('otro', first_name='Ajeno'),
            cuartel_asignado=self.cosechador.cuartel_asignado)
        ayer = self.hoy - timedelta(days=1)
        cerrada = self.colectiva(ayer, otro)
        JornadaCuadrilla.objects.filter(pk=cerrada.pk).update(cerrada_en=self.ahora)
        self.colectiva(self.hoy, otro)
        self.entrega(precio=725)
        self.entrega(precio=0, jornada=self.jornada())
        esperado = historial_periodo(self.cosechador, ayer, self.hoy)
        self.assertEqual(esperado[ayer]['confirmada'], 6667)
        self.assertEqual(esperado[self.hoy]['provisional'], 6667)
        self.assertEqual(esperado[self.hoy]['confirmada'], 725)
        self.assertTrue(esperado[self.hoy]['parcial'])
        self.assertNotIn('Ajeno', str(esperado))
        self.assertEqual(historial_periodo(otro, ayer, ayer)[ayer]['confirmada'], 3334)
        with patch('administracion.resumen_temporero.resumen_jornada',
                   side_effect=lambda jornada, **kwargs: resumen_jornada(jornada)):
            self.assertEqual(esperado, historial_periodo(self.cosechador, ayer, self.hoy))

    def test_lote_excluye_jornadas_ajenas_y_fuera_del_intervalo(self):
        propia = self.colectiva(self.hoy)
        self.colectiva(self.hoy - timedelta(days=1))
        otro = Trabajador.objects.create(
            rut='33333333-3', usuario=User.objects.create_user('ajeno'),
            cuartel_asignado=self.cosechador.cuartel_asignado)
        self.entrega(jornada=self.jornada(), precio=0, trabajador=otro)
        with patch('administracion.resumen_temporero.cargar_operaciones_jornadas',
                   wraps=cargar_operaciones_jornadas) as cargar:
            periodo = historial_periodo(self.cosechador, self.hoy, self.hoy)
        cargar.assert_called_once_with([propia.pk], con_personas=True)
        self.assertEqual(periodo[self.hoy]['provisional'], 10001)
