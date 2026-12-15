import os
import secrets
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from agrokodit.funciones import configurar


class ConfiguracionTests(SimpleTestCase):
    def test_solo_replica_local(self):
        base = settings.DATABASES["default"]
        self.assertRegex(
            base["HOST"], r"^mongodb://127\.0\.0\.1:[0-9]+/\?directConnection=true&replicaSet=agrolocal$"
        )
        self.assertRegex(base["NAME"], r"^test_agro_[0-9a-f]{20}$")
        self.assertEqual(
            settings.MIGRATION_MODULES["administracion"], "administracion.migrations_oficiales"
        )

    def test_dependencias_obligatorias(self):
        for nombre in (
            "ESTADISTICAS",
            "REPORTES",
            "PDF",
            "PANEL_REPORTES",
            "POLITICA_REVISADA",
            "AUTORREGISTRO",
        ):
            with self.subTest(nombre=nombre), patch.dict(os.environ, {"CASO_" + nombre: "1"}):
                with self.assertRaises(ImproperlyConfigured):
                    configurar("CASO_")

    def test_publicacion_sin_acceso_externo(self):
        import runpy

        entorno = {
            "SECRET_KEY": secrets.token_hex(40),
            "ATLAS_HOST": "prueba.invalid.mongodb.net",
            "HOST": "prueba.onrender.com",
            "DB_NAME": "agrokodit_https_ensayo",
            "MONGODB_URI": "mongodb+srv://"
            + secrets.token_hex(8)
            + ":"
            + secrets.token_hex(24)
            + "@prueba.invalid.mongodb.net/",
        }
        with patch.dict(os.environ, {"AGROKODIT_HTTPS_" + k: v for k, v in entorno.items()}, clear=True):
            modulo = "agrokodit.settings_produccion"
            valores = runpy.run_module(modulo)
            self.assertFalse(valores["DEBUG"])
            self.assertTrue(valores["SECURE_SSL_REDIRECT"])
            self.assertTrue(valores["SESSION_COOKIE_SECURE"])
            self.assertFalse(valores["AUTORREGISTRO_ACTIVO"])
            self.assertNotEqual(valores["SESSION_COOKIE_NAME"], settings.SESSION_COOKIE_NAME)
            for clave, valor in [
                ("DB_NAME", "otra"),
                ("HOST", "*"),
                ("SECRET_KEY", ""),
                ("MONGODB_URI", entorno["MONGODB_URI"] + "?tls=false"),
            ]:
                with patch.dict(os.environ, {"AGROKODIT_HTTPS_" + clave: valor}):
                    with self.assertRaises(ImproperlyConfigured):
                        runpy.run_module(modulo)
