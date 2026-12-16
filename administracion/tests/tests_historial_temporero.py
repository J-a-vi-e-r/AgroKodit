"""Historial propio con datos ficticios, sin depender de conexiones a Atlas."""

from datetime import date, datetime
from datetime import timezone as zona_utc
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from ..models import BinCuadrilla, JornadaCuadrilla, RegistroCosecha, Trabajador
from . import tests_panel_temporero as panel


class HistorialTemporeroTests(TestCase):
    # Reutilizar los datos y el reloj, sin heredar ni duplicar los tests anteriores.
    setUp = panel.PanelTemporeroTests.setUp
    entrega = panel.PanelTemporeroTests.entrega
    jornada = panel.PanelTemporeroTests.jornada

    def consultar(self, **parametros):
        return self.client.get(reverse("historial_temporero"), parametros)

    def test_semana_cruza_mes_sin_mezclar_indicadores(self):
        self.entrega(momento=datetime(2025, 12, 31, 16, tzinfo=zona_utc.utc), precio=720)
        self.entrega(momento=datetime(2026, 1, 12, 16, tzinfo=zona_utc.utc))
        contexto = self.consultar(fecha="2026-01-01").context
        self.assertEqual(contexto['grafico']['dias'][-2]['confirmada'], 720)
        self.assertEqual(contexto['historial']['cantidad_entregas'], 0)
        self.assertEqual(contexto['calendario']['dias_actividad'], {date(2026, 1, 12)})

    def test_anonimo_roles_y_post_no_pueden_consultar(self):
        self.client.logout()
        self.assertEqual(self.consultar().status_code, 302)
        from .apoyo_administrador import administrador_ficticio

        for usuario in (
            self.usuario,
            administrador_ficticio(User.objects.create_user(username="admin-ficticio", is_staff=True)),
        ):
            self.client.force_login(usuario)
            self.assertEqual(self.consultar().status_code, 403)
        for cargo in ("Recursos Humanos", "Jefe/a de Cuadrilla"):
            self.perfil.cargo = cargo
            self.perfil.save(update_fields=["cargo"])
            self.client.force_login(self.usuario)
            self.assertEqual(self.consultar().status_code, 403)
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.client.post(reverse("historial_temporero")).status_code, 405)

    def test_identidad_solo_sesion_ignora_identificadores_ajenos(self):
        self.entrega()
        persona = User.objects.create_user(username="persona-ajena", first_name="Nombre secreto ajeno")
        otro = Trabajador.objects.create(rut="33333333-3", usuario=persona)
        RegistroCosecha.objects.create(
            trabajador=otro,
            cuartel=self.cosechador.cuartel_asignado,
            tarifa=self.tarifa,
            cantidad=50,
            unidad_aplicada="BIN",
            tarifa_aplicada=99999,
            registrada_en=self.ahora,
        )
        respuesta = self.consultar(trabajador=otro.pk, rut=otro.pk, trabajador_id=otro.pk)
        self.assertEqual(respuesta.context["historial"]["confirmada"], 600)
        self.assertEqual(respuesta.context["historial"]["cantidad_entregas"], 1)
        self.assertNotContains(respuesta, "Nombre secreto ajeno")
        self.assertNotContains(respuesta, otro.pk)

    def test_limites_del_dia_chileno_y_no_fecha_de_sincronizacion(self):
        for instante in (
            datetime(2026, 11, 14, 2, 59, 59, tzinfo=zona_utc.utc),
            datetime(2026, 11, 14, 3, tzinfo=zona_utc.utc),
            datetime(2026, 11, 15, 2, 59, 59, tzinfo=zona_utc.utc),
            datetime(2026, 11, 15, 3, tzinfo=zona_utc.utc),
        ):
            self.entrega(momento=instante, fecha=date(2026, 11, 16))
        resumen = self.consultar(fecha="2026-11-14").context["historial"]
        self.assertEqual(resumen["cantidad_entregas"], 2)
        self.assertEqual(resumen["confirmada"], 1200)

    def test_cambio_horario_verano_sin_crear_medianoche_inexistente(self):
        self.entrega(momento=datetime(2026, 9, 6, 3, 59, tzinfo=zona_utc.utc))
        self.entrega(momento=datetime(2026, 9, 6, 4, tzinfo=zona_utc.utc))
        self.assertEqual(self.consultar(fecha="2026-09-06").context["historial"]["cantidad_entregas"], 1)

    def test_limite_invierno_no_supone_desfase_fijo(self):
        self.entrega(momento=datetime(2026, 6, 5, 3, 59, 59, tzinfo=zona_utc.utc))
        self.entrega(momento=datetime(2026, 6, 5, 4, tzinfo=zona_utc.utc))
        self.assertEqual(self.consultar(fecha="2026-06-05").context["historial"]["cantidad_entregas"], 1)

    def test_hora_desconocida_utiliza_fecha_antigua(self):
        antiguo = self.entrega(fecha=date(2026, 10, 4))
        RegistroCosecha.objects.filter(pk=antiguo.pk).update(registrada_en=None)
        respuesta = self.consultar(fecha="2026-10-04")
        self.assertEqual(respuesta.context["historial"]["confirmada"], 600)
        self.assertContains(respuesta, "Hora desconocida")

    def test_unidades_separadas_tarifas_historicas_y_formato(self):
        self.entrega(1, "CAPACHO", 600)
        self.entrega(1, "BIN", 12000)
        self.entrega(Decimal("2.5"), "KG", 250)
        self.huerto.tarifa_pago = 99999
        self.huerto.save()
        respuesta = self.consultar()
        historial = respuesta.context["historial"]
        self.assertEqual(
            {f["unidad"]: f["cantidad"] for f in historial["produccion"]},
            {"CAPACHO": 1, "BIN": 1, "KG": Decimal("2.5")},
        )
        self.assertEqual(historial["confirmada"], 13225)
        for texto in ("1 capacho", "1 bin", "2,5 kilos", "$13.225"):
            self.assertContains(respuesta, texto)

    def test_bins_estadisticos_individuales_no_generan_segundo_pago(self):
        jornada = self.jornada("INDIVIDUAL")
        self.entrega(1, "BIN", 12000, jornada=jornada)
        BinCuadrilla.objects.create(jornada=jornada, planillera=self.usuario, tarifa_aplicada=0)
        historial = self.consultar().context["historial"]
        self.assertEqual(historial["confirmada"], 12000)
        self.assertEqual(historial["repartos"], [])

    def test_ultimas_entregas_primero_con_tarifas_originales(self):
        for hora, precio in ((15, 1200), (16, 1500)):
            self.entrega(momento=datetime(2026, 10, 4, hora, tzinfo=zona_utc.utc), precio=precio)
        respuesta = self.consultar(fecha="2026-10-04")
        filas = respuesta.context['historial']['entregas']
        self.assertEqual([fila['tarifa'] for fila in filas], [1500, 1200])
        self.assertContains(respuesta, "$1.500")
        self.assertContains(respuesta, "$1.200")

    def test_aporte_abierto_sin_bin_no_es_error_historico(self):
        jornada = self.jornada(fecha=date(2026, 10, 4))
        self.entrega(jornada=jornada, precio=0)
        respuesta = self.consultar(fecha="2026-10-04")
        self.assertContains(respuesta, "Aporte registrado. Aún no hay bines completados.")
        self.assertNotContains(respuesta, "faltan datos históricos")
        self.assertIsNone(respuesta.context["historial"]["provisional"])

    def test_reparto_prop_cerrado_o_provisional_una_vez_y_fecha_jornada(self):
        jornada = self.jornada(fecha=date(2026, 10, 4))
        persona = User.objects.create_user(username="otro-aportante")
        otro = Trabajador.objects.create(
            rut="33333333-3", usuario=persona, cuartel_asignado=self.cosechador.cuartel_asignado
        )
        self.entrega(jornada=jornada, precio=0)
        self.entrega(jornada=jornada, precio=0)
        self.entrega(jornada=jornada, precio=0, trabajador=otro)
        BinCuadrilla.objects.create(jornada=jornada, planillera=self.usuario, tarifa_aplicada=10001)
        respuesta = self.consultar(fecha="2026-10-04")
        self.assertEqual(respuesta.context["historial"]["confirmada"], 0)
        self.assertEqual(respuesta.context["historial"]["provisional"], 6667)
        self.assertEqual(len(respuesta.context["historial"]["repartos"]), 1)
        self.assertContains(respuesta, "Provisional")
        self.assertNotContains(respuesta, "$10.001")
        JornadaCuadrilla.objects.filter(pk=jornada.pk).update(cerrada_en=self.ahora)
        self.cosechador.cuartel_asignado = None
        self.cosechador.save(update_fields=["cuartel_asignado"])
        historial = self.consultar(fecha="2026-10-04").context["historial"]
        self.assertEqual(historial["confirmada"], 6667)
        self.assertEqual(historial["provisional"], 0)
        self.assertFalse(historial["mostrar_provisional"])
        self.assertEqual(historial["produccion"], [{"unidad": "CAPACHO", "cantidad": 2}])
        self.assertEqual(self.consultar().context["historial"]["cantidad_entregas"], 0)

    def test_sin_tarifa_ni_unidad_no_convierte_desconocidos_en_cero(self):
        registro = self.entrega()
        RegistroCosecha.objects.filter(pk=registro.pk).update(tarifa_aplicada=None, unidad_aplicada=None)
        respuesta = self.consultar()
        self.assertIsNone(respuesta.context["historial"]["confirmada"])
        self.assertContains(respuesta, "Por confirmar")
        self.assertContains(respuesta, "unidad histórica desconocida")
        self.assertNotContains(respuesta, "$0")

    def parcial(self, parte="dia", **parametros):
        return self.client.get(
            reverse("historial_temporero"),
            parametros,
            HTTP_X_HISTORIAL_PARTE=parte,
            HTTP_X_HISTORIAL_MES="2026-11",
        )
