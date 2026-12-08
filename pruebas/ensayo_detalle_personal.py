"""Compara el detalle original/actual con datos ficticios y sin settings reales."""
import argparse
import ast
import asyncio
from collections import Counter
from contextlib import ExitStack
import hashlib
from importlib.metadata import version as version_instalada
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from pruebas.ensayo_historial_temporero import SinConfiguracionReal, configurar
from pruebas.ensayo_entrada_wsgi import MongoTemporal, red_local


def funcion_anterior(archivo, nombre, contexto):
    arbol = ast.parse(archivo.read_text(encoding='utf-8-sig'))
    nodo = next(n for n in arbol.body if isinstance(n, ast.FunctionDef) and n.name == nombre)
    espacio = dict(contexto)
    exec(compile(ast.Module(body=[nodo], type_ignores=[]), str(archivo), 'exec'), espacio)
    return espacio[nombre]


def medir(referencia, observador=None, base=None):
    from django.contrib.auth.models import User
    from django.core.exceptions import PermissionDenied
    from django.db import connection
    from django.db.models.signals import post_init
    from django.http import Http404
    from django.test import RequestFactory
    from django.test.utils import CaptureQueriesContext
    from administracion import personal, views
    from administracion.models import (Trabajador, Predio, Huerto, Cuartel, Cuadrilla, AsignacionJefeCuadrilla)
    from administracion.permisos import lectura_por_peticion
    from administracion.tests.apoyo_administrador import administrador_ficticio

    anterior = funcion_anterior(referencia/'administracion/personal.py', 'personal_visible', vars(personal))
    anterior = funcion_anterior(referencia/'administracion/views.py', 'detalle_personal',
                               {**vars(views), 'personal_visible': anterior})
    funciones = {'antes': lectura_por_peticion(anterior), 'despues': lectura_por_peticion(views.detalle_personal)}
    actores, objetivos = {}, []
    for rol, cargo in [('admin', None), ('rrhh', 'Recursos Humanos'), ('jefe', 'Jefe de Cuadrilla'),
                       ('planillera', 'Planillera/o'), ('temporero', 'Temporero/a'), ('staff', None)]:
        u = User.objects.create_user(username='actor-ficticio-'+rol, is_staff=rol == 'staff')
        actores[rol] = u.pk
        if rol == 'admin':
            administrador_ficticio(u)
        if cargo:
            objetivos.append(Trabajador.objects.create(rut='actor-'+rol, usuario=u, cargo=cargo).pk)
    predio = Predio.objects.create(nombre='Predio ficticio', ubicacion='Solo ensayo')
    huerto = Huerto.objects.create(nombre='Huerto ficticio', predio=predio)
    cuartel = Cuartel.objects.create(nombre='Cuartel ficticio', huerto=huerto, hectareas=1)
    grupo = Cuadrilla.objects.create(nombre='Grupo ficticio', cuartel=cuartel, planillera_id=actores['planillera'])
    AsignacionJefeCuadrilla.objects.create(cuadrilla=grupo, jefe_id=actores['jefe'])
    for i, cambios in enumerate([{}, {'is_active': False}, {'is_staff': True}, {'is_superuser': True}]):
        u = User.objects.create_user(username='objetivo-ficticio-'+str(i), **cambios)
        objetivos.append(Trabajador.objects.create(rut='objetivo-'+str(i), usuario=u, cuartel_asignado=cuartel).pk)
    for i, cargo in enumerate((' TEMPORERO ', 'Cargo desconocido', 'Temporero/a')):
        u = User.objects.create_user(username='legado-ficticio-'+str(i))
        if i == 2:
            administrador_ficticio(u)
        objetivos.append(Trabajador.objects.create(rut='legado-'+str(i), usuario=u, cargo=cargo).pk)

    def huella():
        if base is not None:
            from bson.json_util import dumps
            return hashlib.sha256(''.join(n+dumps(list(base[n].find({})), sort_keys=True)
                for n in sorted(base.list_collection_names())).encode()).hexdigest()
        return [(list(m.objects.order_by('pk').values())) for m in (User, Trabajador)]

    def consultar(version, rol, pk):
        from django.contrib.auth.models import AnonymousUser
        peticion = RequestFactory().get('/trabajadores/'+pk+'/detalles/')
        peticion.user = User.objects.get(pk=actores[rol]) if rol != 'anonimo' else AnonymousUser()
        objetos = Counter()
        def contar(sender, **kwargs):
            objetos[sender._meta.db_table] += 1
        post_init.connect(contar, sender=Trabajador)
        post_init.connect(contar, sender=User)
        if observador:
            observador.reiniciar()
            observador.activo = True
        def solo_lectura(execute, sql, params, many, contexto):
            assert sql.lstrip().upper().startswith('SELECT'), 'SQL de escritura bloqueado'
            return execute(sql, params, many, contexto)
        try:
            with CaptureQueriesContext(connection) as consultas, connection.execute_wrapper(solo_lectura):
                inicio = perf_counter()
                try:
                    respuesta = funciones[version](peticion, rut=pk)
                    firma = (respuesta.status_code, respuesta.content,
                             respuesta.get('Cache-Control'), respuesta.get('Location'))
                except (Http404, PermissionDenied) as error:
                    firma = (404 if isinstance(error, Http404) else 403,)
                tiempo = (perf_counter()-inicio)*1000
            fila = {'orm': len(consultas), 'ms': round(tiempo, 3), 'objetos': dict(objetos)}
            if observador:
                assert observador.escrituras == 0 and observador.fallos == 0
                fila.update(comandos=observador.comandos, documentos=dict(observador.documentos))
            return firma, fila
        finally:
            if observador:
                observador.activo = False
            post_init.disconnect(contar, sender=Trabajador)
            post_init.disconnect(contar, sender=User)

    antes = huella()
    equivalencias = 0
    for rol in [*actores, 'anonimo']:
        for pk in objetivos + ['inexistente']:
            a, _ = consultar('antes', rol, pk)
            b, _ = consultar('despues', rol, pk)
            assert a == b, 'Cambio de respuesta o autorizacion'
            equivalencias += 1
    assert antes == huella(), 'Los GET alteraron datos'
    muestras = []
    for poblacion in (30, 200):
        for i in range(Trabajador.objects.count(), poblacion):
            u = User.objects.create_user(username='poblacion-ficticia-'+str(i))
            Trabajador.objects.create(rut='poblacion-'+str(i), usuario=u)
        antes = huella()
        for i in range(6):
            for rol in ('rrhh', 'admin'):
                filas = {}
                for version in (('antes', 'despues') if i % 2 == 0 else ('despues', 'antes')):
                    firma, fila = consultar(version, rol, 'objetivo-0')
                    assert firma[0] == 200
                    filas[version] = firma
                    muestras.append({'poblacion': poblacion, 'rol': rol, 'version': version, 'muestra': i, **fila})
                assert filas['antes'] == filas['despues']
        assert antes == huella(), 'Los GET alteraron datos'
    resumen = []
    for poblacion in (30, 200):
        for rol in ('rrhh', 'admin'):
            for version in ('antes', 'despues'):
                filas = [x for x in muestras if (x['poblacion'],x['rol'],x['version']) == (poblacion,rol,version)]
                resumen.append({**filas[0], 'mediana_5_ms': median(x['ms'] for x in filas[1:])})
    return {'equivalencias': equivalencias, 'escrituras_get': 0, 'resumen': resumen, 'muestras': muestras}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modo = parser.add_mutually_exclusive_group(required=True)
    modo.add_argument('--sqlite', action='store_true')
    modo.add_argument('--mongod', type=Path)
    parser.add_argument('--referencia', type=Path, required=True)
    parser.add_argument('--salida', type=Path, required=True)
    args = parser.parse_args()
    assert version_instalada('Django') == '3.1.12' and version_instalada('djongo') == '1.3.7'
    assert not args.salida.exists(), 'No sobrescribir resultados'
    assert args.referencia.resolve() != RAIZ
    sys.meta_path.insert(0, SinConfiguracionReal())
    bucle = asyncio.new_event_loop()
    asyncio.set_event_loop(bucle)
    mongo = None
    try:
        with ExitStack() as barreras:
            if args.sqlite:
                for objetivo in ('socket.socket.connect', 'socket.create_connection', 'djongo.database.MongoClient'):
                    barreras.enter_context(patch(objetivo, side_effect=AssertionError('Sin red ni MongoDB')))
                configurar({'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'})
                from django.core.management import call_command
                call_command('migrate', run_syncdb=True, verbosity=0)
                resultado = medir(args.referencia)
            else:
                from pymongo import monitoring
                class Comandos(monitoring.CommandListener):
                    activo = False
                    def reiniciar(self):
                        self.comandos = self.escrituras = self.fallos = 0
                        self.documentos = Counter()
                        self.pendientes = {}
                    def started(self, evento):
                        if self.activo:
                            self.comandos += 1
                            self.escrituras += evento.command_name.lower() in ('insert','update','delete','findandmodify','create','createindexes','drop')
                            tabla = evento.command.get('find') or evento.command.get('collection') or evento.command.get('aggregate')
                            self.pendientes[evento.request_id] = tabla
                    def succeeded(self, evento):
                        if self.activo:
                            tabla = self.pendientes.pop(evento.request_id, None)
                            cursor = evento.reply.get('cursor', {})
                            if isinstance(tabla, str):
                                self.documentos[tabla] += len(cursor.get('firstBatch', [])) + len(cursor.get('nextBatch', []))
                    def failed(self, evento):
                        if self.activo:
                            self.fallos += 1
                observador = Comandos()
                monitoring.register(observador)
                mongo = MongoTemporal(args.mongod.resolve())
                # Estos GET no usan transacciones: no necesitan replica ni eleccion.
                for opcion in ('--replSet', '--oplogSize'):
                    indice = mongo.cmd.index(opcion)
                    del mongo.cmd[indice:indice+2]
                barreras.enter_context(red_local({mongo.puerto}))
                mongo.arrancar()
                assert mongo.nombre not in mongo.cliente.list_database_names()
                configurar({'ENGINE': 'djongo', 'NAME': mongo.nombre, 'ENFORCE_SCHEMA': False,
                    'CLIENT': {'host': '127.0.0.1', 'port': mongo.puerto, 'directConnection': True,
                        'retryWrites': False, 'serverSelectionTimeoutMS': 3000}})
                from django.apps import apps
                from django.db import connection
                connection.ensure_connection()
                assert connection.client_connection.address == ('127.0.0.1', mongo.puerto)
                mongo.verificar()
                base = mongo.cliente[mongo.nombre]
                for modelo in apps.get_models(include_auto_created=True):
                    tabla = modelo._meta.db_table
                    base.create_collection(tabla)
                    meta = {'name': tabla, 'fields': {f.column: {'type_code': f.db_type(connection)} for f in modelo._meta.concrete_fields}}
                    if modelo._meta.auto_field:
                        meta['auto'] = {'field_names': [modelo._meta.auto_field.column], 'seq': 0}
                    base['__schema__'].insert_one(meta)
                    for campo in modelo._meta.concrete_fields:
                        if campo.primary_key or campo.unique or campo.db_index:
                            base[tabla].create_index([(campo.column, 1)], unique=campo.primary_key or campo.unique)
                resultado = medir(args.referencia, observador, base)
            resultado['entorno'] = {'Django': version_instalada('Django'), 'Djongo': version_instalada('djongo'),
                                   'PyMongo': version_instalada('pymongo'), 'motor': 'SQLite' if args.sqlite else 'MongoDB 8.0.38'}
            with args.salida.open('x', encoding='utf-8') as salida:
                json.dump(resultado, salida, indent=2)
            print(json.dumps({'equivalencias': resultado['equivalencias'], 'escrituras_get': 0, 'resumen': resultado['resumen']}))
    finally:
        if mongo:
            mongo.cerrar()
        bucle.close()
        asyncio.set_event_loop(None)


if __name__ == '__main__':
    main()
