import os

from django.core.exceptions import ImproperlyConfigured


def configurar(prefijo):
    def _activar(nombre, *, requiere=True):
        clave = prefijo + nombre
        valor = os.environ.get(clave, "0")
        if valor not in ("0", "1"):
            raise ImproperlyConfigured(f"{clave} solo admite 0 o 1.")
        if valor == "1" and not requiere:
            raise ImproperlyConfigured(f"Faltan requisitos para {clave}.")
        return valor == "1"

    # El calendario forma parte de Estadísticas y del PDF personal.
    ASISTENCIA_ACTIVA = _activar("ASISTENCIA")
    ESTADISTICAS_ACTIVAS = _activar("ESTADISTICAS", requiere=ASISTENCIA_ACTIVA)
    COSECHA_TRAZABILIDAD_ACTIVA = _activar("TRAZABILIDAD")
    COSECHA_REPORTES_ACTIVOS = _activar("REPORTES", requiere=COSECHA_TRAZABILIDAD_ACTIVA)
    REPORTES_PDF_ACTIVOS = _activar("PDF", requiere=COSECHA_REPORTES_ACTIVOS and ASISTENCIA_ACTIVA)
    PANEL_REPORTES_ACTIVO = _activar("PANEL_REPORTES", requiere=REPORTES_PDF_ACTIVOS)
    OBSERVACIONES_ACTIVAS = _activar("OBSERVACIONES")
    ACTIVIDAD_ADMIN_ACTIVA = _activar("ACTIVIDAD")
    INVITACIONES_ACTIVAS = _activar("INVITACIONES")
    PRIVACIDAD_RESPONSABLE = os.environ.get(prefijo + "RESPONSABLE", "").strip()
    PRIVACIDAD_CONTACTO = os.environ.get(prefijo + "CONTACTO", "").strip()
    PRIVACIDAD_POLITICA_REVISADA = _activar(
        "POLITICA_REVISADA", requiere=PRIVACIDAD_RESPONSABLE and PRIVACIDAD_CONTACTO
    )
    AUTORREGISTRO_ACTIVO = _activar(
        "AUTORREGISTRO", requiere=INVITACIONES_ACTIVAS and PRIVACIDAD_POLITICA_REVISADA
    )
    DEMOSTRACION_ACADEMICA = True
    COSECHA_INTERVALO_SEGUNDOS = 60
    return {nombre: valor for nombre, valor in locals().items() if nombre.isupper()}
