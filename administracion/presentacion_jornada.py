"""Proyecciones de lectura. Nunca cambian el orden ni los campos firmados."""
import json

from django.utils import timezone
from django.utils.dateparse import parse_datetime


def cronologia(filas, campo):
    def clave(fila):
        valor = fila.get(campo)
        if isinstance(valor, str):
            valor = parse_datetime(valor)
        conocido = valor is not None and timezone.is_aware(valor)
        return (not conocido, valor.timestamp() if conocido else 0, str(fila.get('uuid', '')))
    return sorted(filas, key=clave)


def ubicacion(datos):
    if isinstance(datos, str):
        try:
            datos = json.loads(datos)
        except ValueError:
            return ()
    if not isinstance(datos, dict):
        return ()
    nombres = tuple(str(datos.get(k) or '').strip() for k in ('predio', 'huerto', 'cuartel'))
    return nombres if any(nombres) else ()


def descripcion(lugares, cierre=None):
    conocidos = lugares - {()}
    partes = []
    if len(conocidos) > 1:
        partes.append(f'Varias ubicaciones de captura ({len(conocidos)})')
    elif conocidos:
        partes.append('Captura · ' + ' / '.join(filter(None, next(iter(conocidos)))))
    if () in lugares and (conocidos or cierre):
        partes.append('Captura parcial: hay operaciones sin ubicación acreditada')
    if any(not all(l) for l in conocidos):
        partes.append('Ubicación parcial: falta predio, huerto o cuartel')
    final = ubicacion(cierre)
    if final and conocidos == {final} and all(final):
        partes.append('Al cierre coincide con la captura registrada')
    elif final:
        partes.append('Al cierre · ' + ' / '.join(filter(None, final)))
        if not all(final):
            partes.append('Cierre parcial')
    return ' · '.join(partes) or 'Sin ubicación histórica'
