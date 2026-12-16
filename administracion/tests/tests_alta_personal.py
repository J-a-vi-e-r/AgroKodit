from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, connections
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from pymongo.collection import Collection

from ..models import ActividadAdministrativa, Cuartel, Huerto, Predio, Trabajador
from ..personal import AltaPersonalForm, registrar_personal
from .tests_recursos_humanos import RecursosHumanosTests


@override_settings(ACTIVIDAD_ADMIN_ACTIVA=True)
class AltaPersonalTests(TestCase):
    def setUp(self):
        RecursosHumanosTests.setUp(self)
        self.url = reverse("registros")
        self.datos = RecursosHumanosTests.alta(self)

    def eventos(self):
        return ActividadAdministrativa.objects.filter(modulo="personal", accion="crear").count()

    def test_valida_una_vez_y_recarga_sin_repetir_geografia(self):
        for i, actor in enumerate((self.rrhh, self.admin)):
            self.client.force_login(actor)
            datos = dict(self.datos, rut=("9.999.999-3", "6-k")[i])
            with patch.object(AltaPersonalForm, "clean_rut", autospec=True, side_effect=AltaPersonalForm.clean_rut) as limpiar:
                respuesta = self.client.post(self.url, datos)
            self.assertEqual(respuesta.status_code, 302)
            self.assertEqual(limpiar.call_count, 1)
            perfil = Trabajador.objects.get(pk=("9999999-3", "6-K")[i])
            self.assertTrue(perfil.usuario.check_password(datos["password"]))
            self.assertEqual(perfil.cuartel_asignado_id, self.cuadrilla.cuartel_id)
            with patch.object(Collection, "aggregate", autospec=True, side_effect=Collection.aggregate) as consultas:
                pagina = self.client.get(respuesta.url)
            self.assertContains(pagina, datos["nombre"])
            for modelo in (Cuartel, Huerto, Predio):
                self.assertEqual(sum(c.args[0].name == modelo._meta.db_table for c in consultas.call_args_list), 1)

    def test_rut_invalido_y_variantes_historicas(self):
        for rut in ("6-1", "0-0", "sin-rut"):
            self.assertEqual(self.client.post(self.url, dict(self.datos, rut=rut)).status_code, 400)
        User.objects.create_user(username=" 00.006 - k ")
        self.assertEqual(self.client.post(self.url, dict(self.datos, rut="6-K")).status_code, 400)
        Trabajador.objects.create(rut="99.999.999-9", usuario=User.objects.create_user(username="anterior"))
        self.assertEqual(self.client.post(self.url, self.datos).status_code, 400)
        self.assertEqual(self.eventos(), 0)

    def test_ubicacion_incompatible_y_alta_pendiente(self):
        predio = Predio.objects.create(nombre="Alternativo", ubicacion="Prueba")
        datos = dict(self.datos, predio_id=str(predio.pk))
        self.assertEqual(self.client.post(self.url, datos).status_code, 400)
        self.assertEqual(self.client.post(self.url, dict(self.datos, cuartel="")).status_code, 302)
        self.assertIsNone(Trabajador.objects.get(pk=self.datos["rut"]).cuartel_asignado_id)

    def test_colision_qr_revierte_alta(self):
        crear = Trabajador.objects.create
        qr = self.perfil_rrhh.qr_uuid
        with patch.object(Trabajador.objects, "create", side_effect=lambda **kw: crear(qr_uuid=qr, **kw)):
            self.assertEqual(self.client.post(self.url, self.datos).status_code, 400)
        self.assertFalse(User.objects.filter(username=self.datos["rut"]).exists())
        self.assertEqual(Trabajador.objects.get(qr_uuid=qr).pk, self.perfil_rrhh.pk)
        self.assertEqual(self.eventos(), 0)

    def test_permisos_frescos_y_restriccion_de_cargos(self):
        self.assertEqual(self.client.post(self.url, dict(self.datos, cargo="Recursos Humanos")).status_code, 400)
        self.assertEqual(self.client.post(self.url, dict(self.datos, is_staff="1")).status_code, 400)
        Trabajador.objects.filter(pk=self.perfil_rrhh.pk).update(cargo="Temporero/a")
        with self.assertRaises(PermissionDenied):
            registrar_personal(usuario=self.rrhh, datos=self.datos)
        self.assertEqual(self.client.post(self.url, self.datos).status_code, 403)
        self.assertEqual(self.eventos(), 0)

    def test_fallo_revierte_cuenta_y_permite_reintento(self):
        with patch.object(Trabajador.objects, "create", side_effect=DatabaseError):
            self.assertEqual(self.client.post(self.url, self.datos).status_code, 400)
        self.assertFalse(User.objects.filter(username=self.datos["rut"]).exists())
        self.assertFalse(Trabajador.objects.filter(pk=self.datos["rut"]).exists())
        self.assertEqual(self.eventos(), 0)
        self.assertEqual(self.client.post(self.url, self.datos).status_code, 302)
        self.assertEqual(self.eventos(), 1)

    def test_dos_altas_concurrentes_un_solo_exito(self):
        cliente = Client()
        cliente.force_login(self.admin)
        barrera = Barrier(2, timeout=15)
        crear = User.objects.create_user

        def esperar(**kwargs):
            barrera.wait()
            return crear(**kwargs)

        def enviar(par):
            cliente, rut = par
            try:
                return cliente.post(self.url, dict(self.datos, rut=rut)).status_code
            finally:
                connections.close_all()

        with patch.object(User.objects, "create_user", side_effect=esperar):
            with ThreadPoolExecutor(max_workers=2) as pool:
                estados = list(pool.map(enviar, [(cliente, "99.999.999-9"), (self.client, "99999999-9")]))
        self.assertCountEqual(estados, [302, 400])
        cuenta = User.objects.get(username=self.datos["rut"])
        self.assertTrue(cuenta.is_active)
        self.assertEqual(Trabajador.objects.get(pk=self.datos["rut"]).usuario_id, cuenta.pk)
        self.assertEqual(self.eventos(), 1)
