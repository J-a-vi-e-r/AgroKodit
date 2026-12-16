"""Pruebas con datos ficticios; ejecutar solo con la configuración local aislada."""

import uuid

from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings
from django.urls import reverse

from ..models import (
    AsignacionJefeCuadrilla,
    Cuadrilla,
    MiembroCuadrilla,
    RegistroCosecha,
    Trabajador,
)
from ..panel_jefe import cuadrillas_del_jefe
from ..permisos import es_jefe_cuadrilla
from ..services import registrar_cosecha
from ..servicios_cuadrillas import obtener_jornada
from . import CLAVE_PRUEBA
from .apoyo_administrador import administrador_ficticio


@override_settings(COSECHA_INTERVALO_SEGUNDOS=0)
class JefeCuadrillaTests(TestCase):
    def setUp(self):
        from .tests_cuadrillas import CuadrillaTests

        CuadrillaTests.setUp(self)
        self.jefe = User.objects.create_user(
            username="jefe-local", password=CLAVE_PRUEBA, first_name="Jefe ficticio"
        )
        self.perfil_jefe = Trabajador.objects.create(
            rut="44444444-4", usuario=self.jefe, cargo="Jefe/a de Cuadrilla"
        )
        self.otro_jefe = User.objects.create_user(username="otro-jefe", first_name="Jefe ajeno")
        Trabajador.objects.create(rut="55555555-5", usuario=self.otro_jefe, cargo="Jefe de Cuadrilla/a")
        self.admin = User.objects.create_user(username="admin-local", is_staff=True)
        administrador_ficticio(self.admin)
        self.ajena = Cuadrilla.objects.create(
            nombre="Cuadrilla ajena reservada", cuartel=self.cuadrilla.cuartel, planillera=self.usuario
        )
        AsignacionJefeCuadrilla.objects.create(cuadrilla=self.cuadrilla, jefe=self.jefe)
        AsignacionJefeCuadrilla.objects.create(cuadrilla=self.ajena, jefe=self.otro_jefe)
        self.url = reverse("jefe_cuadrilla")
        self.client.force_login(self.jefe)

    def test_paneles_sin_lecturas_repetidas_de_geografia(self):
        from unittest.mock import patch
        from pymongo.collection import Collection
        from ..models import Cuartel, Predio, Huerto

        for cuenta, ruta in [(self.jefe, "jefe_cuadrilla"), (self.usuario, "planillera")]:
            with self.subTest(ruta=ruta):
                self.client.force_login(cuenta)
                with patch.object(Collection, "aggregate", autospec=True, side_effect=Collection.aggregate) as consultas:
                    respuesta = self.client.get(reverse(ruta), {"cuadrilla": self.cuadrilla.pk})
                self.assertEqual(respuesta.context["cuadrilla_actual"].pk, self.cuadrilla.pk)
                self.assertContains(respuesta, self.huerto.predio.nombre)
                tablas = [llamada.args[0].name for llamada in consultas.call_args_list]
                self.assertIn(Cuadrilla._meta.db_table, tablas)
                for modelo in (Cuartel, Huerto, Predio):
                    self.assertLessEqual(tablas.count(modelo._meta.db_table), 0 if ruta == "jefe_cuadrilla" else 1)

    def entrega(self, **cambios):
        datos = dict(
            usuario=self.usuario,
            trabajador_rut=self.cosechador.pk,
            cantidad=1,
            entrega_uuid=uuid.uuid4(),
        )
        datos.update(cambios)
        return registrar_cosecha(**datos)[0]

    def datos_cuadrilla(self, **cambios):
        datos = {
            "nombre": self.cuadrilla.nombre,
            "cuartel": self.cuadrilla.cuartel_id,
            "modalidad_pago": self.cuadrilla.modalidad_pago,
            "planillera": self.usuario.pk,
            "trabajadores": [self.cosechador.pk, self.otro.pk],
            "jefe": self.jefe.pk,
        }
        datos.update(cambios)
        return datos

    def test_login_panel_y_next_seguros_sin_permisos_administrativos(self):
        self.client.logout()
        for destino in ("/planillera/", "/cuadrillas/", "https://otro.invalid/", "/accounts/login/"):
            respuesta = self.client.post(
                reverse("login"),
                {"username": self.jefe.username, "password": CLAVE_PRUEBA, "next": destino},
            )
            self.assertEqual(respuesta.url, self.url)
            self.client.logout()
        respuesta = self.client.post(
            reverse("login"),
            {
                "username": self.jefe.username,
                "password": CLAVE_PRUEBA,
                "next": self.url + "?fecha=2026-01-02",
            },
        )
        self.assertEqual(respuesta.url, self.url + "?fecha=2026-01-02")
        self.assertRedirects(self.client.get(reverse("inicio")), self.url)
        self.jefe.refresh_from_db()
        self.assertFalse(self.jefe.is_staff)
        self.assertFalse(self.jefe.is_superuser)
        self.assertFalse(self.jefe.user_permissions.exists())

    def test_variantes_existentes_del_cargo_y_cuenta_inactiva(self):
        for cargo in ("Jefe/a de Cuadrilla", "Jefe de Cuadrilla/a", " JEFE DE CUADRILLA "):
            self.perfil_jefe.cargo = cargo
            self.perfil_jefe.save()
            self.assertTrue(es_jefe_cuadrilla(self.jefe))
            self.assertEqual(self.client.get(self.url).status_code, 200)
        self.jefe.is_active = False
        self.assertFalse(es_jefe_cuadrilla(self.jefe))
        self.assertFalse(es_jefe_cuadrilla(AnonymousUser()))

    def test_sesion_y_roles_obligatorios(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        for usuario in (self.usuario, self.cosechador.usuario, self.admin):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            with self.assertRaises(PermissionDenied):
                list(cuadrillas_del_jefe(usuario))

    def test_solo_cuadrillas_asignadas_y_rechazo_de_identificadores_ajenos(self):
        respuesta = self.client.get(self.url)
        self.assertContains(respuesta, self.cuadrilla.nombre)
        self.assertNotContains(respuesta, self.ajena.nombre)
        for clave in (self.ajena.pk, uuid.uuid4(), "no-es-uuid"):
            self.assertEqual(self.client.get(self.url, {"cuadrilla": clave}).status_code, 404)
        self.assertEqual(list(cuadrillas_del_jefe(self.jefe)), [self.cuadrilla])

    def test_varias_cuadrillas_para_un_mismo_jefe(self):
        AsignacionJefeCuadrilla.objects.filter(cuadrilla=self.ajena).update(jefe=self.jefe)
        respuesta = self.client.get(self.url, {"cuadrilla": self.ajena.pk})
        self.assertEqual(len(respuesta.context["asignadas"]), 2)
        self.assertEqual(respuesta.context["cuadrilla_actual"].pk, self.ajena.pk)

    def test_historial_conserva_cuadrilla_aunque_cambie_el_integrante(self):
        self.entrega()
        MiembroCuadrilla.objects.filter(trabajador=self.cosechador).update(cuadrilla=self.ajena)
        jornada_ajena = obtener_jornada(self.ajena, crear=True)
        registro = RegistroCosecha.objects.first()
        RegistroCosecha.objects.create(
            trabajador=self.cosechador,
            cuartel=self.cuadrilla.cuartel,
            tarifa=registro.tarifa,
            cantidad=1,
            jornada_cuadrilla=jornada_ajena,
        )
        respuesta = self.client.get(self.url)
        resumen = respuesta.context["resumen"]
        self.assertEqual(resumen["semana"]["entregas"], 1)
        self.assertEqual(resumen["integrantes"], [{"nombre": "Otra persona"}])
        self.assertEqual(resumen["historial"][0]["nombre"], "Cosechador de prueba")
