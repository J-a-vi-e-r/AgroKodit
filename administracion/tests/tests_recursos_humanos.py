from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from ..models import AsignacionJefeCuadrilla, Cuadrilla, Cuartel, Trabajador
from . import CLAVE_PRUEBA


@override_settings(COSECHA_INTERVALO_SEGUNDOS=0)
class RecursosHumanosTests(TestCase):
    def setUp(self):
        from .tests_gestion_cuadrillas import GestionCuadrillasTests

        GestionCuadrillasTests.setUp(self)
        self.rrhh = User.objects.create_user(
            username="66666666-6", password=CLAVE_PRUEBA, first_name="Personal RRHH"
        )
        self.perfil_rrhh = Trabajador.objects.create(
            rut=self.rrhh.username, usuario=self.rrhh, cargo="Recursos Humanos"
        )
        self.par = User.objects.create_user(username="77777777-7", first_name="Otra cuenta RRHH")
        self.perfil_par = Trabajador.objects.create(
            rut=self.par.username, usuario=self.par, cargo="Recursos Humanos"
        )
        self.perfil_admin = Trabajador.objects.create(
            rut="88888888-8", usuario=self.admin, cargo="Jefe/a de Cuadrilla"
        )
        self.url = reverse("recursos_humanos")
        self.client.force_login(self.rrhh)

    def alta(self, **cambios):
        datos = {
            "rut": "99999999-9",
            "nombre": "Persona nueva",
            "apellido": "Solo pruebas",
            "password": CLAVE_PRUEBA,
            "cargo": "Temporero/a",
            "cuartel": str(self.cuadrilla.cuartel_id),
        }
        datos.update(cambios)
        return datos

    def estado(self, trabajador, activo, cliente=None, **datos):
        return (cliente or self.client).post(
            reverse("estado_trabajador", args=[trabajador.pk]), {"activo": activo, **datos}
        )

    def crear_jefe_con_supervision(self):
        usuario = User.objects.create_user(
            username="jefe-supervision", first_name="Jefe con dos cuadrillas"
        )
        jefe = Trabajador.objects.create(rut="10101010-1", usuario=usuario, cargo="Jefe de Cuadrilla")
        otro_cuartel = Cuartel.objects.create(
            nombre="Sector Sur supervisado", huerto=self.cuadrilla.cuartel.huerto, hectareas=1
        )
        segundo_grupo = Cuadrilla.objects.create(
            nombre="Segunda cuadrilla supervisada",
            cuartel=otro_cuartel,
            planillera=self.usuario,
            modalidad_pago="INDIVIDUAL",
        )
        for grupo in (self.cuadrilla, segundo_grupo):
            AsignacionJefeCuadrilla.objects.create(cuadrilla=grupo, jefe=usuario)
        return jefe, segundo_grupo

    def crear_pendiente(self, rut="17171717-5", cargo="Temporero/a", activo=True):
        usuario = User.objects.create_user(
            username=rut, first_name="Persona pendiente", last_name="Ficticia", is_active=activo
        )
        return Trabajador.objects.create(rut=rut, usuario=usuario, cargo=cargo, cuartel_asignado=None)
