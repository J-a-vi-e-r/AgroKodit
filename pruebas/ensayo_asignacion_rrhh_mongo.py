"""Ensayo desechable en MongoDB localhost. Nunca acepta URI, base o puerto externos.

Ejecutar con .venv, --ejecutar y --mongod apuntando al portable local ya disponible.
No importa settings habituales, no ejecuta migraciones y no limpia bases existentes.
"""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
import importlib.abc
from importlib.metadata import version
import json
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))


def exigir(condicion, mensaje):
    if not condicion:
        raise RuntimeError(mensaje)


class SinConfiguracionReal(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in ('agrokodit.settings', 'agrokodit.datos', 'agrokodit.settings_pruebas',
                        'agrokodit.settings_ensayo', 'agrokodit.settings_demostracion'):
            raise RuntimeError('Configuración ajena al ensayo bloqueada.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ejecutar', action='store_true')
    parser.add_argument('--mongod', type=Path, required=True)
    modos = parser.add_mutually_exclusive_group()
    modos.add_argument('--creaciones', action='store_true', help='Ensayar creaciones con la misma instancia protegida.')
    modos.add_argument('--tarifas', action='store_true', help='Ensayar solo la candidata de catálogo automático, sin cambiar la aplicación.')
    args = parser.parse_args()
    exigir(args.ejecutar, 'Falta --ejecutar; no se inició ninguna conexión.')
    exigir(Path(sys.executable).resolve() == RAIZ / '.venv/Scripts/python.exe', 'Usar exclusivamente .venv.')
    exigir(version('Django') == '3.1.12' and version('djongo') == '1.3.7', 'Versiones distintas del proyecto.')
    binario = args.mongod.resolve()
    exigir(binario.is_file() and binario.name == 'mongod.exe', 'Falta el portable MongoDB local.')
    dato_version = subprocess.run([str(binario), '--version'], capture_output=True, timeout=15,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
    exigir(dato_version.returncode == 0 and b'8.0.38' in dato_version.stdout, 'El ensayo requiere MongoDB 8.0.38.')
    carpeta = Path(tempfile.mkdtemp(prefix='agrokodit-asignacion-rrhh-'))
    datos = carpeta / 'datos'
    datos.mkdir()
    base_nombre = 'agrokodit_asignacion_' + secrets.token_hex(8)
    replica = 'asignacion_' + secrets.token_hex(6)
    with socket.socket() as reserva:
        reserva.bind(('127.0.0.1', 0))
        puerto = reserva.getsockname()[1]
    proceso = subprocess.Popen([str(binario), '--dbpath', str(datos), '--bind_ip', '127.0.0.1',
        '--port', str(puerto), '--replSet', replica, '--oplogSize', '64', '--wiredTigerCacheSizeGB', '0.25',
        '--setParameter', 'diagnosticDataCollectionEnabled=false', '--logpath', str(carpeta / 'mongod.log')],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW)
    cliente = None
    try:
        from pymongo import MongoClient
        from pymongo.errors import ConnectionFailure
        cliente = MongoClient('127.0.0.1', puerto, directConnection=True, connect=False,
            serverSelectionTimeoutMS=1000, connectTimeoutMS=1000, socketTimeoutMS=10000)
        plazo = time.monotonic() + 40
        while True:
            exigir(proceso.poll() is None, 'La instancia nueva no arrancó; revisar su log local.')
            try:
                cliente.admin.command('ping')
                break
            except ConnectionFailure:
                exigir(time.monotonic() < plazo, 'MongoDB local no responde.')
                time.sleep(.2)

        def proteger(listar=True):
            exigir(proceso.poll() is None, 'La instancia propia terminó.')
            estado = cliente.admin.command('serverStatus')
            opciones = cliente.admin.command('getCmdLineOpts')['parsed']
            exigir(estado['pid'] == proceso.pid, 'No es el proceso propio.')
            exigir(Path(opciones['storage']['dbPath']).resolve() == datos, 'Carpeta ajena.')
            exigir(opciones['net']['bindIp'] == '127.0.0.1' and opciones['net']['port'] == puerto,
                   'Destino externo bloqueado.')
            exigir(cliente.address == ('127.0.0.1', puerto), 'Cliente en otro destino.')
            if listar:
                exigir(not (set(cliente.list_database_names()) - {'admin', 'local', 'config', base_nombre}),
                       'La instancia contiene otra base; detenerse.')

        # Antes de inicializar el replica set MongoDB aún no admite listDatabases.
        # La carpeta recién creada y el PID propio sí permiten comprobar aislamiento.
        proteger(listar=False)
        cliente.admin.command('replSetInitiate', {'_id': replica, 'members': [{'_id': 0, 'host': '127.0.0.1:' + str(puerto)}]})
        while True:
            saludo = cliente.admin.command('hello')
            if saludo.get('isWritablePrimary'):
                exigir(saludo['setName'] == replica and saludo['hosts'] == ['127.0.0.1:' + str(puerto)], 'Topología ajena.')
                break
            exigir(time.monotonic() < plazo, 'El primario no está disponible.')
            time.sleep(.2)
        proteger()
        exigir(base_nombre not in cliente.list_database_names(), 'La base ya existía.')
        print('AISLAMIENTO OK: MongoDB propio 8.0.38 en localhost; base nueva ficticia.', flush=True)
        sys.meta_path.insert(0, SinConfiguracionReal())
        asyncio.set_event_loop(asyncio.new_event_loop())
        original = socket.socket.connect
        original_ex = socket.socket.connect_ex
        resolver = socket.getaddrinfo

        def conectar(sock, direccion):
            exigir(direccion == ('127.0.0.1', puerto), 'Conexión fuera del MongoDB desechable bloqueada.')
            return original(sock, direccion)

        def conectar_ex(sock, direccion):
            exigir(direccion == ('127.0.0.1', puerto), 'Conexión externa bloqueada.')
            return original_ex(sock, direccion)

        def resolver_local(host, port, *a, **kw):
            exigir(host == '127.0.0.1' and int(port) == puerto, 'Resolución externa bloqueada.')
            return resolver(host, port, *a, **kw)

        with patch('socket.socket.connect', conectar), patch('socket.socket.connect_ex', conectar_ex), patch('socket.getaddrinfo', resolver_local):
            from django.conf import settings
            exigir(not settings.configured, 'Django ya estaba configurado.')
            settings.configure(SECRET_KEY=secrets.token_urlsafe(40), USE_TZ=True, TIME_ZONE='America/Santiago',
                DEFAULT_AUTO_FIELD='django.db.models.BigAutoField',
                INSTALLED_APPS=['django.contrib.auth', 'django.contrib.contenttypes', 'administracion'],
                DATABASES={'default': {'ENGINE': 'djongo', 'NAME': base_nombre, 'ENFORCE_SCHEMA': False,
                    'CLIENT': {'host': '127.0.0.1', 'port': puerto, 'directConnection': True, 'retryWrites': False,
                               'serverSelectionTimeoutMS': 3000, 'socketTimeoutMS': 10000}}})
            import django
            django.setup()
            from django.db import connection, connections
            from django.contrib.auth.models import User
            from django.core.exceptions import ValidationError
            from administracion.models import (Predio, Huerto, Cuartel, Trabajador, Cuadrilla, MiembroCuadrilla,
                                                Tarifa, RegistroCosecha, TrazabilidadCosecha)
            from administracion import asignaciones_personal as servicio
            connection.ensure_connection()
            exigir(connection.vendor == 'djongo' and connection.connection.name == base_nombre
                   and connection.client_connection.address == ('127.0.0.1', puerto), 'Backend no aislado.')
            base = cliente[base_nombre]
            proteger()
            # Solo estructura inicial de esta base nueva. No hay historial de migraciones ficticio.
            modelos = (User, Predio, Huerto, Cuartel, Trabajador, Cuadrilla, MiembroCuadrilla,
                       Tarifa, RegistroCosecha, TrazabilidadCosecha)
            if args.creaciones:
                from django.apps import apps
                modelos = (User, *apps.get_app_config('administracion').get_models())
            for modelo in modelos:
                tabla = modelo._meta.db_table
                base.create_collection(tabla)
                meta = {'name': tabla, 'fields': {f.column: {'type_code': f.db_type(connection)}
                                                for f in modelo._meta.concrete_fields}}
                if modelo._meta.auto_field:
                    meta['auto'] = {'field_names': [modelo._meta.auto_field.column], 'seq': 0}
                base['__schema__'].insert_one(meta)
                for f in modelo._meta.concrete_fields:
                    if f.primary_key or f.unique:
                        base[tabla].create_index([(f.column, 1)], unique=True)
                    elif f.db_index:
                        base[tabla].create_index([(f.column, 1)])
            rrhh = User.objects.create_user(username='rrhh-ficticio')
            Trabajador.objects.create(rut='66000001-1', usuario=rrhh, cargo='Recursos Humanos')
            plan = User.objects.create_user(username='planillera-ficticia')
            Trabajador.objects.create(rut='66000002-2', usuario=plan, cargo='Planillera/o')
            predio = Predio.objects.create(nombre='Predio ficticio', ubicacion='Solo ensayo')
            huerto = Huerto.objects.create(nombre='Huerto ficticio', predio=predio, tipo_unidad='BIN', tarifa_pago=12000)
            cuartel = Cuartel.objects.create(nombre='Cuartel ficticio', huerto=huerto, hectareas=1)
            grupo = Cuadrilla.objects.create(nombre='Cuadrilla ficticia', cuartel=cuartel, planillera=plan)
            segundo = Cuadrilla.objects.create(nombre='Otra cuadrilla ficticia', cuartel=cuartel, planillera=plan,
                                               modalidad_pago='INDIVIDUAL')
            tarifa = Tarifa.objects.create(nombre='Tarifa histórica ficticia', precio=12000, tipo_unidad='bin')

            def pendiente(n):
                cuenta = User.objects.create_user(username='temporal-' + str(n))
                return Trabajador.objects.create(rut=str(67000000 + n) + '-1', usuario=cuenta)

            persona = pendiente(1)
            cosecha = RegistroCosecha.objects.create(trabajador=persona, cuartel=cuartel, tarifa=tarifa,
                cantidad=1, unidad_aplicada='BIN', tarifa_aplicada=12000)
            from django.utils import timezone
            TrazabilidadCosecha.objects.create(entrega_uuid=cosecha.entrega_uuid, recibida_en=timezone.now(),
                planillera_identificador=plan.pk, ubicacion_historica='{"origen":"ficticio"}')
            conservados = {m._meta.db_table: list(base[m._meta.db_table].find())
                           for m in (Predio, Huerto, Cuartel, Cuadrilla, Tarifa, RegistroCosecha, TrazabilidadCosecha)}
            indices = {t: list(base[t].list_indexes()) for t in base.list_collection_names()}
            metadatos = list(base['__schema__'].find())
            if args.tarifas:
                from pruebas.comprobar_tarifas_mongo import comprobar
                resultado = comprobar(base, plan, cuartel)
                (carpeta / 'resultado_tarifas.json').write_text(json.dumps(resultado, indent=2), encoding='utf-8')
                proteger()
                connections.close_all()
                print('CORRECTO: candidata de tarifas ensayada solo en MongoDB desechable. Resultado: ' + str(carpeta / 'resultado_tarifas.json'), flush=True)
                return
            if args.creaciones:
                from pruebas.comprobar_creaciones_mongo import comprobar
                resultado = comprobar(base, rrhh, plan, grupo, cuartel)
                (carpeta / 'resultado_creaciones.json').write_text(json.dumps(resultado, indent=2), encoding='utf-8')
                proteger()
                connections.close_all()
                print('CORRECTO: ensayo de creaciones terminado; consultar límites en resultado_creaciones.json.', flush=True)
                return

            def asignar(persona, grupo=grupo):
                return servicio.asignar_pendiente(usuario=rrhh, rut=persona.pk,
                    datos={'cuadrilla': str(grupo.pk), 'confirmar': 'on'})

            def verificar(persona, grupo=grupo):
                persona.refresh_from_db()
                exigir(persona.cuartel_asignado_id == grupo.cuartel_id, 'Cuartel incoherente.')
                exigir(MiembroCuadrilla.objects.get(pk=persona.pk).cuadrilla_id == grupo.pk, 'Relación incoherente.')
                exigir(not persona.usuario.is_staff and not persona.usuario.is_superuser, 'Privilegios cambiados.')

            asignar(persona)
            verificar(persona)
            try:
                asignar(persona)
                raise AssertionError('Se aceptó una asignación repetida.')
            except ValidationError:
                pass
            fallo = pendiente(2)
            with patch.object(servicio, '_crear_miembro_mongo', side_effect=RuntimeError('Fallo ficticio entre escrituras')):
                try:
                    asignar(fallo)
                    raise AssertionError('No se propagó el fallo controlado.')
                except RuntimeError as error:
                    exigir(str(error) == 'Fallo ficticio entre escrituras', 'Error distinto del fallo controlado.')
            fallo.refresh_from_db()
            exigir(fallo.cuartel_asignado_id is None and not MiembroCuadrilla.objects.filter(pk=fallo.pk).exists(),
                   'La transacción dejó una asignación parcial.')
            asignar(fallo)
            verificar(fallo)

            simultaneo = pendiente(3)
            from threading import Barrier
            barrera = Barrier(2)

            def intentar(grupo):
                try:
                    barrera.wait(timeout=10)
                    asignar(simultaneo, grupo)
                    return 'correcto'
                except ValidationError:
                    return 'rechazado'
                finally:
                    connections.close_all()

            with ThreadPoolExecutor(max_workers=2) as ejecutor:
                resultados = list(ejecutor.map(intentar, (grupo, segundo)))
            exigir(sorted(resultados) == ['correcto', 'rechazado'], 'No hubo un único ganador concurrente.')
            exigir(MiembroCuadrilla.objects.filter(pk=simultaneo.pk).count() == 1, 'Integrante duplicado.')
            verificar(simultaneo, Cuadrilla.objects.get(pk=MiembroCuadrilla.objects.get(pk=simultaneo.pk).cuadrilla_id))
            for tabla, anteriores in conservados.items():
                exigir(list(base[tabla].find()) == anteriores, 'Cambió historial o estructura anterior.')
            for tabla, anteriores in indices.items():
                exigir(list(base[tabla].list_indexes()) == anteriores, 'Cambió un índice después de preparar la fixture.')
            # Los contadores de las altas ficticias avanzan; asignar no los altera.
            actuales = {d['name']: d for d in base['__schema__'].find()}
            for anterior in metadatos:
                actual = actuales[anterior['name']]
                exigir(actual['fields'] == anterior['fields'], 'Se alteraron metadatos.')
            exigir('django_migrations' not in base.list_collection_names(), 'Se inventó un historial de migraciones.')
            proteger()
            resultado = {'resultado': 'CORRECTO', 'mongo': '8.0.38', 'django': version('Django'),
                         'djongo': version('djongo'), 'asignacion': True, 'doble_envio': True,
                         'rollback_y_reintento': True, 'concurrencia': resultados, 'historial_e_indices': True}
            (carpeta / 'resultado.json').write_text(json.dumps(resultado, indent=2), encoding='utf-8')
            connections.close_all()
            print('CORRECTO: asignación, doble envío, rollback real, reintento y dos solicitudes concurrentes; historial e índices conservados.', flush=True)
    finally:
        if cliente is not None:
            cliente.close()
        proceso.terminate()
        proceso.wait(timeout=20)
        print('Archivos ficticios conservados en: ' + str(carpeta), flush=True)


if __name__ == '__main__':
    main()
