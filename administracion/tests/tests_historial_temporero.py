"""Historial propio con datos ficticios, sin depender de conexiones a Atlas."""
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from . import tests_panel_temporero as panel
from ..models import BinCuadrilla, JornadaCuadrilla, RegistroCosecha, Trabajador
from ..resumen_temporero import historial_diario, calendario_trabajador


class HistorialTemporeroTests(TestCase):
    # Reutilizar los datos y el reloj, sin heredar ni duplicar los tests anteriores.
    setUp = panel.PanelTemporeroTests.setUp
    entrega = panel.PanelTemporeroTests.entrega
    jornada = panel.PanelTemporeroTests.jornada

    def consultar(self, **parametros):
        return self.client.get(reverse('historial_temporero'), parametros)

    def test_fecha_inicial_hoy_y_acceso_desde_navegaciones(self):
        self.entrega()
        respuesta = self.consultar()
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context['fecha_historial'], self.hoy)
        self.assertContains(respuesta, 'Noviembre 2026')
        self.assertContains(respuesta, 'data-fecha="2026-11-14"')
        self.assertNotContains(respuesta, 'type="date"')
        self.assertNotContains(respuesta, '>Consultar</button>')
        self.assertContains(respuesta, 'aria-current="page"><i class="bi bi-calendar3"')
        self.assertContains(respuesta, 'aria-current="page">Mi actividad</a>')
        inicio = self.client.get(reverse('inicio'))
        self.assertContains(inicio, reverse('historial_temporero'), count=2)

    def test_anonimo_roles_y_post_no_pueden_consultar(self):
        self.client.logout()
        self.assertEqual(self.consultar().status_code, 302)
        from .apoyo_administrador import administrador_ficticio
        for usuario in (self.usuario, administrador_ficticio(User.objects.create_user(username='admin-ficticio', is_staff=True))):
            self.client.force_login(usuario)
            self.assertEqual(self.consultar().status_code, 403)
        for cargo in ('Recursos Humanos', 'Jefe/a de Cuadrilla'):
            self.perfil.cargo = cargo
            self.perfil.save(update_fields=['cargo'])
            self.client.force_login(self.usuario)
            self.assertEqual(self.consultar().status_code, 403)
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.client.post(reverse('historial_temporero')).status_code, 405)

    def test_identidad_solo_sesion_ignora_identificadores_ajenos(self):
        self.entrega()
        persona = User.objects.create_user(username='persona-ajena', first_name='Nombre secreto ajeno')
        otro = Trabajador.objects.create(rut='33333333-3', usuario=persona)
        RegistroCosecha.objects.create(trabajador=otro, cuartel=self.cosechador.cuartel_asignado,
            tarifa=self.tarifa, cantidad=50, unidad_aplicada='BIN', tarifa_aplicada=99999,
            registrada_en=self.ahora)
        respuesta = self.consultar(trabajador=otro.pk, rut=otro.pk, trabajador_id=otro.pk)
        self.assertEqual(respuesta.context['historial']['confirmada'], 600)
        self.assertEqual(respuesta.context['historial']['cantidad_entregas'], 1)
        self.assertNotContains(respuesta, 'Nombre secreto ajeno')
        self.assertNotContains(respuesta, otro.pk)

    def test_seleccionar_dia_anterior_fuera_de_la_semana_actual(self):
        self.entrega()
        self.entrega(2, 'CAJA', 700, fecha=date(2026, 10, 4),
                     momento=datetime(2026, 10, 4, 15, tzinfo=timezone.utc))
        respuesta = self.consultar(fecha='2026-10-04')
        self.assertEqual(respuesta.context['historial']['confirmada'], 1400)
        self.assertEqual(respuesta.context['historial']['cantidad_entregas'], 1)
        self.assertContains(respuesta, '2 cajas')

    def test_limites_del_dia_chileno_y_no_fecha_de_sincronizacion(self):
        for instante in (datetime(2026, 11, 14, 2, 59, 59, tzinfo=timezone.utc),
                         datetime(2026, 11, 14, 3, tzinfo=timezone.utc),
                         datetime(2026, 11, 15, 2, 59, 59, tzinfo=timezone.utc),
                         datetime(2026, 11, 15, 3, tzinfo=timezone.utc)):
            self.entrega(momento=instante, fecha=date(2026, 11, 16))
        resumen = self.consultar(fecha='2026-11-14').context['historial']
        self.assertEqual(resumen['cantidad_entregas'], 2)
        self.assertEqual(resumen['confirmada'], 1200)

    def test_cambio_horario_verano_sin_crear_medianoche_inexistente(self):
        self.entrega(momento=datetime(2026, 9, 6, 3, 59, tzinfo=timezone.utc))
        self.entrega(momento=datetime(2026, 9, 6, 4, tzinfo=timezone.utc))
        self.assertEqual(self.consultar(fecha='2026-09-06').context['historial']['cantidad_entregas'], 1)

    def test_limite_invierno_no_supone_desfase_fijo(self):
        self.entrega(momento=datetime(2026, 6, 5, 3, 59, 59, tzinfo=timezone.utc))
        self.entrega(momento=datetime(2026, 6, 5, 4, tzinfo=timezone.utc))
        self.assertEqual(self.consultar(fecha='2026-06-05').context['historial']['cantidad_entregas'], 1)

    def test_hora_desconocida_utiliza_fecha_antigua(self):
        antiguo = self.entrega(fecha=date(2026, 10, 4))
        RegistroCosecha.objects.filter(pk=antiguo.pk).update(registrada_en=None)
        respuesta = self.consultar(fecha='2026-10-04')
        self.assertEqual(respuesta.context['historial']['confirmada'], 600)
        self.assertContains(respuesta, 'Hora desconocida')

    def test_fechas_invalidas_extremas_y_futuras_no_rompen_la_vista(self):
        self.entrega()
        for fecha in ('', 'incorrecta', '2026-02-30', '2026-11-15', '9999-12-31', '0001-01-01'):
            with self.subTest(fecha=fecha):
                respuesta = self.consultar(fecha=fecha)
                self.assertEqual(respuesta.status_code, 200)
                self.assertContains(respuesta, 'Selecciona una fecha válida')
                self.assertEqual(respuesta.context['fecha_historial'], self.hoy)

    def test_sin_actividad_y_aviso_de_pendientes_no_confunde_ausencia(self):
        respuesta = self.consultar()
        self.assertContains(respuesta, 'No hay entregas registradas este día')
        self.assertContains(respuesta, 'Las entregas pendientes de sincronización aparecerán después de sincronizarse.')
        self.assertNotContains(respuesta, 'Ausente')

    def test_unidades_separadas_tarifas_historicas_y_formato(self):
        self.entrega(1, 'CAPACHO', 600)
        self.entrega(1, 'BIN', 12000)
        self.entrega(Decimal('2.5'), 'KG', 250)
        self.huerto.tarifa_pago = 99999
        self.huerto.save()
        respuesta = self.consultar()
        historial = respuesta.context['historial']
        self.assertEqual({f['unidad']: f['cantidad'] for f in historial['produccion']},
                         {'CAPACHO': 1, 'BIN': 1, 'KG': Decimal('2.5')})
        self.assertEqual(historial['confirmada'], 13225)
        for texto in ('1 capacho', '1 bin', '2,5 kilos', '$13.225'):
            self.assertContains(respuesta, texto)

    def test_bins_estadisticos_individuales_no_generan_segundo_pago(self):
        jornada = self.jornada('INDIVIDUAL')
        self.entrega(1, 'BIN', 12000, jornada=jornada)
        BinCuadrilla.objects.create(jornada=jornada, planillera=self.usuario, tarifa_aplicada=0)
        historial = self.consultar().context['historial']
        self.assertEqual(historial['confirmada'], 12000)
        self.assertEqual(historial['repartos'], [])

    def test_reparto_prop_cerrado_o_provisional_una_vez_y_fecha_jornada(self):
        jornada = self.jornada(fecha=date(2026, 10, 4))
        persona = User.objects.create_user(username='otro-aportante')
        otro = Trabajador.objects.create(rut='33333333-3', usuario=persona,
                                         cuartel_asignado=self.cosechador.cuartel_asignado)
        self.entrega(jornada=jornada, precio=0)
        self.entrega(jornada=jornada, precio=0)
        self.entrega(jornada=jornada, precio=0, trabajador=otro)
        BinCuadrilla.objects.create(jornada=jornada, planillera=self.usuario, tarifa_aplicada=10001)
        respuesta = self.consultar(fecha='2026-10-04')
        self.assertEqual(respuesta.context['historial']['confirmada'], 0)
        self.assertEqual(respuesta.context['historial']['provisional'], 6667)
        self.assertEqual(len(respuesta.context['historial']['repartos']), 1)
        self.assertContains(respuesta, 'Provisional')
        self.assertNotContains(respuesta, '$10.001')
        JornadaCuadrilla.objects.filter(pk=jornada.pk).update(cerrada_en=self.ahora)
        self.cosechador.cuartel_asignado = None
        self.cosechador.save(update_fields=['cuartel_asignado'])
        historial = self.consultar(fecha='2026-10-04').context['historial']
        self.assertEqual(historial['confirmada'], 6667)
        self.assertEqual(historial['provisional'], 0)
        self.assertFalse(historial['mostrar_provisional'])
        self.assertEqual(historial['produccion'], [{'unidad': 'CAPACHO', 'cantidad': 2}])
        self.assertEqual(self.consultar().context['historial']['cantidad_entregas'], 0)

    def test_sin_tarifa_ni_unidad_no_convierte_desconocidos_en_cero(self):
        registro = self.entrega()
        RegistroCosecha.objects.filter(pk=registro.pk).update(tarifa_aplicada=None, unidad_aplicada=None)
        respuesta = self.consultar()
        self.assertIsNone(respuesta.context['historial']['confirmada'])
        self.assertContains(respuesta, 'Por confirmar')
        self.assertContains(respuesta, 'unidad histórica desconocida')
        self.assertNotContains(respuesta, '$0')

    def test_tarifa_conocida_sin_unidad_sigue_por_confirmar(self):
        registro = self.entrega()
        RegistroCosecha.objects.filter(pk=registro.pk).update(unidad_aplicada=None)
        self.assertIsNone(self.consultar().context['historial']['confirmada'])

    def test_unidades_desconocidas_no_se_suman_como_si_fueran_iguales(self):
        primero, segundo = self.entrega(), self.entrega(20, 'KG', 250)
        RegistroCosecha.objects.filter(pk__in=[primero.pk, segundo.pk]).update(unidad_aplicada=None)
        historial = self.consultar().context['historial']
        self.assertEqual(historial['produccion'], [])
        self.assertTrue(historial['produccion_incompleta'])
        self.assertEqual([f['cantidad'] for f in historial['entregas']], [1, 20])

    def test_individual_y_colectivo_mismo_dia_conservan_ganancias_separadas(self):
        jornada = self.jornada()
        self.entrega(jornada=jornada, precio=0)
        self.entrega(precio=600)
        BinCuadrilla.objects.create(jornada=jornada, planillera=self.usuario, tarifa_aplicada=10000)
        historial = self.consultar().context['historial']
        self.assertEqual((historial['confirmada'], historial['provisional']), (600, 10000))
        JornadaCuadrilla.objects.filter(pk=jornada.pk).update(cerrada_en=self.ahora)
        historial = self.consultar().context['historial']
        self.assertEqual((historial['confirmada'], historial['provisional']), (10600, 0))

    def test_total_parcial_identificado_y_cantidad_invalida_no_se_suma(self):
        self.entrega()
        sin_tarifa = self.entrega()
        invalida = self.entrega()
        RegistroCosecha.objects.filter(pk=sin_tarifa.pk).update(tarifa_aplicada=None)
        RegistroCosecha.objects.filter(pk=invalida.pk).update(cantidad=-1)
        respuesta = self.consultar()
        historial = respuesta.context['historial']
        self.assertEqual(historial['confirmada'], 600)
        self.assertEqual(historial['desconocidos'], 2)
        self.assertEqual(historial['produccion'][0]['cantidad'], 2)
        self.assertContains(respuesta, 'Los totales disponibles son parciales.')

    def test_aportes_sin_bin_o_incompatibles_quedan_por_confirmar(self):
        jornada = self.jornada()
        registro = self.entrega(jornada=jornada, precio=0)
        historial = self.consultar().context['historial']
        self.assertIsNone(historial['confirmada'])
        self.assertIsNone(historial['provisional'])
        BinCuadrilla.objects.create(jornada=jornada, planillera=self.usuario, tarifa_aplicada=10000)
        RegistroCosecha.objects.filter(pk=registro.pk).update(cantidad=2)
        historial = self.consultar().context['historial']
        self.assertIsNone(historial['provisional'])
        self.assertEqual(historial['repartos'][0]['estado'], 'Por confirmar')

    def test_jornada_no_disponible_no_se_interpreta_como_pago_individual(self):
        jornada = self.jornada()
        registro = self.entrega(jornada=jornada, precio=0)
        with patch('administracion.resumen_temporero.entregas_periodo', return_value=([registro], {})):
            historial = historial_diario(self.cosechador, self.hoy)
        self.assertIsNone(historial['confirmada'])
        self.assertEqual(historial['desconocidos'], 1)

    def test_consultar_solo_lee_y_no_expone_identificadores(self):
        registro = self.entrega()
        with CaptureQueriesContext(connection) as consultas:
            historial_diario(self.cosechador, self.hoy)
        self.assertTrue(all(c['sql'].lstrip().upper().startswith('SELECT') for c in consultas))
        respuesta = self.consultar()
        self.assertNotContains(respuesta, str(registro.entrega_uuid))
        self.assertNotContains(respuesta, self.cosechador.pk)
        self.assertIn('no-store', respuesta['Cache-Control'])

    def test_calendario_distingue_hoy_seleccionado_y_cosecha_sin_asistencia(self):
        self.entrega()
        respuesta = self.consultar()
        calendario = respuesta.context['calendario']
        dia = next(d for semana in calendario['semanas'] for d in semana if d and d['fecha'] == self.hoy)
        self.assertTrue(dia['hoy'] and dia['seleccionado'] and dia['actividad'])
        self.assertContains(respuesta, 'Con cosecha')
        self.assertContains(respuesta, 'Hoy. Seleccionado. Con cosecha')
        self.assertContains(respuesta, 'Los indicadores muestran cosechas registradas, no asistencia.')
        self.assertContains(respuesta, 'Usa Tab y Enter')
        self.assertNotContains(respuesta, 'Ausente')

    def test_mes_anterior_siguiente_y_fecha_seleccionada_coherentes(self):
        actual = self.consultar().context['calendario']
        self.assertEqual(actual['mes'], date(2026, 11, 1))
        self.assertIsNone(actual['siguiente'])
        anterior = self.consultar(mes='2026-10')
        self.assertEqual(anterior.context['fecha_historial'], date(2026, 10, 1))
        self.assertEqual(anterior.context['calendario']['siguiente'], date(2026, 11, 1))
        self.assertContains(anterior, '?mes=2026-11')
        otra_fecha = self.consultar(mes='2026-10', fecha='2026-10-04')
        self.assertEqual(otra_fecha.context['fecha_historial'], date(2026, 10, 4))

    def test_meses_invalidos_y_futuros_no_producen_error(self):
        for mes in ('', 'incorrecto', '2026-00', '2026-13', '2026-12', '0001-01', '9999-12'):
            with self.subTest(mes=mes):
                respuesta = self.consultar(mes=mes)
                self.assertEqual(respuesta.status_code, 200)
                self.assertContains(respuesta, 'Selecciona un mes válido')
                self.assertEqual(respuesta.context['calendario']['mes'], date(2026, 11, 1))

    def test_mes_bisiesto_y_cambio_de_anio(self):
        febrero = self.consultar(mes='2024-02').context['calendario']
        dias = [d['numero'] for s in febrero['semanas'] for d in s if d]
        self.assertEqual(dias, list(range(1, 30)))
        diciembre = self.consultar(mes='2025-12').context['calendario']
        self.assertEqual(diciembre['siguiente'], date(2026, 1, 1))

    def test_indicadores_solo_trabajador_de_sesion(self):
        self.entrega()
        persona = User.objects.create_user(username='otra-persona-calendario')
        otro = Trabajador.objects.create(rut='33333333-3', usuario=persona,
            cuartel_asignado=self.cosechador.cuartel_asignado)
        self.entrega(trabajador=otro, momento=datetime(2026, 11, 10, 15, tzinfo=timezone.utc))
        respuesta = self.consultar(trabajador_id=otro.pk)
        self.assertEqual(respuesta.context['calendario']['dias_actividad'], {self.hoy})
        self.assertNotContains(respuesta, otro.pk)

    def test_indicadores_respetan_jornada_historica_y_no_captura_de_otro_mes(self):
        jornada = self.jornada(fecha=date(2026, 10, 4))
        self.entrega(jornada=jornada, precio=0)
        self.assertEqual(self.consultar(mes='2026-10').context['calendario']['dias_actividad'], {date(2026, 10, 4)})
        self.assertEqual(self.consultar().context['calendario']['dias_actividad'], set())

    def test_indicadores_limite_utc_y_fecha_antigua_sin_hora(self):
        self.entrega(momento=datetime(2026, 11, 1, 2, 59, tzinfo=timezone.utc))
        self.entrega(momento=datetime(2026, 11, 1, 3, tzinfo=timezone.utc))
        antiguo = self.entrega(fecha=date(2026, 10, 5))
        RegistroCosecha.objects.filter(pk=antiguo.pk).update(registrada_en=None)
        self.assertEqual(self.consultar(mes='2026-10').context['calendario']['dias_actividad'],
                         {date(2026, 10, 5), date(2026, 10, 31)})
        self.assertEqual(self.consultar().context['calendario']['dias_actividad'], {date(2026, 11, 1)})

    def test_mes_consultas_acotadas_solo_fechas_sin_repartos_por_dia(self):
        for dia in range(1, 15):
            self.entrega(momento=datetime(2026, 11, dia, 15, tzinfo=timezone.utc))
        jornada = self.jornada()
        self.entrega(jornada=jornada, precio=0)
        with CaptureQueriesContext(connection) as consultas, patch(
                'administracion.resumen_temporero.resumen_jornada', side_effect=AssertionError('No calcular pagos para construir el mes')):
            calendario = calendario_trabajador(self.cosechador, date(2026, 11, 1), self.hoy, self.hoy)
        self.assertEqual(len(calendario['dias_actividad']), 14)
        self.assertLessEqual(len(consultas), 3)
        self.assertTrue(all(c['sql'].lstrip().upper().startswith('SELECT') for c in consultas))
        for consulta in consultas:
            self.assertNotIn('JOIN', consulta['sql'].upper())
            self.assertNotIn('"cantidad"', consulta['sql'])
            self.assertNotIn('"tarifa_aplicada"', consulta['sql'])

    def test_elegir_dia_carga_el_resumen_por_enlace_sin_formulario(self):
        self.entrega(momento=datetime(2026, 11, 10, 15, tzinfo=timezone.utc))
        respuesta = self.consultar()
        self.assertContains(respuesta, '?mes=2026-11&amp;fecha=2026-11-10#resumenHistorial')
        elegido = self.consultar(mes='2026-11', fecha='2026-11-10')
        self.assertEqual(elegido.context['historial']['cantidad_entregas'], 1)
        self.assertEqual(elegido.context['historial']['confirmada'], 600)
        self.assertContains(elegido, 'id="resumenHistorial" tabindex="-1"')

    def parcial(self, parte='dia', **parametros):
        return self.client.get(reverse('historial_temporero'), parametros,
            HTTP_X_HISTORIAL_PARTE=parte, HTTP_X_HISTORIAL_MES='2026-11')

    def test_cambio_dia_solo_consulta_detalle_y_no_reconstruye_mes(self):
        self.entrega()
        with patch('administracion.resumen_temporero.calendario_trabajador', side_effect=AssertionError('No reconstruir el mes')):
            respuesta = self.parcial(fecha='2026-11-14')
        datos = respuesta.json()
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(datos['fecha'], '2026-11-14')
        self.assertIn('$600', datos['detalle'])
        self.assertNotIn('calendario', datos)
        self.assertNotIn('<html', datos['detalle'])
        self.assertIn('no-store', respuesta['Cache-Control'])
        self.assertIn('X-Historial-Parte', respuesta['Vary'])

    def test_cambio_mes_devuelve_componentes_y_enlaces_navegables_sin_js(self):
        respuesta = self.parcial('mes', mes='2026-10')
        datos = respuesta.json()
        self.assertIn('Octubre 2026', datos['calendario'])
        self.assertIn('No hay entregas registradas este día', datos['detalle'])
        self.assertEqual(datos['fecha'], '2026-10-01')
        self.assertEqual(datos['url'], reverse('historial_temporero') + '?mes=2026-10&fecha=2026-10-01')
        completa = self.consultar(mes='2026-10', fecha='2026-10-01')
        self.assertContains(completa, 'Octubre 2026')
        self.assertContains(completa, 'href="?mes=2026-11"')

    def test_mes_visible_distinto_o_fecha_invalida_reconstruye_lo_necesario(self):
        respuesta = self.parcial(mes='2026-10', fecha='2026-10-04').json()
        self.assertIn('Octubre 2026', respuesta['calendario'])
        corregida = self.parcial(fecha='fecha-invalida').json()
        self.assertEqual(corregida['fecha'], self.hoy.isoformat())
        self.assertIn('Selecciona una fecha válida', corregida['detalle'])
        # Al pasar la medianoche se renuevan también Hoy y los días habilitados.
        nueva_fecha = self.client.get(reverse('historial_temporero'), {},
            HTTP_X_HISTORIAL_PARTE='dia', HTTP_X_HISTORIAL_MES='2026-11', HTTP_X_HISTORIAL_HOY='2026-11-13').json()
        self.assertIn('calendario', nueva_fecha)
        self.assertEqual(nueva_fecha['hoy'], '2026-11-14')

    def test_detalle_parcial_tiene_menos_consultas_y_dinero_siempre_actual(self):
        self.entrega()
        with CaptureQueriesContext(connection) as completas:
            self.consultar()
        with CaptureQueriesContext(connection) as parciales:
            primera = self.parcial().json()
        self.assertLess(len(parciales), len(completas))
        self.assertIn('$600', primera['detalle'])
        self.entrega()
        segunda = self.parcial().json()
        self.assertIn('$1.200', segunda['detalle'])
        self.assertTrue(segunda['con_cosecha'])

    def test_parciales_conservan_autenticacion_roles_y_aislamiento(self):
        self.client.logout()
        self.assertEqual(self.parcial().status_code, 302)
        self.client.force_login(self.usuario)
        self.assertEqual(self.parcial().status_code, 403)
        self.client.force_login(self.cosechador.usuario)
        self.entrega()
        persona = User.objects.create_user(username='persona-parcial-ajena', first_name='Datos ajenos ocultos')
        otro = Trabajador.objects.create(rut='33333333-3', usuario=persona,
            cuartel_asignado=self.cosechador.cuartel_asignado)
        self.entrega(50, 'BIN', 99999, trabajador=otro)
        for parte in ('dia', 'mes'):
            datos = self.parcial(parte, trabajador_id=otro.pk)
            self.assertNotContains(datos, 'Datos ajenos ocultos')
            self.assertNotContains(datos, otro.pk)
            self.assertIn('$600', datos.json()['detalle'])

    def test_calendarios_conservan_seis_filas_entre_meses(self):
        for mes in ('2026-11', '2026-10', '2024-02'):
            semanas = self.consultar(mes=mes).context['calendario']['semanas']
            self.assertEqual(len(semanas), 6)
            self.assertTrue(all(len(semana) == 7 for semana in semanas))


class HistorialPeriodoTests(TestCase):
    setUp = panel.PanelTemporeroTests.setUp
    entrega = panel.PanelTemporeroTests.entrega
    jornada = panel.PanelTemporeroTests.jornada

    def periodo(self, desde, hasta):
        from ..resumen_temporero import historial_periodo
        return historial_periodo(self.cosechador, desde, hasta)

    def test_intervalo_equivale_a_dias_sueltos_y_cruza_anio(self):
        desde, hasta = date(2025, 12, 29), date(2026, 1, 4)
        for n, unidad in enumerate(('CAPACHO', 'KG', 'CAJA', 'BIN')):
            dia = desde + timedelta(days=n)
            self.entrega(n + 1, unidad, 125, momento=datetime.combine(dia, datetime.min.time()).replace(hour=15, tzinfo=timezone.utc))
        resultado = self.periodo(desde, hasta)
        self.assertEqual(len(resultado), 7)
        for dia, resumen in resultado.items():
            self.assertEqual(resumen, historial_diario(self.cosechador, dia))

    def test_una_obtencion_y_consultas_individuales_no_crecen_por_dia(self):
        from ..resumen_temporero import entregas_periodo
        desde = self.hoy - timedelta(days=6)
        for n in range(7):
            dia = desde + timedelta(days=n)
            self.entrega(momento=datetime.combine(dia, datetime.min.time()).replace(hour=15, tzinfo=timezone.utc))
        with patch('administracion.resumen_temporero.entregas_periodo', wraps=entregas_periodo) as obtener, CaptureQueriesContext(connection) as consultas:
            resultado = self.periodo(desde, self.hoy)
        obtener.assert_called_once_with(self.cosechador, desde, self.hoy)
        self.assertLessEqual(len(consultas), 3)
        self.assertEqual(sum(r['cantidad_entregas'] for r in resultado.values()), 7)

    def test_colectivo_una_vez_por_jornada_y_no_total_del_bin(self):
        from ..servicios_cuadrillas import resumen_jornada
        dia = self.hoy - timedelta(days=2)
        jornada = self.jornada(fecha=dia)
        otro = Trabajador.objects.create(rut='33333333-3', usuario=User.objects.create_user(username='periodo-ajeno'), cuartel_asignado=self.cosechador.cuartel_asignado)
        self.entrega(jornada=jornada, precio=0)
        self.entrega(jornada=jornada, precio=0)
        self.entrega(jornada=jornada, precio=0, trabajador=otro)
        BinCuadrilla.objects.create(jornada=jornada, planillera=self.usuario, tarifa_aplicada=10001)
        with patch('administracion.resumen_temporero.resumen_jornada', wraps=resumen_jornada) as repartir:
            resultado = self.periodo(self.hoy - timedelta(days=6), self.hoy)
        repartir.assert_called_once()
        self.assertEqual(resultado[dia]['provisional'], 6667)
        self.assertEqual(resultado[dia]['cantidad_entregas'], 2)
        self.assertEqual(resultado[self.hoy]['cantidad_entregas'], 0)
        JornadaCuadrilla.objects.filter(pk=jornada.pk).update(cerrada_en=self.ahora)
        self.assertEqual(self.periodo(dia, dia)[dia]['confirmada'], 6667)

    def test_nombres_colectivos_por_lote_en_siete_jornadas_sin_cambiar_ganancias(self):
        participantes = [self.cosechador]
        for n in range(9):
            cuenta = User.objects.create_user(username='historial-lote-' + str(n),
                first_name='Participante ficticio', is_active=n != 0)
            participantes.append(Trabajador.objects.create(rut='6000000' + str(n) + '-0',
                usuario=cuenta, cuartel_asignado=self.cosechador.cuartel_asignado))
        for n in range(7):
            jornada = self.jornada(fecha=self.hoy - timedelta(days=n))
            for trabajador in participantes:
                self.entrega(jornada=jornada, precio=0, trabajador=trabajador)
            BinCuadrilla.objects.create(jornada=jornada, planillera=self.usuario, tarifa_aplicada=10001)
        with CaptureQueriesContext(connection) as consultas:
            resultado = self.periodo(self.hoy - timedelta(days=6), self.hoy)
        self.assertEqual(len(consultas), 31)
        self.assertTrue(all(c['sql'].lstrip().upper().startswith('SELECT') for c in consultas))
        for resumen in resultado.values():
            self.assertEqual(resumen['cantidad_entregas'], 1)
            self.assertEqual(resumen['provisional'], 1001)
            self.assertEqual(resumen['confirmada'], 0)
            self.assertFalse(resumen['desconocidos'])

    def test_cero_desconocido_parcial_y_vacio_no_se_confunden(self):
        self.entrega(precio=0)
        ayer = self.hoy - timedelta(days=1)
        jornada = self.jornada(fecha=ayer)
        self.entrega(jornada=jornada, precio=0)
        anterior = self.hoy - timedelta(days=2)
        self.entrega(momento=datetime(2026, 11, 12, 15, tzinfo=timezone.utc))
        incompleta = self.entrega(momento=datetime(2026, 11, 12, 16, tzinfo=timezone.utc))
        RegistroCosecha.objects.filter(pk=incompleta.pk).update(tarifa_aplicada=None)
        resultado = self.periodo(self.hoy - timedelta(days=6), self.hoy)
        self.assertEqual(resultado[self.hoy]['confirmada'], 0)
        self.assertEqual(resultado[self.hoy]['cantidad_entregas'], 1)
        self.assertIsNone(resultado[ayer]['confirmada'])
        self.assertTrue(resultado[anterior]['parcial'])
        self.assertEqual(resultado[anterior]['confirmada'], 600)
        self.assertEqual(resultado[self.hoy - timedelta(days=6)]['cantidad_entregas'], 0)

    def test_fecha_local_offline_y_respaldo_antiguo_en_ventana(self):
        self.entrega(momento=datetime(2026, 11, 15, 2, tzinfo=timezone.utc))
        antiguo = self.entrega(fecha=date(2026, 11, 13))
        RegistroCosecha.objects.filter(pk=antiguo.pk).update(registrada_en=None)
        resultado = self.periodo(self.hoy - timedelta(days=6), self.hoy)
        self.assertEqual(resultado[self.hoy]['cantidad_entregas'], 1)
        self.assertEqual(resultado[date(2026, 11, 13)]['cantidad_entregas'], 1)

    def test_bisiesto_y_aislamiento_del_trabajador(self):
        dia = date(2024, 2, 29)
        self.entrega(momento=datetime(2024, 2, 29, 15, tzinfo=timezone.utc))
        otro = Trabajador.objects.create(rut='44444444-4', usuario=User.objects.create_user(username='ventana-ajena'), cuartel_asignado=self.cosechador.cuartel_asignado)
        self.entrega(99, 'BIN', 99999, momento=datetime(2024, 2, 29, 15, tzinfo=timezone.utc), trabajador=otro)
        resultado = self.periodo(date(2024, 2, 26), date(2024, 3, 3))
        self.assertEqual(len(resultado), 7)
        self.assertEqual(resultado[dia]['confirmada'], 600)
        self.assertEqual(resultado[dia]['cantidad_entregas'], 1)


class HistorialGraficoTests(TestCase):
    setUp = panel.PanelTemporeroTests.setUp
    entrega = panel.PanelTemporeroTests.entrega
    jornada = panel.PanelTemporeroTests.jornada

    def consultar(self, **parametros):
        return self.client.get(reverse('historial_temporero'), parametros)

    def test_grafico_siete_dias_con_enlaces_cruzando_anio(self):
        respuesta = self.consultar(fecha='2026-01-03')
        dias = respuesta.context['grafico']['dias']
        self.assertEqual([d['fecha'] for d in dias], [date(2025,12,28) + timedelta(days=n) for n in range(7)])
        self.assertContains(respuesta, 'data-grafico-fecha="2025-12-28"')
        self.assertContains(respuesta, '?mes=2025-12&amp;fecha=2025-12-28#resumenHistorial')
        self.assertContains(respuesta, 'Sin entregas registradas')

    def test_desconocido_cero_y_parcial_conservan_su_significado(self):
        self.entrega(precio=0)
        self.assertEqual(self.consultar().context['grafico']['dias'][-1]['importe'], '$0')
        desconocida = self.entrega()
        RegistroCosecha.objects.filter(pk=desconocida.pk).update(tarifa_aplicada=None)
        dia = self.consultar().context['grafico']['dias'][-1]
        self.assertTrue(dia['parcial'])
        self.assertIn('parcial', dia['estado'].lower())
        RegistroCosecha.objects.filter(tarifa_aplicada=0).update(tarifa_aplicada=None)
        dia = self.consultar().context['grafico']['dias'][-1]
        self.assertEqual(dia['importe'], 'Por confirmar')
        self.assertIsNone(dia['total'])

    def test_parcial_comparte_una_obtencion_para_grafico_y_detalle(self):
        from ..resumen_temporero import entregas_periodo
        self.entrega()
        with patch('administracion.resumen_temporero.entregas_periodo', wraps=entregas_periodo) as obtener:
            respuesta = self.client.get(reverse('historial_temporero'), {'fecha':'2026-11-14'},
                HTTP_X_HISTORIAL_PARTE='dia', HTTP_X_HISTORIAL_MES='2026-11')
        obtener.assert_called_once_with(self.cosechador, date(2026,11,8), self.hoy)
        datos = respuesta.json()
        self.assertIn('$600', datos['grafico'])
        self.assertIn('$600', datos['detalle'])
        self.assertNotIn('calendario', datos)
        self.assertIn('no-store', respuesta['Cache-Control'])

    def test_minimo_de_fecha_no_ofrece_enlaces_rechazados(self):
        respuesta = self.consultar(fecha='0002-01-01')
        dias = respuesta.context['grafico']['dias']
        self.assertEqual(len(dias), 7)
        self.assertEqual(sum(d['disponible'] for d in dias), 1)
        self.assertContains(respuesta, 'No disponible')
        self.assertNotContains(respuesta, 'href="?mes=0001')

    def test_reparto_y_confirmacion_no_se_presentan_como_pago(self):
        jornada = self.jornada()
        self.entrega(jornada=jornada, precio=0)
        BinCuadrilla.objects.create(jornada=jornada, planillera=self.usuario, tarifa_aplicada=12345)
        respuesta = self.consultar()
        dia = respuesta.context['grafico']['dias'][-1]
        self.assertIn('Provisional', dia['estado'])
        self.assertEqual(dia['total'], Decimal(12345))
        JornadaCuadrilla.objects.filter(pk=jornada.pk).update(cerrada_en=self.ahora)
        dia = self.consultar().context['grafico']['dias'][-1]
        self.assertIn('Confirmada', dia['estado'])
        self.assertContains(respuesta, 'no acreditan pagos realizados')
