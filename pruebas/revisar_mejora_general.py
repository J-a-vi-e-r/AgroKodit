"""Solo configuración aislada; no importa credenciales ni settings habituales."""
import argparse
import asyncio
from contextlib import ExitStack
from pathlib import Path
import sys
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from pruebas.ensayo_historial_temporero import SinConfiguracionReal, configurar


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tests', nargs='*')
    args = parser.parse_args()
    sys.meta_path.insert(0, SinConfiguracionReal())
    bucle = asyncio.new_event_loop()
    asyncio.set_event_loop(bucle)
    try:
        with ExitStack() as barreras:
            barreras.enter_context(patch('socket.socket.connect', side_effect=AssertionError('Sin red')))
            barreras.enter_context(patch('socket.create_connection', side_effect=AssertionError('Sin red')))
            barreras.enter_context(patch('djongo.database.MongoClient', side_effect=AssertionError('Sin MongoDB')))
            configurar({'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'})
            import administracion, agrokodit.urls
            assert Path(administracion.__file__).resolve().parent == RAIZ / 'administracion'
            assert Path(agrokodit.urls.__file__).resolve().parent == RAIZ / 'agrokodit'
            from django.test.runner import DiscoverRunner
            etiquetas = args.tests or ['tests_datos_cuenta', 'tests_mi_perfil', 'tests_aviso_uso_datos']
            if any(not e.startswith('tests_') for e in etiquetas):
                raise RuntimeError('Solo módulos de pruebas explícitos de administracion.')
            return bool(DiscoverRunner(verbosity=1).run_tests(['administracion.tests.' + e for e in etiquetas]))
    finally:
        bucle.close()
        asyncio.set_event_loop(None)


if __name__ == '__main__':
    raise SystemExit(main())
