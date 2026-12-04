"""Fixture visual desechable: pantallas reales, SQLite en memoria y Atlas bloqueado."""
from pathlib import Path
import sys
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))


def main():
    import asyncio
    import socket
    asyncio.set_event_loop(asyncio.new_event_loop())
    from herramientas.locales import previsualizar_planillera
    from django.core.management import call_command
    resolver, conectar = socket.getaddrinfo, socket.socket.connect

    def solo_local(host, *args, **kwargs):
        assert host in ('127.0.0.1', 'localhost', '::1', None), 'DNS externo bloqueado'
        return resolver(host, *args, **kwargs)

    def conexion_local(sock, destino):
        assert destino[0] in ('127.0.0.1', '::1'), 'Red externa bloqueada'
        return conectar(sock, destino)

    def comando(nombre, *args, **kwargs):
        from django.conf import settings
        from django.db import connection
        assert connection.vendor == 'sqlite' and settings.DATABASES['default']['NAME'] == ':memory:'
        assert 'agrokodit.settings' not in sys.modules and 'agrokodit.datos' not in sys.modules
        if nombre == 'migrate':
            # Interceptar la preparación antigua de la vista previa: no ejecutar migraciones.
            from django.apps import apps
            from django.contrib.auth.management import create_permissions
            with connection.schema_editor() as editor:
                for modelo in apps.get_models():
                    editor.create_model(modelo)
            for app in apps.get_app_configs():
                create_permissions(app, verbosity=0, interactive=False)
            return
        assert nombre == 'runserver'
        from django.contrib.auth.models import User
        from administracion.models import (Cuadrilla, MiembroCuadrilla, Trabajador,
                                           AsignacionJefeCuadrilla)
        grupo = Cuadrilla.objects.get(nombre='Cuadrilla de demostración')
        jefe = User.objects.get(username='12121212-9')
        Cuadrilla.objects.create(nombre='Cuadrilla vacía ficticia', cuartel=grupo.cuartel,
                                planillera=grupo.planillera, modalidad_pago='INDIVIDUAL')
        for n in range(22):
            usuario = User.objects.create_user(username='visual-' + str(n),
                        first_name='Integrante ficticio', last_name=f'{n + 3:02}')
            trabajador = Trabajador.objects.create(rut=f'visual-{n}', usuario=usuario,
                        cargo='Temporero/a', cuartel_asignado=grupo.cuartel)
            MiembroCuadrilla.objects.create(cuadrilla=grupo, trabajador=trabajador)
        # Dos cuadrillas diferentes comparten un cuartel: comprobar conteos distintos.
        otra = Cuadrilla.objects.create(nombre='Segundo equipo del mismo sector', cuartel=grupo.cuartel,
                        planillera=grupo.planillera, modalidad_pago='INDIVIDUAL')
        AsignacionJefeCuadrilla.objects.create(cuadrilla=otra, jefe=jefe)
        print('ENSAYO VISUAL: localhost:8012; SQLite en memoria; sin migraciones ni Atlas.', flush=True)
        return call_command('runserver', '127.0.0.1:8012', use_reloader=False, use_threading=False)

    sys.argv = ['previsualizar_planillera.py', '--sesiones', '--jefe-cuadrilla', '--recursos-humanos']
    with patch('django.core.management.call_command', side_effect=comando), \
            patch('socket.getaddrinfo', side_effect=solo_local), \
            patch('socket.socket.connect', new=conexion_local), \
            patch('pymongo.MongoClient', side_effect=AssertionError('Atlas bloqueado')):
        previsualizar_planillera.main()


if __name__ == '__main__':
    main()
