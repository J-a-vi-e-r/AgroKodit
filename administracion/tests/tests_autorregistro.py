import uuid

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from .. import autorregistro, invitaciones
from ..models import InvitacionTrabajador, Trabajador
from . import CLAVE_PRUEBA
from .apoyo_administrador import administrador_ficticio

CONFIGURACION = dict(
    INVITACIONES_ACTIVAS=True,
    AUTORREGISTRO_ACTIVO=True,
    PRIVACIDAD_RESPONSABLE="Responsable ficticio de pruebas",
    PRIVACIDAD_CONTACTO="privacidad@example.invalid",
    PRIVACIDAD_POLITICA_REVISADA=True,
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
)


def datos(codigo):
    return dict(
        codigo=codigo,
        rut="12.345.678-5",
        nombre="Persona",
        apellido="Ficticia",
        password1=CLAVE_PRUEBA,
        password2=CLAVE_PRUEBA,
        privacidad="on",
    )


@override_settings(**CONFIGURACION)
class AutorregistroTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user(username="emisor-ficticio", is_staff=True)
        administrador_ficticio(self.admin)
        self.invitacion, self.codigo = invitaciones.emitir_invitacion(
            usuario=self.admin, rut="12345678-5"
        )
        self.datos = datos(self.codigo)
        self.url = reverse("registro_invitacion")

    def test_alta_solo_temporero_sin_asignacion_y_puede_iniciar_sesion(self):
        respuesta = self.client.post(self.url, self.datos)
        self.assertRedirects(respuesta, reverse("login"))
        persona = User.objects.get(username="12345678-5")
        trabajador = Trabajador.objects.get(usuario=persona)
        self.assertTrue(persona.check_password(self.datos["password1"]))
        self.assertTrue(persona.is_active)
        self.assertFalse(persona.is_staff or persona.is_superuser)
        self.assertEqual((trabajador.cargo, trabajador.cuartel_asignado_id), ("Temporero/a", None))
        self.assertIsInstance(trabajador.qr_uuid, uuid.UUID)
        self.assertFalse(persona.groups.exists() or persona.user_permissions.exists())
        self.invitacion.refresh_from_db()
        self.assertEqual(self.invitacion.estado, "UTILIZADA")
        self.assertIsNotNone(self.invitacion.utilizada_en)
        self.assertTrue(self.client.login(username="12345678-5", password=self.datos["password1"]))

    def test_codigo_utilizado_no_crea_otra_cuenta(self):
        autorregistro.registrar(self.datos)
        antes = (
            list(User.objects.values()),
            list(Trabajador.objects.values()),
            list(InvitacionTrabajador.objects.values()),
        )
        self.assertEqual(self.client.post(self.url, self.datos).status_code, 400)
        self.assertEqual(
            antes,
            (
                list(User.objects.values()),
                list(Trabajador.objects.values()),
                list(InvitacionTrabajador.objects.values()),
            ),
        )

    def test_rut_equivocado_e_invalido_no_reservan(self):
        for rut in ("99999999-9", "12345678-0", "texto"):
            with self.subTest(rut=rut):
                self.assertEqual(self.client.post(self.url, dict(self.datos, rut=rut)).status_code, 400)
        self.invitacion.refresh_from_db()
        self.assertEqual(self.invitacion.estado, "PENDIENTE")
