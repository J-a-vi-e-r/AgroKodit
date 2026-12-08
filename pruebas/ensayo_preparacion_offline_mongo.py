"""Preparación integrada en un mongod propio, temporal y exclusivo de localhost."""
import argparse
import asyncio
from copy import deepcopy
from datetime import datetime
from pathlib import Path
import secrets
import sys
from types import SimpleNamespace
from unittest.mock import patch
import uuid

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from pruebas.ensayo_entrada_wsgi import MongoTemporal, red_local, exigir, EnsayoDetenido
from pruebas.ensayo_historial_temporero import SinConfiguracionReal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mongod', required=True, type=Path)
    parser.add_argument('--ejecutar', action='store_true')
    args = parser.parse_args()
    exigir(args.ejecutar, 'Falta selección explícita del ensayo local.')
    sys.meta_path.insert(0, SinConfiguracionReal())
    bucle = asyncio.new_event_loop()
    asyncio.set_event_loop(bucle)
    mongo = MongoTemporal(args.mongod.resolve())
    try:
        with red_local({mongo.puerto}):
            mongo.arrancar(inicial=True)
            from django.conf import settings
            from herramientas.locales.iniciar_ensayo_offline import configuracion
            cfg = configuracion('ficticio.aislado.mongodb.net', 'ficticio', secrets.token_urlsafe(24))
            cfg['DATABASES']['default']['CLIENT'] = {
                'host': '127.0.0.1', 'port': mongo.puerto, 'directConnection': True,
                'retryWrites': False, 'serverSelectionTimeoutMS': 3000, 'socketTimeoutMS': 10000}
            settings.configure(**cfg)
            import django
            django.setup()
            from django.apps import apps
            from django.db import connection
            from django.contrib.auth import authenticate
            from django.contrib.auth.models import User
            from administracion.models import Tarifa, Cuadrilla, MiembroCuadrilla, JornadaCuadrilla, RegistroCosecha
            from administracion import tarifas_automaticas
            from herramientas.locales import preparar_ensayo_offline as p, revisar_ensayo_offline as r
            import pruebas.tests_revision_offline_ensayo as datos
            datos.revision, datos.backend, datos.tarifas = r, connection, tarifas_automaticas
            caso = datos.RevisionOfflineTests()
            caso.setUp()
            caso.doCleanups()  # No mantener el parche de conexiones simuladas.
            grupo, jornada = uuid.uuid4(), uuid.uuid4()
            caso.poner(Cuadrilla, id=grupo, cuartel_id=1, planillera_id=1)
            caso.poner(MiembroCuadrilla, trabajador_id='99000112-K', cuadrilla_id=grupo)
            caso.poner(JornadaCuadrilla, id=jornada, cuadrilla_id=grupo)
            caso.poner(RegistroCosecha, id=1, trabajador_id='99000112-K', cuartel_id=1,
                       tarifa_id=1, jornada_cuadrilla_id=jornada)
            for numero in range(1, 9):
                fila = caso.poner(Tarifa, id=numero, nombre='Tarifa FICTICIA anterior', precio=500, activa=False)
                fila.pop('clave_automatica')
            for cuenta in caso.base['auth_user'].filas:
                cuenta['password'] = '!'
            connection.ensure_connection()
            base = connection.connection

            def identidad(conexion, host=None, usuario=None):
                mongo.verificar(listar=False)
                exigir(conexion is connection and conexion.connection is base, 'Conexión ajena')
                exigir(base.name == 'agrokodit_ensayo' and conexion.settings_dict['NAME'] == base.name, 'Base ajena')
                exigir(conexion.client_connection.address == ('127.0.0.1', mongo.puerto), 'Cliente ajeno')
                exigir(not (set(mongo.cliente.list_database_names()) - {'local', 'admin', 'config', base.name}), 'Bases ajenas')
                return base

            identidad(connection)
            # Esquema ficticio representativo; ninguna migración ni historial para prepararlo.
            base.create_collection('__schema__')
            base['__schema__'].create_index('name', unique=True)
            base['__schema__'].create_index('auto')
            for modelo in apps.get_models(include_auto_created=True):
                tabla = modelo._meta.db_table
                if tabla in p.WEB:
                    continue
                identidad(connection)
                base.create_collection(tabla)
                campos = {c.column: {'type_code': c.db_type(connection)} for c in modelo._meta.concrete_fields}
                if modelo is Tarifa:
                    campos.pop('clave_automatica')
                    campos['id']['type_code'] = 'int'
                meta = {'name': tabla, 'fields': campos}
                filas = caso.base[tabla].filas if tabla in caso.base else []
                if modelo._meta.auto_field:
                    col = modelo._meta.auto_field.column
                    meta['auto'] = {'field_names': [col], 'seq': max((f[col] for f in filas), default=0)}
                base['__schema__'].insert_one(meta)
                for c in modelo._meta.concrete_fields:
                    if c.primary_key or c.unique:
                        base[tabla].create_index([(c.column, 1)], unique=True)
                if filas:
                    base[tabla].insert_many(deepcopy(filas))

            exigir(len(r.revisar(base, connection)) == 4, 'Estado inicial no equivalente al aportado')
            ruta = mongo.carpeta / 'referencia-preparacion.json'
            claves = [secrets.token_urlsafe(24), secrets.token_urlsafe(24)]
            firmas_anteriores = {n: p.huella(base[n]) for n in base.list_collection_names() if n != '__schema__'}
            modulo = p.import_module('administracion.migrations.0020_tarifa_clave_automatica')
            original = modulo.preparar
            def despues_0020(*a, **kw):
                original(*a, **kw)
                raise RuntimeError('Fallo controlado después de 0020')
            def ejecutar():
                p.preparar_conjunto(connection, 'localhost-desechable', 'ficticio', ruta)
            def fallo(accion):
                try: accion()
                except RuntimeError: return
                raise AssertionError('No se produjo el fallo controlado')
            with patch.object(p.e, 'revisar_conexion', side_effect=identidad), \
                    patch.object(p, 'solicitar_claves', return_value=claves):
                with patch.object(modulo, 'preparar', side_effect=despues_0020):
                    fallo(ejecutar)
                exigir(not set(p.WEB).intersection(base.list_collection_names()), 'Se continuó después del fallo')
                print('OK: fallo tras 0020; tarifas y contador anterior conservados.')
                crear_web = p.crear_web
                def despues_sesion(*a):
                    crear_web(*a)
                    if a[2][0] == 'django_session':
                        raise RuntimeError('Fallo controlado después de Session')
                with patch.object(p, 'crear_web', side_effect=despues_sesion):
                    fallo(ejecutar)
                exigir('django_session' in base.list_collection_names()
                        and 'administracion_datoscuenta' not in base.list_collection_names(), 'Etapa parcial incorrecta')
                print('OK: reanudación y fallo entre estructuras; no se recreó 0020.')
                from pymongo.collection import Collection
                insertar = Collection.insert_one
                def antes_trabajador(coleccion, doc, **kw):
                    if coleccion.name == 'administracion_trabajador' and doc.get('rut') in [c[0] for c in r.CUENTAS_OFFLINE]:
                        raise RuntimeError('Fallo controlado después de crear cuenta')
                    return insertar(coleccion, doc, **kw)
                with patch.object(Collection, 'insert_one', antes_trabajador):
                    fallo(ejecutar)
                from bson import json_util
                ref = json_util.loads(ruta.read_text(encoding='utf-8'))
                exigir(not p.conservar(base, ref), 'El rollback dejó altas parciales')
                exigir(all(p.huella(base[n]) == f for n, f in firmas_anteriores.items()), 'Cambió un documento anterior')
                print('OK: rollback nativo real de ubicación, cuenta y cuatro contadores.')
                altas = p.crear_ficticios
                def despues_commit(*a):
                    altas(*a)
                    raise RuntimeError('Fallo controlado después del commit')
                with patch.object(p, 'crear_ficticios', side_effect=despues_commit):
                    fallo(ejecutar)
                exigir(p.conservar(base, ref), 'El commit no quedó completo')
                print('OK: fallo posterior al commit; altas completas identificables para reintentar.')
                exigir(not r.revisar(base, connection), 'La revisión conjunta final no está lista')
                firmas = {n: p.huella(base[n]) for n in base.list_collection_names()}
                with patch.object(p, 'solicitar_claves', side_effect=AssertionError('No volver a pedir claves')), \
                        patch.object(Collection, 'insert_one', side_effect=AssertionError('No insertar en reintento')), \
                        patch.object(Collection, 'update_one', side_effect=AssertionError('No actualizar en reintento')):
                    ejecutar()
                exigir(all(p.huella(base[n]) == f for n, f in firmas.items()), 'El reintento alteró datos')
                print('OK: repetición completa sin escrituras ni duplicados.')
                with patch.object(p.e, 'revisar_conexion', return_value=SimpleNamespace(name='otra_base')):
                    try: ejecutar()
                    except p.e.ErrorEjecucion: pass
                    else: raise AssertionError('No se rechazó otro destino')
                for n, (rut, _, cargo) in enumerate(r.CUENTAS_OFFLINE):
                    cuenta = authenticate(username=rut, password=claves[n])
                    exigir(cuenta and cuenta.is_active and not cuenta.is_staff and not cuenta.is_superuser,
                           'Credenciales o privilegios de la cuenta dedicada incorrectos')
                    exigir(cuenta.trabajador.cargo == cargo, 'Cargo inesperado')
                exigir('django_migrations' not in base.list_collection_names(), 'Se inventó historial')
                exigir(all(p.huella(base[n]) == f for n, f in firmas.items()), 'La autenticación escribió datos')
                texto = ruta.read_text(encoding='utf-8')
                hashes = [base['auth_user'].find_one({'username': rut}, {'password': 1})['password']
                          for rut, _, _ in r.CUENTAS_OFFLINE]
                exigir(not any(c in texto for c in claves + hashes), 'Referencia contiene secretos')
                print('OK: login por RUT, roles, rechazo de destino e integridad; referencia sin contraseñas.')
            from django.db import connections
            connections.close_all()
        print('ENSAYO LOCAL CORRECTO: MongoDB 8.0.38 temporal; sin Atlas ni ficha offline.')
        return 0
    finally:
        mongo.cerrar()
        bucle.close()


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        # Sin tracebacks: no revelar claves de prueba a través de variables o consultas.
        import probar_migraciones_atlas as e
        print('ENSAYO LOCAL DETENIDO: ' + (str(error) if isinstance(error, EnsayoDetenido) else e.informar_error(error)))
        raise SystemExit(2)
