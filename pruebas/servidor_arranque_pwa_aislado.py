"""Mismos settings web y WSGI del ensayo; sustituir solo Atlas por SQLite ficticio."""
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from pruebas.ensayo_historial_temporero import SinConfiguracionReal
sys.meta_path.insert(0, SinConfiguracionReal())
from django.conf import settings
from herramientas.locales.iniciar_ensayo_offline import configuracion
from herramientas.locales import previsualizar_planillera


def main():
    if os.environ.get('DJANGO_SETTINGS_MODULE'):
        raise RuntimeError('Solo configuración independiente del ensayo.')
    puerto = int(os.environ['AGROKODIT_PUERTO_PRUEBAS'])
    if not 1024 <= puerto <= 65535 or puerto in (8000, 8011):
        raise RuntimeError('Puerto reservado o inválido; no tocar servidores existentes.')
    temporal = tempfile.TemporaryDirectory(prefix='agrokodit-arranque-pwa-')
    configurar_original = settings.configure
    from django.core.management import call_command
    comando_original = call_command
    def configurar(**ignorado):
        cfg = configuracion('ficticio.aislado.mongodb.net', 'ficticio', 'solo-ficticio')
        cfg['DATABASES'] = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
        cfg['MIGRATION_MODULES'] = {'administracion': None}
        configurar_original(**cfg)
    def comando(nombre, *args, **kwargs):
        if nombre != 'runserver':
            return comando_original(nombre, *args, **kwargs)
        from django.db import connection, connections
        from django.core.handlers.wsgi import WSGIHandler
        from django.contrib.staticfiles.handlers import StaticFilesHandler
        from django.core.servers.basehttp import ThreadedWSGIServer, WSGIRequestHandler
        # Archivo temporal ficticio para compartir SQLite entre los hilos WSGI.
        archivo = str(Path(temporal.name) / 'ficticios.sqlite3')
        with sqlite3.connect(archivo) as destino:
            connection.connection.backup(destino)
        connection.settings_dict['NAME'] = archivo
        settings.DATABASES['default']['NAME'] = archivo
        connections.close_all()
        assert not settings.DEBUG and settings.ROOT_URLCONF == 'agrokodit.urls'
        assert 'administracion.sesion_views.RespuestaPrivadaMiddleware' in settings.MIDDLEWARE
        assert 'agrokodit.settings' not in sys.modules and 'agrokodit.datos' not in sys.modules
        with ThreadedWSGIServer(('127.0.0.1', puerto), WSGIRequestHandler, allow_reuse_address=False) as servidor:
            servidor.set_app(StaticFilesHandler(WSGIHandler()))
            print('ENSAYO WSGI PROTEGIDO: SQLite ficticio, DEBUG=False, perfil de navegador independiente.', flush=True)
            servidor.serve_forever()
    try:
        with patch('django.conf.LazySettings.configure', new=lambda self, **kw: configurar(**kw)), \
                patch('django.core.management.call_command', side_effect=comando), \
                patch('pymongo.MongoClient', side_effect=AssertionError('MongoDB/Atlas bloqueado')):
            previsualizar_planillera.main()
    finally:
        temporal.cleanup()


if __name__ == '__main__':
    main()
