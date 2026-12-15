"""Formato chileno para la interfaz, conservando el valor numérico original."""
from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


def numero_chileno(valor):
    try:
        numero = Decimal(str(valor))
        if not numero.is_finite():
            return None
        entero, _, fraccion = format(numero, ',f').partition('.')
        fraccion = fraccion.rstrip('0')
        return entero.replace(',', '.') + (',' + fraccion if fraccion else '')
    except (InvalidOperation, ValueError, TypeError):
        return None


@register.filter
def moneda_cl(valor):
    numero = numero_chileno(valor)
    return '$' + numero if numero is not None else 'Por confirmar'


@register.filter
def cantidad_cl(valor):
    return numero_chileno(valor) or '—'


@register.filter
def unidad_cosecha(unidad, cantidad):
    unidades = {'CAPACHO': ('capacho', 'capachos'), 'BIN': ('bin', 'bines'),
                'CAJA': ('caja', 'cajas'), 'KG': ('kilo', 'kilos')}
    try:
        singular = Decimal(str(cantidad)) == 1
    except (InvalidOperation, ValueError, TypeError):
        singular = False
    return unidades.get(unidad, ('unidad histórica desconocida', 'unidades históricas desconocidas'))[0 if singular else 1]
