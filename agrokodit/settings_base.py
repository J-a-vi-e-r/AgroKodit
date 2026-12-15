import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
ROOT_URLCONF = "agrokodit.urls"
WSGI_APPLICATION = "agrokodit.wsgi.application"
INSTALLED_APPS = [
    "agrokodit.apps_backend_oficial.MongoAdminConfig",
    "agrokodit.apps_backend_oficial.MongoAuthConfig",
    "agrokodit.apps_backend_oficial.MongoContentTypesConfig",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "administracion",
    "django_mongodb_backend",
]
DEFAULT_AUTO_FIELD = "django_mongodb_backend.fields.ObjectIdAutoField"
MIGRATION_MODULES = {
    "admin": "agrokodit.mongo_migrations.admin",
    "auth": "agrokodit.mongo_migrations.auth",
    "contenttypes": "agrokodit.mongo_migrations.contenttypes",
    "administracion": "administracion.migrations_oficiales",
}
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "administracion.sesion_views.RespuestaPrivadaMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
TIME_ZONE = "America/Santiago"
LANGUAGE_CODE = "es"
USE_TZ = True
LOGIN_REDIRECT_URL = "inicio"
LOGOUT_REDIRECT_URL = "login"
AGROKODIT_DIAGNOSTICO_TIEMPOS = False
