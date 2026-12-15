import uuid
from datetime import date, datetime
from datetime import timezone as zona_utc
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from ..models import Cuadrilla, JornadaCuadrilla, RegistroCosecha, Tarifa


class PanelTemporeroTests(TestCase):
    def setUp(self):
        from .tests_planillera import PlanilleraTests

        PlanilleraTests.setUp(self)
        self.hoy = date(2026, 11, 14)
        self.ahora = datetime(2026, 11, 14, 15, tzinfo=zona_utc.utc)
        reloj = patch("django.utils.timezone.now", return_value=self.ahora)
        reloj.start()
        self.addCleanup(reloj.stop)
        self.tarifa = Tarifa.objects.create(
            nombre="Histórica ficticia", precio=600, tipo_unidad="capacho"
        )
        self.client.force_login(self.cosechador.usuario)

    def entrega(
        self,
        cantidad=1,
        unidad="CAPACHO",
        precio=600,
        fecha=None,
        momento=None,
        jornada=None,
        trabajador=None,
    ):
        trabajador = trabajador or self.cosechador
        registro = RegistroCosecha.objects.create(
            trabajador=trabajador,
            cuartel=trabajador.cuartel_asignado,
            tarifa=self.tarifa,
            cantidad=cantidad,
            unidad_aplicada=unidad,
            tarifa_aplicada=precio,
            registrada_en=momento or self.ahora,
            jornada_cuadrilla=jornada,
        )
        if fecha is not None:
            # Corregir únicamente el dato ficticio local para fechas deterministas.
            RegistroCosecha.objects.filter(pk=registro.pk).update(fecha=fecha)
        return registro

    def produccion(self, resultado, periodo="hoy"):
        return {fila["unidad"]: fila["cantidad"] for fila in resultado["produccion_" + periodo]}

    def test_regresion_tres_capachos_600_produccion_y_pago_coherentes(self):
        self.entrega()
        self.entrega()
        respuesta = self.client.get(reverse("inicio"))
        self.assertEqual(respuesta.context["ganancia_hoy"], 1200)
        self.entrega()
        respuesta = self.client.get(reverse("inicio"))
        self.assertEqual(respuesta.context["ganancia_hoy"], 1800)
        self.assertEqual(respuesta.context["ganancia_semana"], 1800)
        self.assertEqual(self.produccion(respuesta.context), {"CAPACHO": 3})
        self.assertEqual(self.produccion(respuesta.context, "semana"), {"CAPACHO": 3})
        self.cosechador.refresh_from_db()
        self.assertEqual(self.cosechador.recolectado_hoy, 0)
        self.assertContains(respuesta, "capachos")
        self.assertNotContains(respuesta, "+0%")
        self.assertNotContains(respuesta, ">Presente<")

    def jornada(self, modo="COLECTIVO_BIN", fecha=None):
        cuadrilla = Cuadrilla.objects.create(
            nombre="Cuadrilla ficticia",
            cuartel=self.cosechador.cuartel_asignado,
            planillera=self.usuario,
            modalidad_pago=modo,
        )
        return JornadaCuadrilla.objects.create(
            id=uuid.uuid4(), cuadrilla=cuadrilla, fecha=fecha or self.hoy, modalidad_pago=modo
        )
