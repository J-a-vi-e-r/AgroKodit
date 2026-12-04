"""Pruebas del Historial con configuracion aislada; nunca importa settings habituales."""
import argparse
import asyncio
from contextlib import ExitStack
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import hashlib
from importlib.abc import MetaPathFinder
import importlib.util
import json
import logging
from pathlib import Path
from statistics import median
import sys
import tempfile
from time import perf_counter
import uuid
from unittest.mock import patch


RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))


class SinConfiguracionReal(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in ('agrokodit.settings', 'agrokodit.datos', 'agrokodit.settings_pruebas'):
            raise RuntimeError('Configuracion real bloqueada en el ensayo.')


def configurar(base):
    from django.conf import settings
    if settings.configured:
        raise RuntimeError('Usar un proceso nuevo para el ensayo.')
    settings.configure(SECRET_KEY='solo-historial-ficticio', DEBUG=True,
        TIME_ZONE='America/Santiago', USE_TZ=True, LANGUAGE_CODE='es',
        AGROKODIT_DIAGNOSTICO_TIEMPOS=False, COSECHA_INTERVALO_SEGUNDOS=60,
        COSECHA_TRAZABILIDAD_ACTIVA=False, COSECHA_REPORTES_ACTIVOS=False,
        INVITACIONES_ACTIVAS=False, AUTORREGISTRO_ACTIVO=False,
        ROOT_URLCONF='agrokodit.urls', ALLOWED_HOSTS=['127.0.0.1', 'testserver'],
        STATIC_URL='/static/', DEFAULT_AUTO_FIELD='django.db.models.BigAutoField',
        LOGIN_REDIRECT_URL='inicio', LOGOUT_REDIRECT_URL='login', DATABASES={'default': base},
        MIGRATION_MODULES={'administracion': None},
        INSTALLED_APPS=['django.contrib.admin', 'django.contrib.auth', 'django.contrib.contenttypes',
            'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles', 'administracion'],
        MIDDLEWARE=['django.contrib.sessions.middleware.SessionMiddleware',
            'django.middleware.common.CommonMiddleware', 'django.middleware.csrf.CsrfViewMiddleware',
            'django.contrib.auth.middleware.AuthenticationMiddleware',
            'administracion.sesion_views.RespuestaPrivadaMiddleware',
            'django.contrib.messages.middleware.MessageMiddleware'],
        TEMPLATES=[{'BACKEND': 'django.template.backends.django.DjangoTemplates', 'APP_DIRS': True,
            'OPTIONS': {'context_processors': ['django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth', 'django.contrib.messages.context_processors.messages']}}])
    import django
    django.setup()


def ensayar_mongo(args):
    from pruebas.ensayo_entrada_wsgi import MongoTemporal, red_local, exigir
    from pymongo import monitoring
    logging.getLogger('django.request').setLevel(logging.CRITICAL)

    class Comandos(monitoring.CommandListener):
        activo = False
        cantidad = fallos = escrituras = registros = 0
        usuarios = 0
        tabla_usuarios = ''
        duracion_ms = 0

        def started(self, evento):
            if self.activo:
                self.cantidad += 1
                self.usuarios += (evento.command.get('find') == self.tabla_usuarios
                                  or evento.command.get('aggregate') == self.tabla_usuarios)
                self.escrituras += evento.command_name.lower() in (
                    'insert', 'update', 'delete', 'findandmodify', 'create', 'createindexes', 'drop')

        def succeeded(self, evento):
            if self.activo:
                self.duracion_ms += evento.duration_micros / 1000

        def failed(self, evento):
            if self.activo:
                self.fallos += 1

    exigir(args.ejecutar and args.mongod and args.anterior, 'Faltan --ejecutar, --mongod o --anterior.')
    exigir(args.anterior.is_file() and args.anterior.name == 'resumen_temporero.py', 'Falta referencia anterior local.')
    if args.servicio_anterior:
        exigir(args.servicio_anterior.is_file() and args.servicio_anterior.name == 'servicios_cuadrillas.py'
               and args.servicio_anterior.resolve() != RAIZ / 'administracion/servicios_cuadrillas.py',
               'Falta una copia independiente del servicio anterior.')
    mongo = MongoTemporal(args.mongod.resolve())
    observador = Comandos()
    monitoring.register(observador)  # Solo este proceso; sin contenido de comandos.
    salida = Path(tempfile.mkdtemp(prefix='agrokodit-historial-mongo-'))
    try:
        with red_local({mongo.puerto}):
            mongo.arrancar(inicial=True)
            configurar({'ENGINE': 'djongo', 'NAME': mongo.nombre, 'ENFORCE_SCHEMA': False,
                'CLIENT': {'host': '127.0.0.1', 'port': mongo.puerto, 'directConnection': True,
                           'retryWrites': False, 'serverSelectionTimeoutMS': 3000, 'socketTimeoutMS': 10000}})
            from django.apps import apps
            from django.db import connection, reset_queries
            from django.test import Client
            from django.test.utils import CaptureQueriesContext
            from django.utils import timezone
            from django.contrib.auth.models import User
            observador.tabla_usuarios = User._meta.db_table
            from administracion.models import (Predio, Huerto, Cuartel, Trabajador, Tarifa,
                Cuadrilla, JornadaCuadrilla, RegistroCosecha, BinCuadrilla)
            from administracion.resumen_temporero import historial_periodo, historial_diario
            mongo.verificar()
            connection.ensure_connection()
            exigir(connection.client_connection.address == ('127.0.0.1', mongo.puerto), 'Backend fuera del ensayo.')
            base = mongo.cliente[mongo.nombre]
            # Esquema únicamente de esta instancia nueva; no ejecutar migraciones.
            for modelo in apps.get_models(include_auto_created=True):
                tabla = modelo._meta.db_table
                base.create_collection(tabla)
                meta = {'name': tabla, 'fields': {f.column: {'type_code': f.db_type(connection)} for f in modelo._meta.concrete_fields}}
                if modelo._meta.auto_field:
                    meta['auto'] = {'field_names': [modelo._meta.auto_field.column], 'seq': 0}
                base['__schema__'].insert_one(meta)
                for campo in modelo._meta.concrete_fields:
                    if campo.primary_key or campo.unique:
                        base[tabla].create_index([(campo.column, 1)], unique=True)
                    elif campo.db_index:
                        base[tabla].create_index([(campo.column, 1)])
            referencia = importlib.util.spec_from_file_location('administracion._historial_anterior', args.anterior)
            anterior = importlib.util.module_from_spec(referencia)
            referencia.loader.exec_module(anterior)
            resumen_anterior = None
            if args.servicio_anterior:
                referencia = importlib.util.spec_from_file_location('administracion._cuadrillas_anterior', args.servicio_anterior)
                servicio_anterior = importlib.util.module_from_spec(referencia)
                referencia.loader.exec_module(servicio_anterior)
                resumen_anterior = servicio_anterior.resumen_jornada
                anterior.resumen_jornada = resumen_anterior
            hoy = date(2026, 11, 14)
            ahora = datetime(2026, 11, 14, 15, tzinfo=timezone.utc)
            desde = hoy - timedelta(days=6)
            predio = Predio.objects.create(nombre='Predio ficticio Historial', ubicacion='Solo ensayo')
            huerto = Huerto.objects.create(nombre='Huerto ficticio', predio=predio, tipo_unidad='BIN', tarifa_pago=10001)
            cuartel = Cuartel.objects.create(nombre='Cuartel ficticio', huerto=huerto, hectareas=1)
            tarifa = Tarifa.objects.create(nombre='Historica ficticia', tipo_unidad='capacho', precio=600)
            indice = 0

            def persona(cargo='Temporero/a'):
                nonlocal indice
                indice += 1
                cuenta = User.objects.create_user(username='historial-ficticio-' + str(indice), first_name='Persona ficticia')
                return Trabajador.objects.create(rut=str(71000000 + indice) + '-1', usuario=cuenta,
                    cargo=cargo, cuartel_asignado=cuartel)

            planillera = persona('Planillera/o')

            def entrega(trabajador, dia, importe=600, jornada=None, cantidad=1, unidad='CAPACHO'):
                registro = RegistroCosecha.objects.create(trabajador=trabajador, cuartel=cuartel,
                    tarifa=tarifa, cantidad=cantidad, unidad_aplicada=unidad, tarifa_aplicada=importe or 0,
                    registrada_en=ahora if jornada else datetime.combine(dia, time(15), tzinfo=timezone.utc),
                    jornada_cuadrilla=jornada)
                RegistroCosecha.objects.filter(pk=registro.pk).update(fecha=dia, tarifa_aplicada=importe)
                return registro

            def jornada(dia, cerrada=False):
                grupo = Cuadrilla.objects.create(nombre='Cuadrilla ficticia', cuartel=cuartel,
                    planillera=planillera.usuario, modalidad_pago='COLECTIVO_BIN')
                return JornadaCuadrilla.objects.create(pk=uuid.uuid4(), cuadrilla=grupo, fecha=dia,
                    modalidad_pago='COLECTIVO_BIN', cerrada_en=ahora if cerrada else None)

            def comprobar_original(trabajador):
                originales = {desde + timedelta(days=n): anterior.historial_diario(trabajador, desde + timedelta(days=n)) for n in range(7)}
                exigir(historial_periodo(trabajador, desde, hoy) == originales, 'Diferencia frente al calculo anterior.')

            def comprobar_nombres(jornada, error=None):
                from administracion.servicios_cuadrillas import resumen_jornada
                def resolver(funcion):
                    try:
                        return funcion(jornada)
                    except (User.DoesNotExist, KeyError, ValueError) as fallo:
                        exigir(error is not None and isinstance(fallo, error), 'Excepcion inesperada en relaciones.')
                        return type(fallo), fallo.args
                esperado, actual = resolver(resumen_anterior), resolver(resumen_jornada)
                exigir(actual == esperado, 'Diferencia en nombres, orden, cantidades o reparto.')
                if error:
                    exigir(isinstance(actual, tuple) and issubclass(actual[0], error), 'No se rechazo la relacion faltante.')

            with patch('django.utils.timezone.now', return_value=ahora):
                propia, ajena = persona(), persona()
                entrega(propia, hoy)
                entrega(propia, hoy, 7, cantidad=2.25, unidad='KG')
                entrega(propia, hoy - timedelta(days=1), 0)
                entrega(propia, hoy - timedelta(days=2), None)
                entrega(propia, hoy - timedelta(days=3), 700)
                entrega(propia, hoy - timedelta(days=3), None)
                for n, cerrado in ((4, False), (5, True)):
                    j = jornada(hoy - timedelta(days=n), cerrado)
                    entrega(propia, j.fecha, 0, j); entrega(propia, j.fecha, 0, j)
                    entrega(ajena, j.fecha, 0, j)
                    BinCuadrilla.objects.create(jornada=j, planillera=planillera.usuario, tarifa_aplicada=10001)
                incompleta = jornada(desde)
                entrega(propia, desde, 0, incompleta)
                comprobar_original(propia)
                periodo = historial_periodo(propia, desde, hoy)
                exigir(periodo[hoy]['confirmada'] == Decimal('615.75'), 'Precision monetaria distinta.')
                exigir(periodo[hoy - timedelta(days=2)]['confirmada'] is None, 'Desconocido convertido en cero.')
                exigir(periodo[hoy - timedelta(days=3)]['parcial'], 'Se perdio el total parcial.')
                exigir(periodo[hoy - timedelta(days=4)]['provisional'] == 6667, 'Participacion propia distinta.')
                exigir(periodo[hoy - timedelta(days=5)]['confirmada'] == 6667, 'Confirmacion historica distinta.')
                exigir(periodo[desde]['confirmada'] is None, 'Reparto incompleto considerado cero.')
                if resumen_anterior:
                    comprobar_nombres(None)
                    vacia = jornada(date(2020, 2, 1))
                    comprobar_nombres(vacia)
                    for modo in ('INDIVIDUAL', 'COLECTIVO_BIN'):
                        grupo = jornada(date(2020, 2, 2))
                        JornadaCuadrilla.objects.filter(pk=grupo.pk).update(modalidad_pago=modo)
                        grupo.refresh_from_db()
                        tarifa_aplicada = 125 if modo == 'INDIVIDUAL' else 0
                        entrega(propia, grupo.fecha, tarifa_aplicada, grupo)
                        entrega(ajena, grupo.fecha, tarifa_aplicada, grupo)
                        entrega(propia, grupo.fecha, tarifa_aplicada, grupo)
                        BinCuadrilla.objects.create(jornada=grupo, planillera=planillera.usuario, tarifa_aplicada=10001)
                        User.objects.filter(pk=ajena.usuario_id).update(first_name='<Ana> & Ñ', last_name='Ficticia', is_active=False)
                        User.objects.filter(pk=propia.usuario_id).update(first_name='', last_name='')
                        comprobar_nombres(grupo)
                        User.objects.filter(pk=propia.usuario_id).update(first_name='Nombre nuevo')
                        comprobar_nombres(grupo)
                        JornadaCuadrilla.objects.filter(pk=grupo.pk).update(cerrada_en=ahora)
                        grupo.refresh_from_db()
                        comprobar_nombres(grupo)
                    rota = persona()
                    grupo = jornada(date(2020, 2, 3))
                    registro = entrega(rota, grupo.fecha, 0, grupo)
                    # Exclusivamente documentos ficticios de la instancia nueva y verificada.
                    tabla = base[Trabajador._meta.db_table]
                    for referencia_usuario, error in ((999999, User.DoesNotExist), (None, User.DoesNotExist),
                                                       ('invalido-ficticio', ValueError)):
                        tabla.update_one({'rut': rota.pk}, {'$set': {'usuario_id': referencia_usuario}})
                        comprobar_nombres(grupo, error)
                    tabla.update_one({'rut': rota.pk}, {'$set': {'usuario_id': rota.usuario_id}})
                    base[RegistroCosecha._meta.db_table].update_one({'entrega_uuid': registro.entrega_uuid},
                        {'$set': {'trabajador_id': 'sin-perfil'}})
                    comprobar_nombres(grupo, KeyError)
                cliente = Client()
                exigir(cliente.get('/historial/').status_code == 302, 'Acceso anonimo permitido.')
                cliente.force_login(planillera.usuario)
                exigir(cliente.get('/historial/').status_code == 403, 'Perfil ajeno permitido.')
                cliente.force_login(propia.usuario)
                respuesta = cliente.get('/historial/', {'fecha': hoy.isoformat(), 'trabajador_id': ajena.pk},
                    HTTP_X_HISTORIAL_PARTE='dia', HTTP_X_HISTORIAL_MES=hoy.strftime('%Y-%m'))
                exigir(respuesta.status_code == 200 and respuesta.json()['fecha'] == hoy.isoformat(), 'Parcial Mongo incorrecto.')
                exigir(ajena.pk not in respuesta.content.decode() and 'no-store' in respuesta['Cache-Control'], 'Respuesta no privada.')

                from administracion import resumen_temporero as servicio
                def contar_entregas(funcion):
                    def obtener(*a, **kw):
                        resultado = funcion(*a, **kw)
                        if observador.activo:
                            observador.registros += len(resultado[0])  # Ya es una lista: no forzar otra consulta.
                        return resultado
                    return obtener
                servicio.entregas_periodo = contar_entregas(servicio.entregas_periodo)
                anterior.entregas_periodo = contar_entregas(anterior.entregas_periodo)

                def medir(funcion):
                    observador.cantidad = observador.fallos = observador.escrituras = 0
                    observador.registros = observador.usuarios = 0
                    observador.duracion_ms = 0
                    reset_queries()  # Evitar truncamiento del historial DEBUG entre muestras.
                    with CaptureQueriesContext(connection) as consultas:
                        observador.activo = True
                        inicio = perf_counter()
                        try:
                            resultado = funcion()
                            if hasattr(resultado, 'content'):
                                exigir(resultado.status_code == 200, 'GET medido fallo.')
                                _ = resultado.content
                        finally:
                            duracion = (perf_counter() - inicio) * 1000
                            observador.activo = False
                    exigir(observador.fallos == 0 and observador.escrituras == 0, 'Fallo o escritura durante lectura.')
                    return {'ms': round(duracion, 3), 'orm': len(consultas),
                        'comandos': observador.cantidad, 'registros_recuperados': observador.registros,
                        'comandos_usuarios': observador.usuarios,
                        'mongo_cliente_ms': round(observador.duracion_ms, 3)}

                from bson.json_util import dumps
                def huella():
                    h = hashlib.sha256()
                    for nombre in sorted(base.list_collection_names()):
                        h.update(nombre.encode())
                        for registro in sorted(dumps(r, sort_keys=True) for r in base[nombre].find({})):
                            h.update(registro.encode())
                    return h.hexdigest()

                resultados = []
                for cantidad in (14, 350):
                    for participantes in (0, 2, 10):
                        trabajador = persona()
                        otros = [persona() for _ in range(max(0, participantes - 1))]
                        if otros:
                            User.objects.filter(pk=otros[-1].usuario_id).update(is_active=False)
                        jornadas = {desde + timedelta(days=n): jornada(desde + timedelta(days=n), n % 2 == 0) for n in range(7)} if participantes else {}
                        for n in range(cantidad):
                            dia = desde + timedelta(days=n % 7)
                            entrega(trabajador, dia, 0 if participantes else 600, jornadas.get(dia))
                        for dia, j in jornadas.items():
                            for otro in otros:
                                entrega(otro, dia, 0, j)
                            BinCuadrilla.objects.create(jornada=j, planillera=planillera.usuario, tarifa_aplicada=10001)
                        entrega(trabajador, date(2020, 1, 1), 99999)
                        comprobar_original(trabajador)
                        cliente.force_login(trabajador.usuario)
                        inicial = huella()
                        funciones = {
                            'anterior_un_dia': lambda: anterior.historial_diario(trabajador, hoy),
                            'anterior_siete_dias': lambda: [anterior.historial_diario(trabajador, desde + timedelta(days=n)) for n in range(7)],
                            'conjunto_siete_dias': lambda: historial_periodo(trabajador, desde, hoy),
                            'GET_completo': lambda: cliente.get('/historial/', {'fecha': hoy.isoformat()}),
                            'GET_dia': lambda: cliente.get('/historial/', {'fecha': hoy.isoformat()}, HTTP_X_HISTORIAL_PARTE='dia', HTTP_X_HISTORIAL_MES=hoy.strftime('%Y-%m')),
                            'GET_mes': lambda: cliente.get('/historial/', {'mes': hoy.strftime('%Y-%m')}, HTTP_X_HISTORIAL_PARTE='mes'),
                        }
                        if resumen_anterior:
                            funciones = {k: v for k, v in funciones.items() if not k.startswith('anterior_')}
                            funciones['resumen_una_jornada'] = lambda: servicio.resumen_jornada(jornadas.get(hoy))
                            for grupo in jornadas.values():
                                comprobar_nombres(grupo)
                            with patch.object(servicio, 'resumen_jornada', resumen_anterior):
                                esperado = historial_periodo(trabajador, desde, hoy)
                                json_anterior = funciones['GET_dia']().json()
                            exigir(historial_periodo(trabajador, desde, hoy) == esperado, 'Ventana de siete dias diferente.')
                            exigir(funciones['GET_dia']().json() == json_anterior, 'Detalle o grafico parcial diferente.')
                            actual = servicio.resumen_jornada
                            for nombre, funcion in funciones.items():
                                muestras = {'antes': [], 'despues': []}
                                for n in range(6):
                                    orden = ('antes', 'despues') if n % 2 == 0 else ('despues', 'antes')
                                    for version in orden:
                                        with patch.object(servicio, 'resumen_jornada', resumen_anterior if version == 'antes' else actual):
                                            muestras[version].append(medir(funcion))
                                for version, serie in muestras.items():
                                    resultados.append({'entregas': cantidad, 'participantes': participantes,
                                        'operacion': nombre, 'version': version, 'primera': serie[0],
                                        'mediana_5': {k: median(m[k] for m in serie[1:]) for k in serie[0]}, 'muestras': serie})
                            exigir(inicial == huella(), 'Cambio persistido durante GET o calculos.')
                            continue
                        for nombre, funcion in funciones.items():
                            muestras = [medir(funcion) for _ in range(6)]
                            resultados.append({'entregas': cantidad, 'participantes': participantes,
                                'operacion': nombre, 'primera': muestras[0],
                                'mediana_5': {k: median(m[k] for m in muestras[1:]) for k in muestras[0]},
                                'muestras': muestras})
                        exigir(inicial == huella(), 'Cambio persistido durante GET o calculos.')
                informe = {'entorno': 'MongoDB localhost desechable 8.0.38 / Djongo 1.3.7',
                    'verificaciones': ['equivalencia con fuente anterior','Decimal/None/cero/parcial',
                        'individual/colectivo abierto-cerrado/incompleto','permisos y respuesta privada',
                        'GET y calculos sin escrituras; huellas intactas'], 'resultados': resultados,
                    'limites': ['Primera peticion medida, no garantia de conexion fria.',
                        'Tiempos de cliente Django/servicio, no pintado de navegador ni rendimiento Atlas.',
                        'Registros recuperados cuenta filas RegistroCosecha de los helpers, no todos los documentos internos.',
                        'mongo_cliente_ms esta incluido en ms; no sumarlos ni atribuirlo al servidor Mongo.']}
                (salida / 'resultados.json').write_text(json.dumps(informe, indent=2), encoding='utf-8')
                print('MONGO HISTORIAL CORRECTO: equivalencia, permisos y lecturas sin escrituras.', flush=True)
                print('Resultados agregados: ' + str(salida), flush=True)
    finally:
        from django.conf import settings
        if settings.configured:
            from django.db import connections
            connections.close_all()
        mongo.cerrar()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modos = parser.add_mutually_exclusive_group(required=True)
    modos.add_argument('--sqlite', action='store_true')
    modos.add_argument('--mongo', action='store_true')
    parser.add_argument('--ejecutar', action='store_true')
    parser.add_argument('--mongod', type=Path)
    parser.add_argument('--anterior', type=Path, help='Fuente anterior local para comparar calculos y costes.')
    parser.add_argument('--servicio-anterior', type=Path, help='Copia completa de servicios_cuadrillas.py para comparar solo sus lecturas de nombres.')
    parser.add_argument('--regresiones-nombres', action='store_true', help='Ampliar --sqlite a los consumidores del resumen de jornada.')
    args = parser.parse_args()
    if args.regresiones_nombres and not args.sqlite:
        parser.error('--regresiones-nombres requiere --sqlite.')
    sys.meta_path.insert(0, SinConfiguracionReal())
    # Windows prepara un canal local de asyncio antes del bloqueo de sockets.
    bucle = asyncio.new_event_loop()
    asyncio.set_event_loop(bucle)
    try:
        if args.sqlite:
            with ExitStack() as proteccion:
                proteccion.enter_context(patch('socket.socket.connect', side_effect=AssertionError('Sin red')))
                proteccion.enter_context(patch('socket.create_connection', side_effect=AssertionError('Sin red')))
                proteccion.enter_context(patch('djongo.database.MongoClient', side_effect=AssertionError('Sin clientes')))
                configurar({'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'})
                from django.test.runner import DiscoverRunner
                etiquetas = [
                    'administracion.tests.tests_historial_temporero',
                    'administracion.tests.tests_panel_temporero']
                if args.regresiones_nombres:
                    etiquetas += ['administracion.tests.' + nombre for nombre in (
                        'tests_cuadrillas', 'tests_modalidades_pago', 'tests_planillera',
                        'tests_offline', 'tests_gestion_cuadrillas', 'tests_reportes_jornada')]
                errores = DiscoverRunner(verbosity=1).run_tests(etiquetas)
                return bool(errores)
        return ensayar_mongo(args)
    finally:
        bucle.close()
        asyncio.set_event_loop(None)


if __name__ == '__main__':
    raise SystemExit(main())
