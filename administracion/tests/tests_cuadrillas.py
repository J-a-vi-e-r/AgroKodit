import uuid
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..models import (
    BinCuadrilla,
    Cuadrilla,
    JornadaCuadrilla,
    MiembroCuadrilla,
    RegistroCosecha,
    Trabajador,
)
from ..services import registrar_cosecha
from ..servicios_cuadrillas import (
    cerrar_jornada,
    obtener_jornada,
    registrar_bin,
    reservar_jornada,
    resumen_jornada,
)


@override_settings(COSECHA_INTERVALO_SEGUNDOS=0)
class CuadrillaTests(TestCase):
    def setUp(self):
        from .tests_planillera import PlanilleraTests

        PlanilleraTests.setUp(self)
        self.huerto.tipo_unidad = "BIN"
        self.huerto.tarifa_pago = 10001
        self.huerto.save()
        self.cuadrilla = Cuadrilla.objects.create(
            nombre="Cuadrilla ficticia",
            cuartel=self.cosechador.cuartel_asignado,
            planillera=self.usuario,
        )
        MiembroCuadrilla.objects.create(trabajador=self.cosechador, cuadrilla=self.cuadrilla)
        otro = User.objects.create_user(username="tercero", first_name="Otra persona")
        self.otro = Trabajador.objects.create(
            rut="33333333-3", usuario=otro, cargo="Temporero/a", cuartel_asignado=self.cuadrilla.cuartel
        )
        MiembroCuadrilla.objects.create(trabajador=self.otro, cuadrilla=self.cuadrilla)
        self.client.force_login(self.usuario)

    def aporte(self, trabajador=None, **cambios):
        datos = dict(
            usuario=self.usuario,
            trabajador_rut=(trabajador or self.cosechador).pk,
            cantidad=1,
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

    def test_aporte_no_genera_pago_individual_ni_cambia_qr(self):
        qr = self.cosechador.qr_uuid
        registro, creado = self.aporte()
        self.assertTrue(creado)
        self.assertEqual(
            (registro.unidad_aplicada, registro.cantidad, registro.tarifa_aplicada), ("CAPACHO", 1, 0)
        )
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
        self.assertEqual((resumen["cantidad_bines"], resumen["total"]), (2, 30001))
        self.assertIsNotNone(primero.registrada_en)
        self.assertEqual(primero.planillera_id, self.usuario.pk)
        self.assertEqual(primero.jornada.fecha, timezone.localdate())

    def test_reparto_proporcional_y_redondeo_sin_perder_pesos(self):
        self.bin()
        self.aporte()
        self.aporte()
        self.aporte(self.otro)
        resumen = self.resumen()
        montos = {fila["trabajador_id"]: fila["monto"] for fila in resumen["reparto"]}
        self.assertEqual(montos, {self.cosechador.pk: 6667, self.otro.pk: 3334})
        self.assertEqual(sum(montos.values()), 10001)
        self.assertEqual(resumen["estado"], "Provisional")

    def test_pendiente_y_confirmacion_de_cierre_obligatoria(self):
        self.bin()
        self.assertIn("Pendiente", self.resumen()["estado"])
        with self.assertRaises(ValidationError):
            cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
        self.aporte()
        with self.assertRaises(ValidationError):
            cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=False)
        jornada = cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
        self.assertIsNotNone(jornada.cerrada_en)
        self.assertEqual(jornada.cerrada_por_id, self.usuario.pk)
        self.assertEqual(self.resumen()["estado"], "Confirmado")
        with self.assertRaises(ValidationError):
            self.bin()
        with self.assertRaises(ValidationError):
            self.aporte()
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
        otro = User.objects.create_user(username="otra-planillera")
        Trabajador.objects.create(rut="44444444-4", usuario=otro, cargo="Planillera/o")
        with self.assertRaises(PermissionDenied):
            self.bin(usuario=otro)
        with self.assertRaises(PermissionDenied):
            self.aporte(usuario=otro)
        with self.assertRaises(PermissionDenied):
            self.bin(usuario=self.otro.usuario)
        self.cosechador.cuartel_asignado = None
        self.cosechador.save()
        with self.assertRaises(ValidationError):
            self.aporte()

    def test_bloqueo_compartido_impide_cierre_y_entregas_simultaneas(self):
        self.bin()
        self.aporte()
        jornada = obtener_jornada(self.cuadrilla)
        with reservar_jornada(jornada):
            with self.assertRaises(ValidationError):
                self.bin()
            with self.assertRaises(ValidationError):
                self.aporte()
            with self.assertRaises(ValidationError):
                cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
        self.assertIsNone(JornadaCuadrilla.objects.get(pk=jornada.pk).bloqueo)

    @override_settings(COSECHA_INTERVALO_SEGUNDOS=30)
    def test_aporte_qr_conserva_cooldown_y_prioridad_uuid(self):
        identificador = uuid.uuid4()
        primero, _ = self.aporte(trabajador_qr=self.cosechador.qr_uuid, entrega_uuid=identificador)
        self.assertFalse(
            self.aporte(trabajador_qr=self.cosechador.qr_uuid, entrega_uuid=identificador)[1]
        )
        with self.assertRaises(ValidationError):
            self.aporte()
        with patch(
            "administracion.services.timezone.now",
            return_value=primero.registrada_en + timedelta(seconds=30),
        ):
            self.assertTrue(self.aporte()[1])

    def test_solo_aportes_misma_jornada_y_asignacion_historica(self):
        self.aporte()
        anterior = timezone.localdate() - timedelta(days=1)
        with patch("administracion.servicios_cuadrillas.timezone.localdate", return_value=anterior):
            self.aporte(self.otro)
            self.bin()
        self.assertEqual((self.resumen()["capachos"], self.resumen()["cantidad_bines"]), (1, 0))
        MiembroCuadrilla.objects.filter(trabajador=self.cosechador).delete()
        self.assertEqual(self.resumen()["capachos"], 1)
        # Sin pertenencia actual se conserva el registro individual de BIN.
        individual, _ = self.aporte(cantidad=2)
        self.assertIsNone(individual.jornada_cuadrilla_id)
        self.assertEqual(individual.unidad_aplicada, "BIN")

    def test_panel_trabajador_no_duplica_pago_de_capachos(self):
        self.bin()
        self.aporte()
        self.cosechador.recolectado_hoy = 100
        self.cosechador.recolectado_semana = 100
        self.cosechador.save()
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.client.get(reverse("inicio")).context["ganancia_hoy"], 0)
        cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
        self.assertEqual(self.client.get(reverse("inicio")).context["ganancia_hoy"], 10001)
