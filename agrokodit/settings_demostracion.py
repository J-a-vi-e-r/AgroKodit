"""Demostración académica independiente: datos ficticios y SQLite en memoria."""
from pathlib import Path

# No importar settings.py, datos.py ni variables de conexión de Atlas.
BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = 'solo-demostracion-local-no-usar-en-produccion'
DEBUG = True
ALLOWED_HOSTS = ['127.0.0.1', 'localhost']
ROOT_URLCONF = 'agrokodit.urls'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
INSTALLED_APPS = [
    'django.contrib.admin', 'django.contrib.auth', 'django.contrib.contenttypes',
    'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles',
    'administracion',
]
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
DATABASE_ROUTERS = []
# Solo para SQLite desechable: crear los modelos actuales sin ejecutar migraciones Djongo.
MIGRATION_MODULES = {'administracion': None}
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [BASE_DIR / 'herramientas/locales/plantillas_demo'],
    'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.request',
        'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages',
    ]},
}]
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 10}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
LANGUAGE_CODE = 'es'
TIME_ZONE = 'America/Santiago'
USE_I18N = True
USE_L10N = True
USE_TZ = True
STATIC_URL = '/static/'
LOGIN_REDIRECT_URL = 'inicio'
LOGOUT_REDIRECT_URL = 'login'
# Los puertos no separan cookies: usar nombres exclusivos y una ventana privada dedicada.
SESSION_COOKIE_NAME = 'agrokodit_demo_session'
CSRF_COOKIE_NAME = 'agrokodit_demo_csrf'
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_AGE = 86400
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
                      'LOCATION': 'agrokodit-demostracion-registro'}}

INVITACIONES_ACTIVAS = True
AUTORREGISTRO_ACTIVO = True
PRIVACIDAD_RESPONSABLE = 'Mi Empresa (Demostración)'
PRIVACIDAD_CONTACTO = 'privacidad@example.invalid'
# Revisión exclusivamente académica del aviso ficticio; no declara cumplimiento legal.
PRIVACIDAD_POLITICA_REVISADA = True
COSECHA_REPORTES_ACTIVOS = False
COSECHA_TRAZABILIDAD_ACTIVA = False
COSECHA_INTERVALO_SEGUNDOS = 60
