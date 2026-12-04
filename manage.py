#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys


def main():
    """Run administrative tasks."""
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'agrokodit.settings')
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    # Temporal: comprobar el backend del proceso servidor durante 0 -> 60 -> 0.
    if (sys.argv[1:2] == ['runserver']
            and (os.environ.get('RUN_MAIN') == 'true' or '--noreload' in sys.argv)):
        from django.conf import settings
        if settings.DEBUG:
            from django.db import connections
            edad = connections['default'].settings_dict['CONN_MAX_AGE']
            diagnostico = 'encendido' if settings.AGROKODIT_DIAGNOSTICO_TIEMPOS else 'apagado'
            print(f'[Comparacion local] CONN_MAX_AGE={edad}; diagnostico_ampliado={diagnostico}', flush=True)
            if os.environ.get('AGROKODIT_COMPARAR_CONEXIONES') == '1':
                import json
                from datetime import datetime, timezone
                from pathlib import Path
                try:
                    appdata = os.environ.get('LOCALAPPDATA')
                    if not appdata or not Path(appdata).is_absolute():
                        raise OSError()
                    carpeta = (Path(appdata) / 'AgroKODIT/comparacion_conexiones').resolve()
                    raiz = Path(__file__).resolve().parent
                    if carpeta == raiz or raiz in carpeta.parents:
                        raise OSError()
                    carpeta.mkdir(parents=True, exist_ok=True)
                    ahora = datetime.now(timezone.utc)
                    registro = {'pid': os.getpid(), 'fecha_arranque': ahora.isoformat(),
                                'conn_max_age': edad,
                                'diagnostico_ampliado': bool(settings.AGROKODIT_DIAGNOSTICO_TIEMPOS)}
                    archivo = carpeta / f'arranque-{os.getpid()}-{ahora:%Y%m%dT%H%M%S%fZ}.json'
                    with archivo.open('x', encoding='utf-8') as salida:
                        json.dump(registro, salida)
                except (OSError, ValueError):
                    print('No se pudo guardar el estado de comparacion. No continuar sin verificar el proceso.', flush=True)
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()
