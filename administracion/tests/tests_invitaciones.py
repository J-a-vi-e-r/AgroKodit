from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.utils import timezone

from .. import invitaciones as servicio
from ..models import Trabajador
from .apoyo_administrador import administrador_ficticio


class InvitacionesTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username="administrador-invitaciones", is_staff=True)
        administrador_ficticio(self.admin)
        self.ahora = timezone.now()

    def emitir(self, **datos):
        with patch.object(servicio.timezone, "now", return_value=self.ahora):
            return servicio.emitir_invitacion(
                usuario=datos.pop("usuario", self.admin), rut="12.345.678-5", **datos
            )

    def test_rrhh_puede_emitir_y_otros_roles_no(self):
        for cargo in ("Recursos Humanos", "Planillera/o", "Temporero/a", "Jefe/a de Cuadrilla"):
            with self.subTest(cargo=cargo):
                usuario = User.objects.create_user(username=cargo)
                Trabajador.objects.create(rut="perfil-" + str(usuario.pk), usuario=usuario, cargo=cargo)
                if cargo == "Recursos Humanos":
                    self.emitir(usuario=usuario)
                else:
                    with self.assertRaises(PermissionDenied):
                        self.emitir(usuario=usuario)
        self.admin.is_active = False
        with self.assertRaises(PermissionDenied):
            self.emitir()
        with self.assertRaises(PermissionDenied):
            self.emitir(usuario=AnonymousUser())
