import struct
from pathlib import Path

from django.test import SimpleTestCase
from django.urls import reverse


class PWATests(SimpleTestCase):
    def test_manifest_publico_sin_sesion_y_sin_datos_personales(self):
        respuesta = self.client.get(reverse("pwa_manifest"))
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta["Content-Type"], "application/manifest+json")
        datos = respuesta.json()
        self.assertEqual(
            (datos["name"], datos["display"], datos["scope"], datos["start_url"]),
            ("AgroKODIT", "standalone", "/", "/"),
        )
        self.assertEqual([i["sizes"] for i in datos["icons"]], ["192x192", "512x512"])
        self.assertFalse(respuesta.cookies)

    def test_worker_publico_tipo_scope_y_no_cache(self):
        respuesta = self.client.get(reverse("pwa_service_worker"))
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta["Content-Type"], "application/javascript")
        self.assertEqual(respuesta["Service-Worker-Allowed"], "/")
        self.assertIn("no-store", respuesta["Cache-Control"])
        self.assertFalse(respuesta.cookies)
        for nombre in ("pwa_service_worker", "pwa_manifest"):
            self.assertEqual(self.client.post(reverse(nombre)).status_code, 405)

    def test_iconos_png_reales_y_dimensiones_correctas(self):
        carpeta = Path(__file__).resolve().parents[1] / "static/administracion/pwa"
        for lado in (192, 512):
            contenido = (carpeta / f"icon-{lado}.png").read_bytes()
            self.assertEqual(contenido[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack("!II", contenido[16:24]), (lado, lado))

    def test_login_declara_manifest_y_conserva_csrf(self):
        respuesta = self.client.get(reverse("login"))
        self.assertContains(respuesta, "manifest.webmanifest")
        self.assertContains(respuesta, "csrfmiddlewaretoken")
        self.assertContains(respuesta, "administracion/pwa/registro.js")
        self.assertContains(respuesta, "administracion/js/tema.js")
        self.assertContains(respuesta, "administracion/css/tema.css")
        self.assertContains(respuesta, "data-tema-toggle")
