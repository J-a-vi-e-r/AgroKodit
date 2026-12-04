"""Configuración independiente de Atlas para pruebas autorizadas con datos ficticios."""
import os
from pathlib import Path
import re
import secrets

from django.core.exceptions import ImproperlyConfigured


def variable_obligatoria(nombre):
    valor = os.environ.get(nombre)
    if not valor:
        raise ImproperlyConfigured(f'Falta la variable de entorno {nombre}.')
    return valor


BASE_DIR = Path(__file__).resolve().parent.parent
BASE_PRUEBAS = 'agrokodit_pruebas'
HOST_PRUEBAS = variable_obligatoria('AGROKODIT_TEST_HOST')
USUARIO_PRUEBAS = variable_obligatoria('AGROKODIT_TEST_USER')
if not re.fullmatch(r'[a-zA-Z0-9-]+\.[a-zA-Z0-9-]+\.mongodb\.net', HOST_PRUEBAS):
    raise ImproperlyConfigured('AGROKODIT_TEST_HOST debe ser solo el host Atlas, sin URI, ruta ni credenciales.')
if USUARIO_PRUEBAS != 'agrokodit_tester':
    raise ImproperlyConfigured('Este entorno admite exclusivamente el usuario agrokodit_tester.')
if os.environ.get('AGROKODIT_TEST_DB', BASE_PRUEBAS) != BASE_PRUEBAS:
    raise ImproperlyConfigured('Este entorno admite exclusivamente la base agrokodit_pruebas.')

SECRET_KEY = secrets.token_urlsafe(48)
DEBUG = False
ALLOWED_HOSTS = ['127.0.0.1', 'localhost', 'testserver']
INSTALLED_APPS = [
    'django.contrib.admin', 'django.contrib.auth', 'django.contrib.contenttypes',
    'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles', 'administracion',
]
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware', 'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware', 'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware', 'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]
ROOT_URLCONF = 'agrokodit.urls'
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates', 'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.request', 'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages',
    ]},
}]
DATABASES = {'default': {
    'ENGINE': 'djongo', 'NAME': BASE_PRUEBAS, 'ENFORCE_SCHEMA': False,
    'CLIENT': {
        # No se aceptan URI externas ni opciones que cambien el destino fijo.
        'host': f'mongodb+srv://{HOST_PRUEBAS}/{BASE_PRUEBAS}',
        'username': USUARIO_PRUEBAS, 'password': variable_obligatoria('AGROKODIT_TEST_PASSWORD'),
        'authSource': 'admin', 'tls': True, 'retryWrites': False, 'connect': False,
        'serverSelectionTimeoutMS': 5000, 'connectTimeoutMS': 5000, 'socketTimeoutMS': 5000,
    },
    # Impide que el ejecutor de pruebas elija automáticamente otra base en Atlas.
    'TEST': {'NAME': BASE_PRUEBAS},
}}
LANGUAGE_CODE = 'es'
TIME_ZONE = 'America/Santiago'
USE_TZ = True
STATIC_URL = '/static/'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
LOGIN_REDIRECT_URL = 'inicio'
LOGOUT_REDIRECT_URL = 'login'
