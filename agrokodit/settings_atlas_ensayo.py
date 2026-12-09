"""Render + Atlas NUEVO de ensayo. Sin configuracion privada ni fallback local."""
import os
from pathlib import Path
import re
from urllib.parse import parse_qsl, unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured

_variables = ('AGROKODIT_HTTPS_SECRET_KEY', 'AGROKODIT_HTTPS_MONGODB_URI',
              'AGROKODIT_HTTPS_ATLAS_HOST', 'AGROKODIT_HTTPS_DB_NAME', 'AGROKODIT_HTTPS_HOST')
_faltantes = [nombre for nombre in _variables if not os.environ.get(nombre, '').strip()]
if _faltantes:
    raise ImproperlyConfigured('Faltan variables obligatorias: ' + ', '.join(_faltantes))

SECRET_KEY = os.environ['AGROKODIT_HTTPS_SECRET_KEY']
if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5 or SECRET_KEY.startswith('django-insecure-'):
    raise ImproperlyConfigured('AGROKODIT_HTTPS_SECRET_KEY requiere una clave segura de al menos 50 caracteres.')

_base = 'agrokodit_https_ensayo'
if os.environ['AGROKODIT_HTTPS_DB_NAME'] != _base:
    raise ImproperlyConfigured('AGROKODIT_HTTPS_DB_NAME solo admite agrokodit_https_ensayo.')

_atlas = os.environ['AGROKODIT_HTTPS_ATLAS_HOST'].lower()
_publico = os.environ['AGROKODIT_HTTPS_HOST'].lower()
_etiqueta = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
if not re.fullmatch(r'(?:' + _etiqueta + r'\.)+mongodb\.net', _atlas):
    raise ImproperlyConfigured('AGROKODIT_HTTPS_ATLAS_HOST debe ser el hostname Atlas aprobado, sin URL ni puerto.')
if not re.fullmatch(_etiqueta + r'\.onrender\.com', _publico):
    raise ImproperlyConfigured('AGROKODIT_HTTPS_HOST debe ser el hostname onrender.com asignado, sin URL ni puerto.')

# urlsplit no resuelve DNS. No usar parse_uri de PyMongo: SRV consultaria red.
_uri = os.environ['AGROKODIT_HTTPS_MONGODB_URI']
try:
    _partes = urlsplit(_uri)
    _opciones = parse_qsl(_partes.query, keep_blank_values=True, strict_parsing=True)
    _permitidas = {'authsource': 'admin', 'retrywrites': 'true', 'w': 'majority',
                  'tls': 'true', 'ssl': 'true'}
    _nombres = [k.lower() for k, v in _opciones]
    _valida = (_partes.scheme == 'mongodb+srv' and _partes.hostname == _atlas
        and _partes.port is None and bool(_partes.username) and bool(_partes.password)
        and unquote(_partes.path) in ('', '/', '/' + _base) and not _partes.fragment
        and not any(c.isspace() for c in _uri) and len(_nombres) == len(set(_nombres))
        and all((k.lower() == 'appname' and bool(v)) or _permitidas.get(k.lower()) == v.lower()
                for k, v in _opciones))
except ValueError:
    _valida = False
if not _valida:
    # Nunca incluir URI, usuario, contrasena ni excepcion original en el rechazo.
    raise ImproperlyConfigured('AGROKODIT_HTTPS_MONGODB_URI incompatible: revisar SRV, host, credenciales, base y opciones TLS.')

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = False
ALLOWED_HOSTS = [_publico]
CSRF_TRUSTED_ORIGINS = ['https://' + _publico]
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
DATABASES = {'default': {'ENGINE': 'django_mongodb_backend', 'NAME': _base,
    'HOST': _uri, 'OPTIONS': {'tls': True, 'authSource': 'admin'}}}
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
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
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage'},
}
# Conservar las URLs actuales; el worker raiz lo sirve la vista, no WhiteNoise.
WHITENOISE_USE_FINDERS = False
WHITENOISE_AUTOREFRESH = False
SECURE_SSL_REDIRECT = True
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
SESSION_COOKIE_NAME = 'agrokodit_https_ensayo_sessionid'
CSRF_COOKIE_NAME = 'agrokodit_https_ensayo_csrftoken'
# HSTS/preload se revisaran tras comprobar el origen y proxy reales; no silenciar W004.
TIME_ZONE = 'America/Santiago'
LANGUAGE_CODE = 'es'
USE_TZ = True
LOGIN_REDIRECT_URL = 'inicio'
LOGOUT_REDIRECT_URL = 'login'
INVITACIONES_ACTIVAS = AUTORREGISTRO_ACTIVO = False
AGROKODIT_DIAGNOSTICO_TIEMPOS = False
COSECHA_TRAZABILIDAD_ACTIVA = COSECHA_REPORTES_ACTIVOS = False
COSECHA_INTERVALO_SEGUNDOS = 60
