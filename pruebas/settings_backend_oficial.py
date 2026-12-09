"""Solo ensayo de base VACÍA localhost; no importa configuración privada."""
import os
import re

from django.core.exceptions import ImproperlyConfigured

nombre = os.environ.get('AGROKODIT_OFICIAL_BASE', '')
puerto = os.environ.get('AGROKODIT_OFICIAL_PUERTO', '')
if not re.fullmatch(r'agrokodit_wsgi_[0-9a-f]{16}', nombre) or not puerto.isdecimal() or not 1024 <= int(puerto) <= 65535:
    raise ImproperlyConfigured('Ejecutar exclusivamente mediante ensayo_backend_oficial.py.')

SECRET_KEY = os.environ['AGROKODIT_OFICIAL_CLAVE']
DEBUG = False
ALLOWED_HOSTS = ['127.0.0.1', 'testserver']
ROOT_URLCONF = 'agrokodit.urls'
WSGI_APPLICATION = 'agrokodit.wsgi.application'
INSTALLED_APPS = [
    'agrokodit.apps_backend_oficial.MongoAdminConfig',
    'agrokodit.apps_backend_oficial.MongoAuthConfig',
    'agrokodit.apps_backend_oficial.MongoContentTypesConfig',
    'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles',
    'administracion', 'django_mongodb_backend',
]
DEFAULT_AUTO_FIELD = 'django_mongodb_backend.fields.ObjectIdAutoField'
MIGRATION_MODULES = {
    'admin': 'agrokodit.mongo_migrations.admin',
    'auth': 'agrokodit.mongo_migrations.auth',
    'contenttypes': 'agrokodit.mongo_migrations.contenttypes',
    'administracion': 'administracion.migrations_oficiales',
}
DATABASES = {'default': {'ENGINE': 'django_mongodb_backend', 'NAME': nombre,
    'HOST': 'mongodb://127.0.0.1:' + puerto, 'OPTIONS': {'directConnection': True,
    'serverSelectionTimeoutMS': 3000, 'connectTimeoutMS': 3000}}}
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'administracion.sesion_views.RespuestaPrivadaMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]
TEMPLATES = [{'BACKEND': 'django.template.backends.django.DjangoTemplates', 'APP_DIRS': True,
    'OPTIONS': {'context_processors': ['django.template.context_processors.request',
    'django.contrib.auth.context_processors.auth', 'django.contrib.messages.context_processors.messages']}}]
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
STATIC_URL = '/static/'
TIME_ZONE = 'America/Santiago'
LANGUAGE_CODE = 'es'
USE_TZ = True
LOGIN_REDIRECT_URL = 'inicio'
LOGOUT_REDIRECT_URL = 'login'
SESSION_COOKIE_NAME = 'agrokodit_oficial_sessionid'
CSRF_COOKIE_NAME = 'agrokodit_oficial_csrftoken'
INVITACIONES_ACTIVAS = AUTORREGISTRO_ACTIVO = False
AGROKODIT_DIAGNOSTICO_TIEMPOS = False
COSECHA_TRAZABILIDAD_ACTIVA = COSECHA_REPORTES_ACTIVOS = False
COSECHA_INTERVALO_SEGUNDOS = 60
