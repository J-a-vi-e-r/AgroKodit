import uuid

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from ..forms import CuadrillaForm
from ..models import Cuadrilla, Cuartel, Huerto, MiembroCuadrilla, Trabajador
from ..services import registrar_cosecha
from ..servicios_cuadrillas import (
    guardar_cuadrilla,
    obtener_jornada,
    registrar_bin,
    resumen_jornada,
)
from .apoyo_administrador import administrador_ficticio


@override_settings(COSECHA_INTERVALO_SEGUNDOS=0)
class GestionCuadrillasTests(TestCase):
    def setUp(self):
        from .tests_cuadrillas import CuadrillaTests

        CuadrillaTests.setUp(self)
        self.admin = User.objects.create_user(username="admin-ficticio", is_staff=True)
        administrador_ficticio(self.admin)
        otra = User.objects.create_user(username="planillera-ficticia", first_name="Nueva planillera")
        Trabajador.objects.create(rut="44444444-4", usuario=otra, cargo="PLanillera/o")
        self.planillera_nueva = otra
        persona = User.objects.create_user(username="disponible", first_name="Integrante disponible")
        self.disponible = Trabajador.objects.create(
            rut="55555555-5",
            usuario=persona,
            cargo="Temporero/a",
            cuartel_asignado=self.cuadrilla.cuartel,
        )
        self.url = reverse("cuadrillas")
        self.editar = reverse("editar_cuadrilla", args=[self.cuadrilla.pk])
        self.client.force_login(self.admin)

    def datos(self, **cambios):
        datos = {
            "nombre": "Nueva cuadrilla",
            "cuartel": str(self.cuadrilla.cuartel_id),
            "modalidad_pago": "COLECTIVO_BIN",
            "planillera": str(self.planillera_nueva.pk),
            "trabajadores": [self.disponible.pk],
        }
        datos.update(cambios)
        return datos

    def test_modal_conserva_csrf_y_permisos(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.admin)
        self.assertEqual(
            cliente.post(self.editar, self.datos(), HTTP_X_REQUESTED_WITH="XMLHttpRequest").status_code,
            403,
        )
        cliente.get(self.editar, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        datos = self.datos(csrfmiddlewaretoken=cliente.cookies[settings.CSRF_COOKIE_NAME].value)
        self.assertEqual(
            cliente.post(self.editar, datos, HTTP_X_REQUESTED_WITH="XMLHttpRequest").status_code, 200
        )
        for usuario in (self.usuario, self.otro.usuario):
            self.client.force_login(usuario)
            self.assertEqual(
                self.client.get(self.editar, HTTP_X_REQUESTED_WITH="XMLHttpRequest").status_code, 403
            )
            self.assertEqual(
                self.client.post(
                    self.editar, self.datos(), HTTP_X_REQUESTED_WITH="XMLHttpRequest"
                ).status_code,
                403,
            )

    def test_editar_cambia_asignaciones_sin_alterar_historial_ni_qr(self):
        aporte, _ = registrar_cosecha(
            usuario=self.usuario, trabajador_rut=self.otro.pk, cantidad=1, entrega_uuid=uuid.uuid4()
        )
        bin, _ = registrar_bin(
            usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, entrega_uuid=uuid.uuid4()
        )
        qr = self.otro.qr_uuid
        datos = self.datos(
            nombre="Cuadrilla editada", trabajadores=[self.cosechador.pk, self.disponible.pk]
        )
        self.assertRedirects(self.client.post(self.editar, datos), self.url)
        self.cuadrilla.refresh_from_db()
        self.assertEqual(self.cuadrilla.planillera_id, self.planillera_nueva.pk)
        self.assertEqual(
            set(
                MiembroCuadrilla.objects.filter(cuadrilla=self.cuadrilla).values_list(
                    "trabajador_id", flat=True
                )
            ),
            {self.cosechador.pk, self.disponible.pk},
        )
        self.assertFalse(MiembroCuadrilla.objects.filter(trabajador=self.otro).exists())
        aporte.refresh_from_db()
        bin.refresh_from_db()
        self.otro.refresh_from_db()
        self.assertEqual(self.otro.qr_uuid, qr)
        self.assertEqual(aporte.tarifa_aplicada, 0)
        self.assertEqual(bin.tarifa_aplicada, 10001)
        resumen = resumen_jornada(obtener_jornada(self.cuadrilla))
        self.assertEqual((resumen["capachos"], resumen["cantidad_bines"]), (1, 1))

    def test_nombre_y_rol_de_planillera_validos(self):
        for cambios in (
            {"nombre": "   "},
            {"nombre": "x" * 101},
            {"planillera": self.admin.pk},
            {"planillera": self.otro.usuario_id},
        ):
            with self.subTest(cambios=cambios):
                self.assertFalse(CuadrillaForm(self.datos(**cambios)).is_valid())
        self.planillera_nueva.is_active = False
        self.planillera_nueva.save()
        self.assertFalse(CuadrillaForm(self.datos()).is_valid())

    def test_cuartel_bin_y_trabajadores_del_mismo_cuartel(self):
        huerto = Huerto.objects.create(nombre="Individual", predio=self.huerto.predio, tipo_unidad="KG")
        cuartel = Cuartel.objects.create(nombre="Otro cuartel", huerto=huerto, hectareas=1)
        self.assertFalse(CuadrillaForm(self.datos(cuartel=cuartel.pk)).is_valid())
        self.disponible.cuartel_asignado = cuartel
        self.disponible.save()
        formulario = CuadrillaForm(self.datos())
        self.assertFalse(formulario.is_valid())
        self.assertIn("trabajadores", formulario.errors)
        with self.assertRaises(ValidationError):
            guardar_cuadrilla(usuario=self.admin, datos=self.datos())
        self.assertEqual(Cuadrilla.objects.count(), 1)

    def test_no_asigna_trabajador_a_dos_cuadrillas(self):
        self.assertFalse(CuadrillaForm(self.datos(trabajadores=[self.cosechador.pk])).is_valid())
        self.assertEqual(
            self.client.post(self.url, self.datos(trabajadores=[self.cosechador.pk])).status_code, 200
        )
        self.assertEqual(
            MiembroCuadrilla.objects.get(trabajador=self.cosechador).cuadrilla_id, self.cuadrilla.pk
        )
