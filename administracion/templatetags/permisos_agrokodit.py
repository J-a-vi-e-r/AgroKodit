"""Reutiliza solo el ámbito HTTP de lectura; sin petición no conserva resultados."""
from django import template
from django.conf import settings
from administracion.permisos import es_administrador_lectura

register = template.Library()


@register.simple_tag(takes_context=True)
def rol_administrador(context):
    from administracion.actividad import activa
    from administracion.documentos import panel_activo
    context['mostrar_estadisticas'] = getattr(settings, 'ESTADISTICAS_ACTIVAS', True)
    context['mostrar_asistencia'] = getattr(settings, 'ASISTENCIA_ACTIVA', True)
    context['mostrar_reportes'] = panel_activo()
    context['mostrar_actividad'] = activa()
    usuario = context.get('user')
    return bool(usuario and es_administrador_lectura(usuario))
