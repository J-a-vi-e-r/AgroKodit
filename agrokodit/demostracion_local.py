"""Presentación de pruebas para runserver; no cambia la base ni habilita registros."""
from copy import deepcopy
from pathlib import Path
import re

from django.core.exceptions import ImproperlyConfigured


def configurar(base_dir, plantillas, argumentos, debug):
    # Una variable heredada no debe habilitar este modo en WSGI, ASGI u otros comandos.
    valido = (debug is True and len(argumentos) >= 2
              and Path(argumentos[0]).name.casefold() == 'manage.py'
              and argumentos[1] == 'runserver')
    direcciones = []
    for argumento in argumentos[2:]:
        if argumento in ('--noreload', '--nothreading'):
            continue
        coincidencia = re.fullmatch(r'(?:(?:127\.0\.0\.1|localhost):)?([0-9]{1,5})', argumento)
        if not coincidencia or not 1 <= int(coincidencia.group(1)) <= 65535:
            valido = False
        direcciones.append(argumento)
    if not valido or len(direcciones) > 1:
        raise ImproperlyConfigured(
            'AGROKODIT_DEMOSTRACION_LOCAL solo admite manage.py runserver en localhost '
            'con DEBUG=True. Retira la variable para utilizar otro servidor o comando.')
    locales = deepcopy(plantillas)
    if len(locales) != 1 or locales[0].get('BACKEND') != 'django.template.backends.django.DjangoTemplates':
        raise ImproperlyConfigured('La configuración de plantillas requiere revisión antes de la demostración.')
    locales[0]['DIRS'] = [Path(base_dir) / 'herramientas/locales/plantillas_demo', *locales[0].get('DIRS', [])]
    procesadores = locales[0].setdefault('OPTIONS', {}).setdefault('context_processors', [])
    procesadores.append('agrokodit.demostracion_local.contexto')
    return ['127.0.0.1', 'localhost'], locales


def contexto(request):
    from django.conf import settings
    return {'entorno_demostracion_local': getattr(settings, 'DEMOSTRACION_LOCAL', False) is True}
