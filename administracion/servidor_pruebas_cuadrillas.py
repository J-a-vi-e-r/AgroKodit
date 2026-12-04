"""Servidor de pruebas con la configuración real de Django y SQLite desechable.

Ejecutar como módulo. Sustituye las credenciales antes de importar settings;
ninguna operación de este proceso puede conectar con MongoDB Atlas.
"""
import os
import socket
import sys
from types import ModuleType
from unittest.mock import patch


def main():
    if 'agrokodit.settings' in sys.modules or 'agrokodit.datos' in sys.modules:
        raise RuntimeError('Inicia un proceso nuevo, sin configuración previa.')
    datos_ficticios = ModuleType('agrokodit.datos')
    datos_ficticios.MONGO_USER = 'no-utilizar'
    datos_ficticios.MONGO_PASS = 'no-utilizar'
    datos_ficticios.MONGO_CLUSTER = 'atlas-bloqueado.invalid'
    resolver = socket.getaddrinfo
    conectar = socket.socket.connect

    def resolver_local(host, *args, **kwargs):
        if host not in ('localhost', '127.0.0.1', '::1', None):
            raise AssertionError('Solo se permite red local en este ensayo.')
        return resolver(host, *args, **kwargs)

    def conectar_local(conexion, destino):
        if not isinstance(destino, tuple) or destino[0] not in ('127.0.0.1', '::1'):
            raise AssertionError('Conexión externa bloqueada en este ensayo.')
        return conectar(conexion, destino)

    with (patch.dict(sys.modules, {'agrokodit.datos': datos_ficticios}),
          patch('socket.getaddrinfo', side_effect=resolver_local),
          patch('socket.socket.connect', new=conectar_local),
          patch('pymongo.MongoClient', side_effect=AssertionError('MongoDB bloqueado'))):
        os.environ['DJANGO_SETTINGS_MODULE'] = 'agrokodit.settings'
        from django.conf import settings
        # Conservar middleware, rutas, plantillas y estáticos reales. Solo aislar la BD.
        settings.DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
        settings.MIGRATION_MODULES = {'administracion': None}
        settings.ALLOWED_HOSTS = ['127.0.0.1', 'localhost', 'testserver']
        settings.DEBUG = True
        settings.COSECHA_TRAZABILIDAD_ACTIVA = False
        import django
        django.setup()
        from django.core.management import call_command
        from django.contrib.auth.models import User
        from administracion.models import (Predio, Huerto, Cuartel, Trabajador, Cuadrilla,
                                           MiembroCuadrilla, AsignacionJefeCuadrilla)
        from administracion.services import registrar_cosecha
        from administracion.servicios_cuadrillas import registrar_bin
        import uuid

        assert sys.modules['agrokodit.datos'] is datos_ficticios
        assert settings.DATABASES['default']['NAME'] == ':memory:'
        call_command('migrate', run_syncdb=True, verbosity=0)

        def cuenta(rut, cargo, nombre='', admin=False):
            usuario = User.objects.create_user(username=rut, password='AgroKODIT-demo-2026!',
                                              first_name=nombre, is_staff=admin)
            perfil = Trabajador.objects.create(rut=rut, usuario=usuario, cargo=cargo)
            return usuario, perfil

        cuenta('88888888-8', 'Administrador', admin=True)
        from administracion.tests.apoyo_administrador import administrador_ficticio
        administrador_ficticio(User.objects.get(username='88888888-8'))
        plan, _ = cuenta('11111111-1', 'Planillera/o')
        jefe, _ = cuenta('12121212-9', 'Jefe/a de Cuadrilla', 'Jefe ficticio')
        otro, _ = cuenta('13131313-6', 'Jefe/a de Cuadrilla', 'Otro jefe ficticio')
        predio = Predio.objects.create(nombre='Predio ficticio aislado', ubicacion='Solo prueba')
        for unidad, nombre, sector, rut in (
            ('BIN', 'Cuadrilla de demostración', 'Cuartel de cuadrilla', '66666666-6'),
            ('CAPACHO', 'Individual por capachos', 'Cuartel de demostración', '22222222-2'),
            ('CAJA', 'Individual por cajas', 'Cuartel CAJA', '44444444-4'),
            ('KG', None, 'Cuartel KG', '33333333-3'),
        ):
            huerto = Huerto.objects.create(nombre='Huerto ficticio ' + unidad, predio=predio,
                                           tipo_unidad=unidad, tarifa_pago=500)
            cuartel = Cuartel.objects.create(nombre=sector, huerto=huerto, hectareas=1)
            _, trabajador = cuenta(rut, 'Temporero/a', 'Trabajador ficticio ' + unidad)
            trabajador.cuartel_asignado = cuartel
            trabajador.save()
            if nombre:
                grupo = Cuadrilla.objects.create(nombre=nombre, cuartel=cuartel, planillera=plan,
                    modalidad_pago='COLECTIVO_BIN' if unidad == 'BIN' else 'INDIVIDUAL')
                MiembroCuadrilla.objects.create(cuadrilla=grupo, trabajador=trabajador)
                AsignacionJefeCuadrilla.objects.create(cuadrilla=grupo, jefe=otro if unidad == 'CAJA' else jefe)
                registrar_cosecha(usuario=plan, trabajador_rut=trabajador.pk, cantidad=1, entrega_uuid=uuid.uuid4())
                registrar_bin(usuario=plan, cuadrilla_id=grupo.pk, entrega_uuid=uuid.uuid4())
        print('Django real: agrokodit.settings, rutas y middleware originales; SQLite en memoria; Atlas bloqueado.', flush=True)
        call_command('runserver', '127.0.0.1:8001', use_reloader=False, use_threading=False)


if __name__ == '__main__':
    main()
