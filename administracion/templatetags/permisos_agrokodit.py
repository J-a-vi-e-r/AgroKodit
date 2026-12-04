"""Reutiliza solo el ámbito HTTP de lectura; sin petición no conserva resultados."""
from django import template
from administracion.permisos import es_administrador_lectura

register = template.Library()


@register.simple_tag(takes_context=True)
def rol_administrador(context):
    usuario = context.get('user')
    return bool(usuario and es_administrador_lectura(usuario))
