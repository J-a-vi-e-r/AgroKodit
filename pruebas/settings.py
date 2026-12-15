import secrets
from agrokodit.settings_local import *

DATABASES["default"]["TEST"] = {"NAME": "test_agro_" + secrets.token_hex(10)}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
COSECHA_REPORTES_ACTIVOS = REPORTES_PDF_ACTIVOS = OBSERVACIONES_ACTIVAS = True
COSECHA_TRAZABILIDAD_ACTIVA = ASISTENCIA_ACTIVA = ESTADISTICAS_ACTIVAS = True
COSECHA_INTERVALO_SEGUNDOS = 0
# La suite define explícitamente las excepciones para cada rol.
PANEL_REPORTES_ACTIVO = ACTIVIDAD_ADMIN_ACTIVA = False
INVITACIONES_ACTIVAS = AUTORREGISTRO_ACTIVO = False
