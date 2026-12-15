import uuid
from datetime import timedelta
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..forms import RegistroCosechaForm
from ..services import registrar_cosecha
from ..servicios_cuadrillas import (
    cerrar_jornada,
    guardar_cuadrilla,
    obtener_jornada,
    registrar_bin,
    resumen_jornada,
)


@override_settings(COSECHA_INTERVALO_SEGUNDOS=0)
class ModalidadesPagoTests(TestCase):
    def setUp(self):
        from .tests_gestion_cuadrillas import GestionCuadrillasTests

        GestionCuadrillasTests.setUp(self)
        self.cuadrilla.modalidad_pago = "INDIVIDUAL"
        self.cuadrilla.save()

    def entrega(self, cantidad=1, **cambios):
        datos = dict(
            usuario=self.usuario,
            trabajador_qr=self.cosechador.qr_uuid,
            cantidad=cantidad,
            entrega_uuid=uuid.uuid4(),
        )
        datos.update(cambios)
        return registrar_cosecha(**datos)

    def bin(self, **cambios):
        datos = dict(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, entrega_uuid=uuid.uuid4())
        datos.update(cambios)
        return registrar_bin(**datos)

    def resumen(self):
        return resumen_jornada(obtener_jornada(self.cuadrilla))

    def test_pago_individual_en_todas_las_unidades_y_bines_sin_pago_extra(self):
        for unidad, cantidad in (("CAPACHO", 1), ("CAJA", 2), ("KG", 2.5), ("BIN", 2)):
            self.huerto.tipo_unidad = unidad
            self.huerto.tarifa_pago = 500
            self.huerto.save()
            registro, creado = self.entrega(cantidad)
            self.assertTrue(creado)
            self.assertEqual((registro.unidad_aplicada, registro.tarifa_aplicada), (unidad, 500))
            bin, _ = self.bin()
            self.assertEqual(bin.tarifa_aplicada, 0)
            self.assertEqual(bin.jornada.modalidad_pago, "INDIVIDUAL")
        resumen = self.resumen()
        self.assertFalse(resumen["colectiva"])
        self.assertEqual(resumen["total"], 0)
        self.assertEqual(resumen["total_individual"], 3750)
        self.assertEqual(resumen["cantidad_bines"], 4)
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.client.get(reverse("inicio")).context["ganancia_hoy"], 3750)

    def test_individual_no_necesita_cierre_para_cobrar_y_tarifa_no_se_recalcula(self):
        self.huerto.tipo_unidad = "CAPACHO"
        self.huerto.tarifa_pago = 500
        self.huerto.save()
        entrega, _ = self.entrega()
        self.bin()
        self.huerto.tarifa_pago = 900
        self.huerto.save()
        self.bin()
        self.assertEqual(self.resumen()["total_individual"], 500)
        repetido, creado = self.entrega(entrega_uuid=entrega.entrega_uuid)
        self.assertFalse(creado)
        self.assertEqual(repetido.tarifa_aplicada, 500)
        cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
        self.assertEqual(self.resumen()["total_individual"], 500)

    def test_capacho_individual_sigue_siendo_uno_y_cajas_admiten_cantidad(self):
        self.huerto.tipo_unidad = "CAPACHO"
        self.huerto.save()
        with self.assertRaises(ValidationError):
            self.entrega(2)
        self.huerto.tipo_unidad = "CAJA"
        self.huerto.save()
        datos = {"trabajador": self.cosechador.pk, "cantidad": 2, "entrega_uuid": uuid.uuid4()}
        self.assertTrue(RegistroCosechaForm(datos, usuario=self.usuario).is_valid())
        self.assertEqual(self.entrega(2)[0].cantidad, 2)

    def test_bin_produccion_sin_entregas_puede_cerrar_sin_generar_pago(self):
        bin, _ = self.bin()
        cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
        self.assertEqual(self.resumen()["total_individual"], 0)
        self.assertEqual(self.resumen()["total"], 0)
        self.assertFalse(self.bin(entrega_uuid=bin.pk)[1])

    def test_historico_colectivo_y_nueva_jornada_individual_se_suman_una_vez(self):
        from ..servicios_cuadrillas import ganancias_cuadrilla

        self.cuadrilla.modalidad_pago = "COLECTIVO_BIN"
        self.cuadrilla.save()
        anterior, _ = self.entrega()
        self.bin()
        cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
        hoy = timezone.localdate()
        with patch(
            "administracion.servicios_cuadrillas.timezone.localdate",
            return_value=hoy + timedelta(days=1),
        ):
            datos = {
                "nombre": self.cuadrilla.nombre,
                "cuartel": self.cuadrilla.cuartel_id,
                "planillera": self.usuario.pk,
                "trabajadores": [self.cosechador.pk, self.otro.pk],
                "modalidad_pago": "INDIVIDUAL",
            }
            guardar_cuadrilla(usuario=self.admin, datos=datos, instancia=self.cuadrilla)
            self.huerto.tipo_unidad, self.huerto.tarifa_pago = "CAPACHO", 500
            self.huerto.save()
            nueva, _ = self.entrega()
            self.bin()
            self.bin()
        anterior.refresh_from_db()
        self.assertEqual((anterior.unidad_aplicada, anterior.tarifa_aplicada), ("CAPACHO", 0))
        self.assertEqual(anterior.jornada_cuadrilla.modalidad_pago, "COLECTIVO_BIN")
        self.assertEqual(nueva.jornada_cuadrilla.modalidad_pago, "INDIVIDUAL")
        self.assertEqual(ganancias_cuadrilla(self.cosechador, hoy, hoy + timedelta(days=1)), 10501)
