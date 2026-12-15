"""Desarrollo exclusivo en la interfaz de bucle local."""

from .settings_base import *
from .funciones import configurar

SECRET_KEY = os.environ.get("AGROKODIT_LOCAL_SECRET_KEY", "")
if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5:
    raise ImproperlyConfigured("Genera AGROKODIT_LOCAL_SECRET_KEY según la guía de instalación.")
_puerto = os.environ.get("AGROKODIT_LOCAL_PORT", "27162")
if not _puerto.isascii() or not _puerto.isdecimal() or not 1024 <= int(_puerto) <= 65535:
    raise ImproperlyConfigured("Puerto local inválido.")
DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
DATABASES = {
    "default": {
        "ENGINE": "django_mongodb_backend",
        "NAME": "agrokodit_local",
        "HOST": f"mongodb://127.0.0.1:{_puerto}/?directConnection=true&replicaSet=agrolocal",
    }
}
SESSION_COOKIE_NAME = "agrokodit_local_sessionid"
CSRF_COOKIE_NAME = "agrokodit_local_csrftoken"
globals().update(configurar("AGROKODIT_LOCAL_"))
