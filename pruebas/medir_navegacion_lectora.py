"""Vistas reales y métricas agregadas. Atlas solo con --atlas-lectura, sin sesiones HTTP."""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import re
import secrets
from statistics import median
import sys
from time import perf_counter
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--atlas-lectura', action='store_true')
    parser.add_argument('--salida', type=Path, required=True)
    parser.add_argument('--ruta', action='append', choices=['/', '/cuarteles/', '/trabajadores/', '/cuadrillas/', '/sesion/estado/'])
    args = parser.parse_args()
    fase = 'configuración'
    try:
        assert args.atlas_lectura and not args.salida.exists()
        from verificar_integracion_0020 import leer_destino, validar_identidad
        opciones, identidad, _, destino = leer_destino(RAIZ)
        assert destino == 'agrokodit_db'
        opciones.pop('connect', None)
        from pymongo import monitoring
        from bson import json_util
        activa = None
        sal = secrets.token_bytes(32)

        class Observador(monitoring.CommandListener):
            def started(self, evento):
                if activa is None:
                    return
                comando = evento.command
                tabla = comando.get(evento.command_name) or comando.get('collection', 'estructura')
                if not isinstance(tabla, str):
                    tabla = 'estructura'
                patron = {k: v for k, v in comando.items() if k not in ('lsid', '$clusterTime', '$db')}
                # La huella efímera sirve solo para contar repeticiones. No se exporta.
                firma = hashlib.sha256(sal + json_util.dumps(patron, sort_keys=True).encode()).hexdigest()
                activa['repetidas'][(evento.command_name, tabla, firma)] += 1
                activa['mongo_operaciones'][evento.command_name] += 1

            def succeeded(self, evento):
                if activa is not None:
                    activa['mongo_ms'] += evento.duration_micros / 1000

            def failed(self, evento):
                if activa is not None:
                    activa['mongo_fallos'] += 1

        opciones['event_listeners'] = [Observador()]
        from django.conf import settings
        assert not settings.configured
        settings.configure(SECRET_KEY='solo-medicion-sin-sesiones', DEBUG=True,
            ROOT_URLCONF='agrokodit.urls', STATIC_URL='/static/', LANGUAGE_CODE='es',
            TIME_ZONE='America/Santiago', USE_TZ=True, ALLOWED_HOSTS=['testserver'],
            DATABASES={'default': {'ENGINE': 'djongo', 'NAME': destino, 'CLIENT': opciones}},
            INSTALLED_APPS=['django.contrib.admin', 'django.contrib.auth', 'django.contrib.contenttypes',
                            'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles', 'administracion'],
            TEMPLATES=[{'BACKEND':'django.template.backends.django.DjangoTemplates', 'APP_DIRS':True,
                        'OPTIONS':{'context_processors':['django.template.context_processors.request',
                            'django.contrib.auth.context_processors.auth','django.contrib.messages.context_processors.messages']}}])
        import django
        django.setup()
        from django.db import connection
        from django.contrib.auth.models import User
        from django.contrib.messages.storage.fallback import FallbackStorage
        from django.template.backends.django import Template
        from django.test import RequestFactory
        from django.urls import resolve
        from administracion.permisos import es_administrador
        from pymongo.collection import Collection

        def sin_escritura(*a, **kw):
            raise AssertionError('Escritura bloqueada por el medidor.')

        def solo_select(execute, sql, params, many, context):
            assert sql.lstrip().upper().startswith('SELECT'), 'SQL no lector bloqueado'
            if activa is not None:
                activa['sql'] += 1
                tabla = re.search(r'FROM\s+"([^"]+)"', sql, re.I)
                activa['sql_tablas'][tabla.group(1) if tabla else 'otra'] += 1
            return execute(sql, params, many, context)

        with ExitStack() as protecciones:
            for nombre in ('insert_one', 'insert_many', 'update_one', 'update_many', 'replace_one',
                           'delete_one', 'delete_many', 'bulk_write', 'create_index', 'create_indexes',
                           'drop_index', 'drop_indexes', 'drop', 'rename', 'find_one_and_update',
                           'find_one_and_replace', 'find_one_and_delete'):
                protecciones.enter_context(patch.object(Collection, nombre, side_effect=sin_escritura))
            protecciones.enter_context(connection.execute_wrapper(solo_select))
            fase = 'conexión e identidad'
            inicio = perf_counter()
            connection.ensure_connection()
            conexion_ms = (perf_counter() - inicio) * 1000
            assert connection.vendor == 'djongo' and connection.connection.name == destino
            inicio = perf_counter()
            validar_identidad(connection.client_connection.admin.command('connectionStatus', showPrivileges=True)['authInfo'], identidad)
            identidad_ms = (perf_counter() - inicio) * 1000
            assert es_administrador(User.objects.only('id', 'is_active').get(pk=1))

            tablas = ['administracion_trabajador', 'administracion_cuartel', 'administracion_cuadrilla',
                      'administracion_miembrocuadrilla', 'administracion_registrocosecha']
            def contar():
                return {t: connection.connection[t].estimated_document_count() for t in tablas}
            cantidades = contar()
            resultados = {}
            original_render = Template.render
            profundidad = 0

            def render(plantilla, *a, **kw):
                nonlocal profundidad
                exterior = profundidad == 0
                profundidad += 1
                comienzo = perf_counter()
                try:
                    return original_render(plantilla, *a, **kw)
                finally:
                    profundidad -= 1
                    if exterior and activa is not None:
                        activa['plantilla_ms'] += (perf_counter() - comienzo) * 1000

            with patch.object(Template, 'render', render):
                for ruta in (args.ruta or ['/', '/cuarteles/', '/trabajadores/', '/cuadrillas/', '/sesion/estado/']):
                    fase = 'GET lector de ' + ruta
                    muestras = []
                    # Usuario real para la autorización, sin contraseña, sesión del navegador ni login.
                    for _ in range(4):
                        usuario = User.objects.only('id', 'is_active', 'is_staff', 'is_superuser').get(pk=1)
                        peticion = RequestFactory().get(ruta)
                        peticion.user, peticion.session = usuario, {}
                        peticion._messages = FallbackStorage(peticion)
                        activa = {'sql': 0, 'sql_tablas': Counter(), 'mongo_ms': 0., 'mongo_fallos': 0,
                                  'mongo_operaciones': Counter(), 'repetidas': Counter(), 'plantilla_ms': 0.}
                        comienzo = perf_counter()
                        respuesta = resolve(ruta).func(peticion)
                        assert respuesta.status_code == 200
                        activa['servidor_ms'] = (perf_counter() - comienzo) * 1000
                        activa['bytes_html_o_json'] = len(respuesta.content)
                        activa['repetidas'] = [{'operacion': o, 'tabla': t, 'veces': n}
                            for (o, t, _), n in activa['repetidas'].items() if n > 1]
                        muestras.append(activa)
                        activa = None
                    resultados[ruta] = {
                        'medianas': {k: round(median(m[k] for m in muestras[1:]), 2) for k in
                            ('sql', 'mongo_ms', 'mongo_fallos', 'plantilla_ms', 'servidor_ms', 'bytes_html_o_json')},
                        'sql_tablas': dict(muestras[-1]['sql_tablas']),
                        'mongo_operaciones': dict(muestras[-1]['mongo_operaciones']),
                        'repetidas': muestras[-1]['repetidas'],
                        'muestras_calientes': [{k: round(m[k], 2) for k in ('sql', 'mongo_ms', 'servidor_ms')} for m in muestras[1:]],
                    }
                    print('Medición lectora:', ruta, resultados[ruta]['medianas'], flush=True)
            assert cantidades == contar(), 'Cambiaron las cantidades mientras se medía'
            validar_identidad(connection.client_connection.admin.command('connectionStatus', showPrivileges=True)['authInfo'], identidad)
            connection.close()
        informe = {'entorno': 'Djongo real, agrokodit_db; GET internos sin sesiones HTTP',
                   'conexion_ms': round(conexion_ms, 2), 'identidad_inicial_ms': round(identidad_ms, 2),
                   'cantidades_estables': cantidades, 'resultados': resultados,
                   'limites': 'Tres muestras calientes tras una inicial. mongo_ms incluye comandos/fetch, no selección inicial de servidor; plantilla_ms incluye sus lecturas. No suma de columnas solapadas. Sin middleware HTTP ni navegador.'}
        with args.salida.open('x', encoding='utf-8') as archivo:
            json.dump(informe, archivo, ensure_ascii=False, indent=2)
        print('Resultado agregado guardado; sin escrituras en MongoDB ni datos personales.')
    except Exception as error:
        print('NO SE PUDO MEDIR: fase ' + fase + '; tipo ' + type(error).__name__)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
