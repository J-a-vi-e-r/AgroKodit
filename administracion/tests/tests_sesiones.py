"""Sesiones y redirecciones con cuentas ficticias y base aislada, nunca Atlas."""

from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.http import HttpResponse
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..models import Trabajador
from ..sesion_views import RespuestaPrivadaMiddleware
from . import CLAVE_PRUEBA
from .apoyo_administrador import administrador_ficticio


@override_settings(SESSION_COOKIE_NAME="agrokodit_sessionid", CSRF_COOKIE_NAME="agrokodit_csrftoken")
class SesionesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.cuentas = {}
        for numero, cargo in enumerate(
            ("Temporero/a", "Planillera/o", "Jefe/a de Cuadrilla", "Recursos Humanos")
        ):
            usuario = User.objects.create_user(username="sesion-" + str(numero), password=CLAVE_PRUEBA)
            Trabajador.objects.create(rut=f"{numero + 11111111}-{numero}", usuario=usuario, cargo=cargo)
            cls.cuentas[cargo] = usuario
        cls.cuentas["Admin"] = User.objects.create_user(
            username="sesion-admin", password=CLAVE_PRUEBA, is_staff=True
        )
        administrador_ficticio(cls.cuentas["Admin"])

    def entrar(self, cargo="Temporero/a", recordar=False, **extra):
        datos = {"username": self.cuentas[cargo].username, "password": CLAVE_PRUEBA, **extra}
        if recordar:
            datos["mantener_sesion"] = "on"
        return self.client.post(reverse("login"), datos)

    def test_sin_recordar_cookie_de_sesion_sin_fecha_persistente(self):
        respuesta = self.entrar()
        cookie = respuesta.cookies[settings.SESSION_COOKIE_NAME]
        self.assertFalse(cookie["max-age"])
        self.assertFalse(cookie["expires"])
        self.assertTrue(self.client.session.get_expire_at_browser_close())

    def test_recordar_dura_24_horas_sin_autorizar_offline_a_otro_rol(self):
        respuesta = self.entrar(recordar=True)
        self.assertIn(int(respuesta.cookies[settings.SESSION_COOKIE_NAME]["max-age"]), (86399, 86400))
        self.assertFalse(self.client.session["jornada_offline_autorizada"])
        self.assertFalse(self.client.session.get_expire_at_browser_close())

    def test_plazo_absoluto_incluso_con_actividad(self):
        from unittest.mock import patch

        for recordar, horas in ((False, 8), (True, 24)):
            self.client = Client()
            inicio = timezone.now()
            with patch("django.utils.timezone.now", return_value=inicio) as reloj:
                self.assertEqual(self.entrar(recordar=recordar).status_code, 302)
                fin = inicio + timedelta(hours=horas)
                reloj.return_value = fin - timedelta(seconds=1)
                sesion = self.client.session
                sesion["actividad"] = True
                sesion.save()
                self.assertEqual(self.client.get(reverse("sesion_estado")).status_code, 200)
                reloj.return_value = fin
                self.assertEqual(self.client.get(reverse("sesion_estado")).status_code, 401)

    def test_bloqueo_local_solo_afecta_al_acceso_original(self):
        self.entrar("Planillera/o")
        marca = self.client.session["marca_acceso"]
        self.client.cookies["agro_bloqueo_" + marca] = "1"
        self.assertEqual(self.client.get(reverse("sesion_estado")).status_code, 401)
        self.entrar("Admin")
        self.assertEqual(
            self.client.get(reverse("sesion_estado")).json()["cuenta"], str(self.cuentas["Admin"].pk)
        )

    def test_estado_solo_expone_la_propia_identidad_y_destino_por_rol(self):
        destinos = {
            "Temporero/a": "/",
            "Planillera/o": "/planillera/",
            "Jefe/a de Cuadrilla": "/jefe-cuadrilla/",
            "Recursos Humanos": "/recursos-humanos/",
            "Admin": "/",
        }
        for cargo, destino in destinos.items():
            self.client.logout()
            self.assertEqual(self.entrar(cargo).url, destino)
            respuesta = self.client.get(reverse("sesion_estado"))
            self.assertEqual(
                respuesta.json(),
                {"autenticado": True, "cuenta": str(self.cuentas[cargo].pk), "destino": destino},
            )
            self.assertIn("no-store", respuesta["Cache-Control"])
            self.assertFalse(respuesta.cookies)

    def test_consultar_estado_no_renueva_caducidad_ni_sesion(self):
        self.entrar(recordar=True)
        antes = Session.objects.get(session_key=self.client.session.session_key)
        self.client.get(reverse("sesion_estado"))
        despues = Session.objects.get(pk=antes.pk)
        self.assertEqual(
            (antes.expire_date, antes.session_data), (despues.expire_date, despues.session_data)
        )

    def test_sesion_caducada_no_devuelve_pagina_privada(self):
        self.entrar()
        Session.objects.filter(session_key=self.client.session.session_key).update(
            expire_date=timezone.now() - timedelta(seconds=1)
        )
        respuesta = self.client.get(reverse("sesion_estado"))
        self.assertEqual((respuesta.status_code, respuesta.json()), (401, {"autenticado": False}))
        for ruta in ("/", "/mi-qr/", "/historial/", "/planillera/"):
            respuesta = self.client.get(ruta)
            self.assertEqual(respuesta.status_code, 302)
            self.assertTrue(respuesta.url.startswith(reverse("login")))

    def test_logout_requiere_post_csrf_y_termina_sesion(self):
        self.entrar()
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        seguro = Client(enforce_csrf_checks=True)
        seguro.force_login(self.cuentas["Temporero/a"])
        self.assertEqual(seguro.post(reverse("logout")).status_code, 403)
        self.assertEqual(self.client.post(reverse("logout")).status_code, 302)
        self.assertEqual(self.client.get(reverse("sesion_estado")).status_code, 401)

    def test_otro_proyecto_con_sessionid_y_csrftoken_no_cambia_cuenta(self):
        self.entrar()
        self.client.cookies["sessionid"] = "sesion-de-otro-proyecto"
        self.client.cookies["csrftoken"] = "csrf-de-otro-proyecto"
        self.assertEqual(
            self.client.get(reverse("sesion_estado")).json()["cuenta"],
            str(self.cuentas["Temporero/a"].pk),
        )
        self.assertContains(self.client.get(reverse("inicio")), "sesion.js?v=sesion-7")

    def test_cambio_de_cuenta_se_refleja_en_estado_sin_usar_id_enviado(self):
        self.entrar()
        self.client.post(reverse("logout"))
        self.entrar("Planillera/o")
        respuesta = self.client.get(
            reverse("sesion_estado") + "?cuenta=" + str(self.cuentas["Temporero/a"].pk)
        )
        self.assertEqual(respuesta.json()["cuenta"], str(self.cuentas["Planillera/o"].pk))

    def test_next_del_temporero_conserva_historial_y_qr_pero_no_otro_panel(self):
        for destino in ("/historial/?mes=2026-11", "/mi-qr/"):
            self.client.logout()
            self.assertEqual(self.entrar(next=destino).url, destino)
        self.client.logout()
        self.assertEqual(self.entrar(next="/planillera/").url, "/")

    def test_middleware_impide_cache_privado_sin_cambiar_carcasa_publica(self):
        fabrica = RequestFactory()
        for ruta, contenido in (("/cuarteles/", "no-store"), ("/pwa/entregas/", "public")):
            peticion = fabrica.get(ruta)
            peticion.user = self.cuentas["Admin"]
            original = HttpResponse("Contenido ficticio", content_type="text/html")
            original["Cache-Control"] = "public"
            respuesta = RespuestaPrivadaMiddleware(lambda request: original)(peticion)
            self.assertIn(contenido, respuesta["Cache-Control"])

    def test_estado_no_acepta_escrituras(self):
        self.assertEqual(self.client.post(reverse("sesion_estado")).status_code, 405)

    def test_cuenta_sin_perfil_no_muestra_un_temporero_o_qr_incompleto(self):
        usuario = User.objects.create_user(username="sin-perfil-ficticio")
        self.client.force_login(usuario)
        respuesta = self.client.get(reverse("inicio"))
        self.assertContains(respuesta, "Necesitamos revisar tu cuenta")
        self.assertNotContains(respuesta, 'id="miCodigoQR"')
        Trabajador.objects.create(rut="99999999-9", usuario=usuario, cargo="Cargo no reconocido")
        self.assertContains(self.client.get(reverse("inicio")), "Necesitamos revisar tu cuenta")

    def test_contacto_cinco_roles_privacidad_y_perfil(self):
        from ..perfil import VERSION_AVISO
        for cargo in self.cuentas:
            with self.subTest(cargo=cargo):
                self.client = Client()
                panel = self.entrar(cargo).url
                primera = self.client.get(panel, follow=True)
                self.assertContains(primera, 'id="avisoUsoDatos"')
                self.assertNotContains(primera, "Completar mi perfil")
                self.client.post(reverse("cerrar_aviso_datos"), {"version": VERSION_AVISO})
                segunda = self.client.get(panel, follow=True)
                self.assertContains(segunda, 'href="/mi-perfil/#datos-contacto"', count=1)
                self.assertContains(segunda, "Más tarde")
                perfil = self.client.get(reverse("mi_perfil"))
                self.assertNotContains(perfil, "Completar mi perfil")
                self.assertContains(perfil, 'id="datos-contacto"')
                self.assertNotContains(self.client.get("/pwa/entregas/"), "Completar mi perfil")

    def test_contacto_guardar_y_posponer_hasta_nuevo_login(self):
        from ..perfil import VERSION_AVISO
        self.entrar(recordar=True)
        self.client.post(reverse("cerrar_aviso_datos"), {"version": VERSION_AVISO})
        for datos, visible in [({"email": "prueba@example.invalid"}, False),
                               ({"telefono": "987654321"}, False),
                               ({"telefono_emergencia": "987654321"}, True)]:
            self.assertEqual(self.client.post(reverse("mi_perfil"), datos).status_code, 302)
            self.assertEqual("Completar mi perfil" in self.client.get("/").content.decode(), visible)
            self.client.logout()
            self.entrar()
            self.assertEqual("Completar mi perfil" in self.client.get("/").content.decode(), visible)
        url = reverse("posponer_contacto")
        limite = self.client.session["limite_absoluto"]
        self.assertEqual(self.client.post(url, HTTP_X_REQUESTED_WITH="XMLHttpRequest").json(), {"cerrado": True})
        self.assertEqual(self.client.session["limite_absoluto"], limite)
        self.client.post(reverse("mi_perfil"), {"telefono": "  "})
        self.assertNotContains(self.client.get("/"), "Completar mi perfil")
        self.client.logout()
        self.entrar()
        self.assertContains(self.client.get("/"), "Completar mi perfil")

    def test_contacto_solo_post_autenticado_con_csrf(self):
        url = reverse("posponer_contacto")
        self.assertEqual(self.client.post(url).status_code, 302)
        self.entrar()
        self.assertEqual(self.client.get(url).status_code, 405)
        seguro = Client(enforce_csrf_checks=True)
        seguro.force_login(self.cuentas["Temporero/a"])
        self.assertEqual(seguro.post(url).status_code, 403)
        self.assertEqual(self.client.post(url).status_code, 302)

    def test_contacto_comparte_lectura_con_privacidad(self):
        from unittest.mock import patch
        from ..perfil import DatosCuenta, VERSION_AVISO, preparar_aviso

        request = RequestFactory().post("/")
        request.session = {}
        with patch.object(DatosCuenta.objects, "filter") as consulta:
            consulta.return_value.values_list.return_value.first.return_value = (VERSION_AVISO, "  ")
            preparar_aviso(request, self.cuentas["Admin"])
            consulta.assert_called_once_with(usuario_id=self.cuentas["Admin"].pk)
            consulta.return_value.values_list.assert_called_once_with("version_aviso_presentado", "telefono")
        self.assertEqual(request.session, {"recordatorio_contacto": "pendiente"})
