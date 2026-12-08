"""0021 y perfil en MongoDB propio de localhost; ninguna configuración real."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import importlib
from pathlib import Path
import sys
from threading import Barrier, local
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from pruebas.ensayo_historial_temporero import SinConfiguracionReal, configurar
from pruebas.ensayo_entrada_wsgi import MongoTemporal, red_local, exigir


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mongod', required=True, type=Path)
    parser.add_argument('--ejecutar', action='store_true')
    args = parser.parse_args()
    exigir(args.ejecutar and args.mongod.is_file(), 'Falta autorización local o binario MongoDB.')
    sys.meta_path.insert(0, SinConfiguracionReal())
    bucle = asyncio.new_event_loop()
    asyncio.set_event_loop(bucle)
    mongo = MongoTemporal(args.mongod.resolve())
    try:
        with red_local({mongo.puerto}):
            mongo.arrancar(inicial=True)
            configurar({'ENGINE': 'djongo', 'NAME': mongo.nombre, 'ENFORCE_SCHEMA': False,
                'CLIENT': {'host': '127.0.0.1', 'port': mongo.puerto, 'directConnection': True,
                    'retryWrites': False, 'serverSelectionTimeoutMS': 3000, 'socketTimeoutMS': 10000}})
            from bson.json_util import dumps
            from django.apps import apps
            from django.conf import settings
            from django.contrib.auth.models import User
            from django.core.exceptions import PermissionDenied
            from django.db import connection, connections
            from django.db.migrations.executor import MigrationExecutor
            from django.db.migrations.recorder import MigrationRecorder
            from django.test import Client
            from pymongo.collection import Collection
            from administracion.models import DatosCuenta, Predio, Huerto, Cuartel, Trabajador, Tarifa, RegistroCosecha
            from administracion import perfil
            mongo.verificar()
            connection.ensure_connection()
            exigir(connection.client_connection.address == ('127.0.0.1', mongo.puerto), 'Backend fuera del ensayo.')
            base = mongo.cliente[mongo.nombre]
            # Estado previo ficticio representativo, sin repetir migraciones antiguas.
            for modelo in apps.get_models(include_auto_created=True):
                if modelo is DatosCuenta:
                    continue
                tabla = modelo._meta.db_table
                base.create_collection(tabla)
                meta = {'name': tabla, 'fields': {f.column: {'type_code': f.db_type(connection)} for f in modelo._meta.concrete_fields}}
                if modelo._meta.auto_field:
                    meta['auto'] = {'field_names': [modelo._meta.auto_field.column], 'seq': 0}
                base['__schema__'].insert_one(meta)
                for campo in modelo._meta.concrete_fields:
                    if campo.primary_key or campo.unique:
                        base[tabla].create_index([(campo.column, 1)], unique=True)
            settings.MIGRATION_MODULES = {}
            recorder = MigrationRecorder(connection)
            recorder.ensure_schema()
            executor = MigrationExecutor(connection)
            for app, nombre in executor.loader.graph.forwards_plan(('administracion', '0020_tarifa_clave_automatica')):
                recorder.record_applied(app, nombre)
            executor = MigrationExecutor(connection)
            plan = executor.migration_plan([('administracion', '0021_datos_cuenta')])
            exigir([(m.name, atras) for m, atras in plan] == [('0021_datos_cuenta', False)], 'El plan incluye otra migración.')

            # Historia ficticia no vacía: 0021 debe conservar importes, referencias y UUID.
            historico = User.objects.create_user(username='historico-ficticio', email='historico@example.invalid')
            predio = Predio.objects.create(nombre='Predio ficticio anterior', ubicacion='Sin datos reales')
            huerto = Huerto.objects.create(nombre='Huerto ficticio anterior', predio=predio, tarifa_pago=150)
            cuartel = Cuartel.objects.create(nombre='Cuartel ficticio anterior', huerto=huerto, hectareas=1)
            trabajador = Trabajador.objects.create(rut='70000000-0', usuario=historico, cuartel_asignado=cuartel)
            tarifa = Tarifa.objects.create(nombre='Tarifa ficticia anterior', precio=150)
            RegistroCosecha.objects.create(trabajador=trabajador, cuartel=cuartel, tarifa=tarifa,
                cantidad=3, tarifa_aplicada=150, unidad_aplicada='KG')

            def huella(nombres):
                return sha256(''.join(nombre + dumps(list(base[nombre].find({})), sort_keys=True)
                    for nombre in sorted(nombres)).encode()).hexdigest()

            anteriores = set(base.list_collection_names()) - {'__schema__', 'django_migrations'}
            firma = huella(anteriores)
            metadatos = list(base['__schema__'].find({}))
            historial_migraciones = list(base['django_migrations'].find({}))
            indices = {n: list(base[n].list_indexes()) for n in anteriores}
            executor.migrate([('administracion', '0021_datos_cuenta')])
            exigir(huella(anteriores) == firma, 'La migración alteró documentos anteriores.')
            for meta in metadatos:
                esperado = dict(meta)
                if meta['name'] == 'django_migrations':
                    # Registrar 0021 incrementa únicamente el contador de esta bitácora.
                    esperado['auto'] = dict(meta['auto'], seq=meta['auto']['seq'] + 1)
                exigir(base['__schema__'].find_one({'_id': meta['_id']}) == esperado,
                       'Cambió un descriptor o contador inesperado: ' + meta['name'])
            exigir(all(base['django_migrations'].find_one({'_id': m['_id']}) == m for m in historial_migraciones), 'Cambió el historial previo.')
            exigir(base['django_migrations'].count_documents({}) == len(historial_migraciones) + 1, 'Más de una migración registrada.')
            exigir(all(list(base[n].list_indexes()) == i for n, i in indices.items()), 'Cambió un índice previo.')
            exigir(set(base.list_collection_names()) - anteriores - {'__schema__', 'django_migrations'} == {DatosCuenta._meta.db_table}, 'Colecciones nuevas inesperadas.')
            exigir(base[DatosCuenta._meta.db_table].count_documents({}) == 0, 'La migración rellenó datos.')
            perfil._estructura_mongo()
            exigir(('administracion', '0021_datos_cuenta') in recorder.applied_migrations(), 'No se registró 0021.')

            def cuenta(nombre):
                return User.objects.create_user(username=nombre, email='antes@example.invalid')
            def datos(numero=1):
                return {'email': 'nuevo' + str(numero) + '@example.invalid', 'telefono': '91234567' + str(numero), 'telefono_emergencia': ''}
            usuario = cuenta('perfil-mongo-ficticio')
            cliente = Client()
            cliente.force_login(usuario)
            antes_get = huella(base.list_collection_names())
            try:
                perfil.consultar(usuario)
            except Exception as error:
                import traceback
                print('Consulta perfil:', type(error).__name__, 'causa:', type(error.__cause__).__name__,
                      'recorrido:', [marco.name for marco in traceback.extract_tb(error.__traceback__)])
                raise RuntimeError('Consulta directa no compatible; sin imprimir contenido de consultas.') from None
            exigir(cliente.get('/mi-perfil/').status_code == 200, 'GET perfil falló.')
            exigir(huella(base.list_collection_names()) == antes_get, 'GET realizó escrituras.')
            exigir(not DatosCuenta.objects.exists(), 'GET inicializó un perfil.')
            perfil.guardar(usuario=usuario, datos=datos())
            perfil.cerrar_aviso(usuario=usuario, version=perfil.VERSION_AVISO)
            acuse = DatosCuenta.objects.get(pk=usuario.pk).aviso_presentado_en
            perfil.guardar(usuario=usuario, datos=datos(2))
            perfil.cerrar_aviso(usuario=usuario, version=perfil.VERSION_AVISO)
            exigir(DatosCuenta.objects.get(pk=usuario.pk).aviso_presentado_en == acuse, 'Acuse repetido no idempotente.')
            exigir(DatosCuenta.objects.get(pk=usuario.pk).telefono == datos(2)['telefono'], 'El aviso borró teléfonos.')

            original = Collection.update_one
            for existente in (False, True):
                falla = cuenta('fallo-perfil-' + str(existente))
                if existente:
                    perfil.guardar(usuario=falla, datos=datos())
                antes = huella([User._meta.db_table, DatosCuenta._meta.db_table])
                def interrumpir(coleccion, filtro, cambio, *a, **kw):
                    if coleccion.name == DatosCuenta._meta.db_table and filtro.get('usuario_id') == falla.pk:
                        exigir(kw.get('session').in_transaction, 'Escritura fuera de sesión.')
                        interno = coleccion.database[User._meta.db_table].find_one({'id': falla.pk}, session=kw['session'])
                        exigir(interno['email'] == datos(2)['email'], 'Fallo no situado tras actualizar la cuenta.')
                        raise RuntimeError('Fallo controlado entre cuenta y contactos')
                    return original(coleccion, filtro, cambio, *a, **kw)
                try:
                    with patch.object(Collection, 'update_one', interrumpir):
                        perfil.guardar(usuario=falla, datos=datos(2))
                except RuntimeError as error:
                    exigir(str(error).startswith('Fallo controlado'), 'Error distinto del inyectado.')
                else:
                    raise RuntimeError('La inyección no se ejecutó.')
                exigir(huella([User._meta.db_table, DatosCuenta._meta.db_table]) == antes, 'Rollback real incompleto.')
                perfil.guardar(usuario=falla, datos=datos(2))

            def simultaneas(usuario, acciones):
                barrera, estado = Barrier(2), local()
                buscar = Collection.find_one
                def sincronizar(coleccion, filtro, *a, **kw):
                    resultado = buscar(coleccion, filtro, *a, **kw)
                    if (coleccion.name == User._meta.db_table and filtro == {'id': usuario.pk, 'is_active': True}
                            and not getattr(estado, 'esperado', False)):
                        estado.esperado = True
                        barrera.wait(timeout=15)
                    return resultado
                def ejecutar(accion):
                    accion()
                with patch.object(Collection, 'find_one', sincronizar), ThreadPoolExecutor(max_workers=2) as pool:
                    futuros = [pool.submit(ejecutar, accion) for accion in acciones]
                    for futuro in futuros:
                        futuro.result(timeout=40)
                exigir(DatosCuenta.objects.filter(pk=usuario.pk).count() == 1, 'Perfil duplicado.')
            concurrente = cuenta('contactos-simultaneos')
            simultaneas(concurrente, [lambda n=n: perfil.guardar(usuario=concurrente, datos=datos(n)) for n in (1, 2)])
            concurrente.refresh_from_db()
            telefono = DatosCuenta.objects.get(pk=concurrente.pk).telefono
            exigir((concurrente.email, telefono) in [(datos(n)['email'], datos(n)['telefono']) for n in (1, 2)], 'Se mezclaron guardados.')
            cierre = cuenta('perfil-y-aviso-simultaneos')
            simultaneas(cierre, [lambda: perfil.guardar(usuario=cierre, datos=datos()),
                lambda: perfil.cerrar_aviso(usuario=cierre, version=perfil.VERSION_AVISO)])
            resultado = DatosCuenta.objects.get(pk=cierre.pk)
            exigir(resultado.telefono == datos()['telefono'] and resultado.version_aviso_presentado == perfil.VERSION_AVISO,
                   'La concurrencia perdió contactos o acuse.')
            inactivo = cuenta('inactivo-ficticio')
            User.objects.filter(pk=inactivo.pk).update(is_active=False)
            try:
                perfil.guardar(usuario=inactivo, datos=datos())
            except PermissionDenied:
                pass
            else:
                raise RuntimeError('Se autorizó una cuenta inactiva.')
            exigir(not DatosCuenta.objects.filter(pk=inactivo.pk).exists(), 'Cuenta inactiva dejó datos.')
            print('MONGO PERFIL CORRECTO: solo 0021, índices/metadatos previos intactos, GET sin escrituras, rollback real y concurrencia sin duplicados.')
    finally:
        from django.conf import settings
        if settings.configured:
            from django.db import connections
            connections.close_all()
        mongo.cerrar()
        bucle.close()
        asyncio.set_event_loop(None)


if __name__ == '__main__':
    main()
