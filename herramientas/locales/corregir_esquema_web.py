"""Corrección acotada y explícita; por defecto no conecta ni escribe en MongoDB."""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import csv
import hashlib
import io
import os
from pathlib import Path
import secrets
import stat
import subprocess
import sys
import tempfile
from urllib.parse import parse_qsl, unquote, urlsplit
from unittest.mock import patch

from bson import BSON, ObjectId, SON, json_util

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
import verificar_integracion_0020 as v

BASE = 'agrokodit_db'
SESION = 'django_session'
HUERTO = 'administracion_huerto'
REGISTRO = 'administracion_registrocosecha'
AFECTADAS = (SESION, HUERTO, REGISTRO)
FORMATO = 'agrokodit_correccion_esquema_web_v1'
CAMBIOS = ((HUERTO, 'estado_cosecha'), (HUERTO, 'tipo_unidad'), (REGISTRO, 'trabajador_id'))
ETAPAS = ('previa', 'indice_session_key', 'indice_expire_date', 'metadata_sesion',
          'huerto_estado', 'huerto_unidad', 'registro_trabajador')
INDICES = (
    {'v': 2, 'key': SON([('session_key', 1)]), 'name': '__primary_key__', 'unique': True},
    {'v': 2, 'key': SON([('expire_date', 1)]), 'name': 'django_session_expire_date_idx'},
)
TIPOS_SESION = {'session_key': 'string', 'session_data': 'string', 'expire_date': 'date'}
HUERTO_ANTES = {'id': 'long', 'nombre': 'string', 'predio_id': 'long',
                'tarifa_pago': 'int', 'tipo_unidad': None}
REGISTRO_ANTES = {'id': 'long', 'trabajador_id': 'long', 'cuartel_id': 'long',
    'tarifa_id': 'long', 'fecha': 'date', 'cantidad': 'double', 'entrega_uuid': 'string',
    'unidad_aplicada': 'string', 'tarifa_aplicada': 'int', 'registrada_en': 'date',
    'jornada_cuadrilla_id': 'string'}


def exigir(condicion, mensaje):
    v.exigir(condicion, mensaje)


def firma_filas(coleccion, filtro=None):
    """Solo huella y cantidad; nunca guardar documentos, identidades o sesiones."""
    digest, cantidad = hashlib.sha256(), 0
    for doc in coleccion.find(filtro or {}).sort('_id', 1):
        exigir(cantidad < 100000, 'Volumen superior al ensayo; detener sin escribir.')
        digest.update(hashlib.sha256(BSON.encode(doc)).digest())
        cantidad += 1
    return {'cantidad': cantidad, 'sha256': digest.hexdigest()}


def capturar(base):
    nombres = sorted(n for n in base.list_collection_names() if not n.startswith('system.'))
    exigir(set(AFECTADAS) | {'__schema__', 'django_migrations'} <= set(nombres),
           'Faltan colecciones; no se crean ni se repiten migraciones.')
    opciones = {c['name']: v.huella(c.get('options', {})) for c in base.list_collections()}
    tablas = {}
    for nombre in nombres:
        filtro = {'name': {'$nin': list(AFECTADAS)}} if nombre == '__schema__' else {}
        tablas[nombre] = dict(firma_filas(base[nombre], filtro),
            indices=sorted(v.huella(i) for i in base[nombre].list_indexes()), opciones=opciones[nombre])
    metas = {}
    for nombre in AFECTADAS:
        filas = list(base['__schema__'].find({'name': nombre}))
        exigir(len(filas) <= 1, 'Metadatos duplicados: ' + nombre)
        metas[nombre] = filas[0] if filas else None
    return {'tablas': tablas, 'metadatos': metas,
            'indices_sesion': list(base[SESION].list_indexes())}


def revisar_datos(base):
    exigir(any(list(i['key'].items()) == [('name', 1)] and i.get('unique') is True
               and not i.get('sparse', False) and 'partialFilterExpression' not in i
               for i in base['__schema__'].list_indexes()), 'Falta la unicidad completa de los metadatos.')
    historial = Counter((d['app'], d['name']) for d in
        base['django_migrations'].find({}, {'_id': 0, 'app': 1, 'name': 1}))
    esperadas = {p.stem for p in (RAIZ / 'administracion/migrations').glob('*.py')
                 if p.stem[:4].isdigit()}
    exigir(len(esperadas) == 21 and all(n == 1 for n in historial.values())
           and {n for a, n in historial if a == 'administracion'} == esperadas
           and ('sessions', '0001_initial') in historial,
           'Historial distinto de 0001–0021/sessions.0001; no se repara.')
    for tabla, tipos in ((SESION, TIPOS_SESION),
            (HUERTO, {'estado_cosecha': 'string', 'tipo_unidad': 'string'}),
            (REGISTRO, {'trabajador_id': 'string'})):
        incorrectos = list(base[tabla].aggregate([
            {'$project': dict({'_id': 0}, **{f: {'$type': '$' + f} for f in tipos})},
            {'$match': {'$or': [{f: {'$ne': t}} for f, t in tipos.items()]}},
            {'$count': 'cantidad'},
        ], maxTimeMS=10000))
        exigir(not incorrectos, 'Tipos BSON o campos ausentes inesperados: ' + tabla)
    duplicados = list(base[SESION].aggregate([
        {'$group': {'_id': '$session_key', 'n': {'$sum': 1}}},
        {'$match': {'n': {'$gt': 1}}}, {'$count': 'cantidad'},
    ], maxTimeMS=10000))
    exigir(not duplicados, 'Hay claves de sesión repetidas; no se borran ni fusionan.')


def validar_previa(captura):
    exigir(captura['metadatos'][SESION] is None, 'Ya hay metadatos de sesión; usar la referencia original.')
    indices = captura['indices_sesion']
    exigir(len(indices) == 1 and indices[0] ==
           {'v': 2, 'key': SON([('_id', 1)]), 'name': '_id_'}, 'Índices de sesión distintos del estado observado.')
    for tabla, tipos in ((HUERTO, HUERTO_ANTES), (REGISTRO, REGISTRO_ANTES)):
        meta = captura['metadatos'][tabla]
        exigir(meta is not None and set(meta) == {'_id', 'name', 'fields', 'auto'}
               and meta['fields'] == {f: {'type_code': t} for f, t in tipos.items()}
               and meta['auto'].get('field_names') == ['id']
               and isinstance(meta['auto'].get('seq'), int) and not isinstance(meta['auto']['seq'], bool)
               and meta['auto']['seq'] >= 0, 'Perfil histórico inesperado: ' + tabla)


def nueva_referencia(base, origen):
    revisar_datos(base)
    antes = capturar(base)
    validar_previa(antes)
    exigir(v.huella(capturar(base)) == v.huella(antes), 'Cambió el estado durante la captura; detener escritores.')
    return {'formato': FORMATO, 'base': base.name, 'origen': origen,
        'ejecutor': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), 'antes': antes,
        'metadata_sesion': {'_id': ObjectId(), 'name': SESION,
                           'fields': {f: {'type_code': t} for f, t in TIPOS_SESION.items()}}}


def esperado(ref, etapa):
    captura = deepcopy(ref['antes'])
    for indice in INDICES[:min(etapa, 2)]:
        captura['indices_sesion'].append(deepcopy(indice))
    captura['tablas'][SESION]['indices'] = sorted(v.huella(i) for i in captura['indices_sesion'])
    if etapa >= 3:
        captura['metadatos'][SESION] = deepcopy(ref['metadata_sesion'])
    for tabla, campo in CAMBIOS[:max(0, etapa - 3)]:
        captura['metadatos'][tabla]['fields'][campo] = {'type_code': 'string'}
    return captura


def estado(base, ref):
    exigir(base.name == ref['base'] and ref['formato'] == FORMATO,
           'Destino o formato distinto de la referencia.')
    validar_previa(ref['antes'])
    exigir(ref['metadata_sesion'].get('name') == SESION and
           ref['metadata_sesion'].get('fields') == {f: {'type_code': t} for f, t in TIPOS_SESION.items()}
           and set(ref['metadata_sesion']) == {'_id', 'name', 'fields'}, 'Referencia de sesión inesperada.')
    revisar_datos(base)
    actual = capturar(base)
    for numero in range(len(ETAPAS)):
        if v.huella(actual) == v.huella(esperado(ref, numero)):
            return numero
    raise v.NoListo('Estado diferente de todas las etapas previstas; no continuar ni revertir.')


def aplicar(base, ref, comprobar_identidad):
    """El CLI siempre proporciona su verificador real; el ensayo verifica su mongod propio."""
    comprobar_identidad()
    exigir(hashlib.sha256(Path(__file__).read_bytes()).hexdigest() == ref['ejecutor'],
           'El ejecutor cambió desde la referencia; detener.')
    inicio = estado(base, ref)
    for paso in range(inicio + 1, len(ETAPAS)):
        comprobar_identidad()
        exigir(estado(base, ref) == paso - 1, 'El estado cambió antes de escribir.')
        print('PREPARANDO: ' + ETAPAS[paso], flush=True)
        if paso <= 2:
            spec = INDICES[paso - 1]
            opciones = {k: value for k, value in spec.items() if k not in ('v', 'key')}
            base[SESION].create_index(list(spec['key'].items()), **opciones)
        elif paso == 3:
            base['__schema__'].insert_one(deepcopy(ref['metadata_sesion']))
        else:
            tabla, campo = CAMBIOS[paso - 4]
            previo = esperado(ref, paso - 1)['metadatos'][tabla]
            resultado = base['__schema__'].update_one(previo, {'$set': {'fields.' + campo: {'type_code': 'string'}}})
            exigir(resultado.matched_count == 1, 'Metadatos modificados concurrentemente; detener.')
        exigir(estado(base, ref) == paso, 'No se verificó la etapa; detener sin reversión.')
        print('VERIFICADO: ' + ETAPAS[paso], flush=True)
    comprobar_identidad()
    exigir(estado(base, ref) == len(ETAPAS) - 1, 'La estructura final no coincide.')
    return {'estado': 'CORRECTO', 'etapa': ETAPAS[-1], 'etapas_nuevas': len(ETAPAS) - 1 - inicio,
            'documentos_referencias_contadores_conservados': True}


def restaurar_estructura(base, ref, comprobar_identidad):
    """Recuperación explícita, solo sin actividad posterior; nunca se llama al fallar."""
    comprobar_identidad()
    exigir(hashlib.sha256(Path(__file__).read_bytes()).hexdigest() == ref['ejecutor'], 'El ejecutor cambió.')
    inicio = estado(base, ref)
    for paso in range(inicio, 0, -1):
        comprobar_identidad()
        exigir(estado(base, ref) == paso, 'El estado cambió; no restaurar.')
        print('RESTAURANDO ESTRUCTURA: ' + ETAPAS[paso], flush=True)
        if paso >= 4:
            tabla, campo = CAMBIOS[paso - 4]
            actual = esperado(ref, paso)['metadatos'][tabla]
            original = ref['antes']['metadatos'][tabla]['fields'].get(campo)
            cambio = {'$unset': {'fields.' + campo: ''}} if original is None else {
                '$set': {'fields.' + campo: original}}
            exigir(base['__schema__'].update_one(actual, cambio).matched_count == 1,
                   'Metadatos cambiaron; detener recuperación.')
        elif paso == 3:
            exigir(base['__schema__'].delete_one(ref['metadata_sesion']).deleted_count == 1,
                   'No se retiró exclusivamente la entrada de metadatos creada.')
        else:
            base[SESION].drop_index(INDICES[paso - 1]['name'])
        exigir(estado(base, ref) == paso - 1, 'No se verificó la recuperación; detener.')
    return {'estado': 'ESTRUCTURA ORIGINAL RESTAURADA', 'etapas_retiradas': inicio,
            'documentos_referencias_contadores_conservados': True}


def conectar():
    """Configuración habitual, cargada sin inicializar clientes Djongo ni cambiar opciones."""
    exigir(os.environ.get('DJANGO_SETTINGS_MODULE') in (None, '', 'agrokodit.settings'), 'Settings externos rechazados.')
    os.environ['DJANGO_SETTINGS_MODULE'] = 'agrokodit.settings'
    with patch('djongo.database.MongoClient', side_effect=RuntimeError('Conexión Djongo bloqueada')), \
            patch('socket.socket.connect', side_effect=RuntimeError('Red bloqueada al cargar configuración')):
        import django
        django.setup()
    from django.conf import settings
    import agrokodit.settings as modulo
    from importlib.metadata import version
    exigir(Path(modulo.__file__).resolve() == RAIZ / 'agrokodit/settings.py', 'Copia de settings incorrecta.')
    exigir(set(settings.DATABASES) == {'default'} and not settings.DATABASE_ROUTERS, 'Bases o routers inesperados.')
    config = settings.DATABASES['default']
    exigir(config.get('ENGINE') == 'djongo' and config.get('NAME') == BASE, 'Destino efectivo distinto de agrokodit_db.')
    exigir([version(n) for n in ('Django', 'djongo', 'pymongo')] == ['3.1.12', '1.3.7', '3.11.4'], 'Dependencias distintas del ensayo.')
    opciones = dict(config['CLIENT'])
    uri = urlsplit(opciones.get('host', ''))
    usuario = opciones.get('username') or unquote(uri.username or '')
    fuentes = [value for key, value in parse_qsl(uri.query, keep_blank_values=True) if key.lower() == 'authsource']
    exigir(uri.scheme in ('mongodb', 'mongodb+srv') and uri.hostname and not uri.fragment
           and (uri.scheme != 'mongodb+srv' or uri.port is None) and usuario
           and (opciones.get('password') or uri.password), 'URI o identidad no verificables.')
    exigir(len(fuentes) <= 1 and (not fuentes or fuentes == ['admin'])
           and opciones.get('authSource', 'admin') == 'admin', 'Base de autenticación inesperada.')
    origen = v.huella({'host': uri.hostname.lower(), 'port': uri.port, 'base': BASE, 'usuario': usuario})
    from pymongo import MongoClient
    opciones.update(connect=False, retryWrites=False, serverSelectionTimeoutMS=8000,
                    socketTimeoutMS=10000, appname='AgroKODIT-correccion-esquema-web')
    cliente = MongoClient(**opciones)
    def comprobar():
        exigir(config['NAME'] == BASE and cliente[BASE].name == BASE, 'Destino cambió; detener.')
        auth = cliente.admin.command('connectionStatus', showPrivileges=True).get('authInfo', {})
        v.validar_identidad(auth, usuario)
        acciones = {a for p in auth['authenticatedUserPrivileges']
                    if p['resource'] == {'db': BASE, 'collection': ''} for a in p['actions']}
        exigir({'insert', 'update', 'createIndex', 'remove', 'dropIndex'} <= acciones,
               'Faltan permisos para aplicación/recuperación estructural.')
        exigir(cliente.admin.command('buildInfo')['version'].startswith('8.0.'), 'Versión MongoDB distinta de 8.0.')
    try:
        comprobar()
    except Exception:
        cliente.close()
        raise
    return cliente, cliente[BASE], origen, comprobar


def ruta_privada(ruta):
    ruta = Path(ruta).absolute()
    exigir(not any(p.is_symlink() or (p.exists() and
               p.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT) for p in (ruta, *ruta.parents)),
           'No se admiten enlaces en la referencia privada.')
    resuelta = ruta.resolve()
    privado = (Path(os.environ['LOCALAPPDATA']) / 'AgroKODIT/correcciones_esquema_web').resolve()
    exigir(resuelta.is_relative_to(privado) and not resuelta.is_relative_to(RAIZ)
           and not resuelta.is_relative_to(Path(tempfile.gettempdir()).resolve()), 'Referencia fuera de la carpeta privada admitida.')
    return resuelta


def guardar(ref):
    carpeta = ruta_privada(Path(os.environ['LOCALAPPDATA']) / 'AgroKODIT/correcciones_esquema_web' /
        (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '_' + secrets.token_hex(4)))
    carpeta.mkdir(parents=True, exist_ok=False)
    identidad = subprocess.run(['whoami', '/user', '/fo', 'csv', '/nh'], capture_output=True, check=True)
    sid = next(csv.reader(io.StringIO(identidad.stdout.decode(errors='replace'))))[1]
    exigir(sid.startswith('S-1-5-'), 'SID local no verificable.')
    permisos = subprocess.run(['icacls', str(carpeta), '/inheritance:r', '/grant:r',
        '*' + sid + ':(OI)(CI)F', '*S-1-5-18:(OI)(CI)F'], capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW)
    exigir(permisos.returncode == 0, 'No se protegió la carpeta; no se guarda la referencia.')
    ruta = carpeta / 'referencia.json'
    with ruta.open('x', encoding='utf-8') as f:
        f.write(json_util.dumps({'referencia': ref, 'integridad': v.huella(ref)},
            json_options=json_util.CANONICAL_JSON_OPTIONS, indent=2))
    return ruta


def cargar(ruta, origen):
    data = json_util.loads(ruta_privada(ruta).read_text(encoding='utf-8'))
    ref = data['referencia']
    exigir(set(data) == {'referencia', 'integridad'} and v.huella(ref) == data['integridad']
           and set(ref) == {'formato', 'base', 'origen', 'ejecutor', 'antes', 'metadata_sesion'}
           and ref['base'] == BASE and ref['origen'] == origen and ref['formato'] == FORMATO,
           'Referencia alterada o de otro destino/identidad.')
    return ref


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modos = parser.add_mutually_exclusive_group(required=True)
    for modo in ('inspeccionar', 'capturar', 'verificar', 'aplicar', 'restaurar-estructura'):
        modos.add_argument('--' + modo, action='store_true')
    parser.add_argument('--conectar', action='store_true')
    parser.add_argument('--referencia', type=Path)
    parser.add_argument('--escritores-detenidos', action='store_true')
    args = parser.parse_args(argv)
    cliente = None
    try:
        exigir(args.conectar, 'Falta --conectar; no se abrió ninguna conexión.')
        exigir(bool(args.referencia) == bool(args.aplicar or args.verificar or args.restaurar_estructura),
               'Referencia requerida solo para aplicar/verificar/restaurar.')
        exigir(not (args.aplicar or args.capturar or args.restaurar_estructura) or args.escritores_detenidos,
               'Captura/aplicación requiere pausa comprobada de escritores; la bandera no los detiene.')
        cliente, base, origen, comprobar = conectar()
        if args.inspeccionar or args.capturar:
            ref = nueva_referencia(base, origen)
            comprobar()
            if args.capturar:
                print('REFERENCIA PRIVADA: ' + str(guardar(ref)))
            print('PREVIA CORRECTA: tipos, duplicados y perfil histórico verificados; sin escrituras MongoDB.')
        else:
            ref = cargar(args.referencia, origen)
            if args.aplicar:
                print(aplicar(base, ref, comprobar))
            elif args.restaurar_estructura:
                print(restaurar_estructura(base, ref, comprobar))
            else:
                numero = estado(base, ref)
                print('ETAPA VERIFICADA: ' + ETAPAS[numero] + '; solo lecturas MongoDB.')
        return 0
    except Exception as error:
        mensaje = str(error) if isinstance(error, (v.NoListo, v.NoVerificado)) else type(error).__name__
        print('DETENIDO: ' + mensaje + '. Sin continuación ni reversión automáticas.')
        return 1
    finally:
        if cliente is not None:
            cliente.close()


if __name__ == '__main__':
    raise SystemExit(main())
