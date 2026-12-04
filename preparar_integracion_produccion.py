"""Inspección por defecto y eliminación limitada únicamente con confirmaciones explícitas."""
import argparse
import ast
import hashlib
import json
import uuid
from itertools import islice
from pathlib import Path

BASE = 'agrokodit_db'
COLECCIONES = ('administracion_miembrocuadrilla', 'administracion_cuadrilla')
HUELLA_REVISADA = '2bebffbcd63004e8801d99ebd061f3d32b726118eccabc60630b233e6a04d7c7'
MIGRACIONES = ('0011_registrocosecha_datos_entrega', '0012_tarifa_unidades_cosecha',
               '0013_hora_y_control_entregas', '0014_trabajador_qr', '0015_cuadrillas')


def revisar_archivos():
    anterior = '0010_auto_20261011_2326'
    for nombre in MIGRACIONES:
        archivo = Path(__file__).parent / 'administracion' / 'migrations' / (nombre + '.py')
        arbol = ast.parse(archivo.read_text(encoding='utf-8-sig'))
        dependencias = next(n.value for n in ast.walk(arbol) if isinstance(n, ast.Assign)
                            and any(isinstance(t, ast.Name) and t.id == 'dependencies' for t in n.targets))
        if not any(isinstance(n, ast.Tuple) and all(isinstance(v, ast.Constant) for v in n.elts)
                   and ast.literal_eval(n) == ('administracion', anterior) for n in ast.walk(dependencias)):
            raise RuntimeError('Cambió la cadena de dependencias; revisar antes de continuar.')
        anterior = nombre
    return list(MIGRACIONES)


def plan_estatico():
    return {'base': BASE, 'modo': 'SOLO LECTURA: las siguientes operaciones NO se ejecutan',
            'operaciones_propuestas_tras_autorizacion': [f"base.drop_collection('{tabla}')" for tabla in COLECCIONES],
            'recreacion': 'Django debe crear ambas colecciones e índices durante 0015. No crearlas vacías previamente.',
            'migraciones_en_orden': revisar_archivos()}


def permisos_limitados(auth):
    roles = auth.get('authenticatedUserRoles', [])
    privilegios = auth.get('authenticatedUserPrivileges', [])
    acciones = set()
    for privilegio in privilegios:
        if privilegio.get('resource') == {'db': BASE, 'collection': ''}:
            acciones.update(privilegio.get('actions', []))
    requeridas = {'find', 'insert', 'update', 'remove', 'listCollections', 'listIndexes', 'createCollection', 'createIndex', 'dropCollection'}
    return roles == [{'role': 'readWrite', 'db': BASE}] and requeridas <= acciones and bool(privilegios) and all(
        isinstance(p.get('resource'), dict) and set(p['resource']) == {'db', 'collection'}
        and p['resource']['db'] == BASE for p in privilegios)


def inspeccionar(base, auth):
    from bson import BSON
    if base.name != BASE:
        raise RuntimeError('Destino distinto de agrokodit_db; se detiene la inspección.')
    salida = plan_estatico()
    salida['permisos_limitados_a_base_principal'] = permisos_limitados(auth)
    salida['colecciones'] = {}
    huella = hashlib.sha256()
    tablas = set(base.list_collection_names())
    aptas = True
    for tabla in COLECCIONES:
        if tabla not in tablas:
            salida['colecciones'][tabla] = {'existe': False}
            aptas = False
            continue
        total = base[tabla].count_documents({})
        if total > 100:
            raise RuntimeError('El volumen cambió; no se prepara un plan para estos datos sin revisarlos.')
        documentos = sorted(list(base[tabla].find({})), key=lambda d: str(d['_id']))
        indices = sorted(list(base[tabla].list_indexes()), key=lambda i: i['name'])
        metadata = base['__schema__'].find_one({'name': tabla})
        huella.update(BSON.encode({'tabla': tabla, 'documentos': documentos, 'indices': indices, 'metadata': metadata}))
        # Identificar exactamente los documentos sin imprimir nombres ni RUT.
        salida['colecciones'][tabla] = {
            'existe': True, 'cantidad': total, 'documentos': [
                {'_id': str(doc['_id']), 'campos': {k: type(v).__name__ for k, v in doc.items()}} for doc in documentos],
            'indices': [{'nombre': indice['name'], 'claves': list(indice['key'].items()),
                         'unico': indice['name'] == '_id_' or bool(indice.get('unique'))} for indice in indices],
            'tiene_metadatos_djongo': metadata is not None,
        }
        aptas = aptas and total == len(documentos) == 1 and metadata is None and len(indices) == 1 and indices[0]['name'] == '_id_'
    referencias = {}
    for tabla in ('administracion_jornadacuadrilla', 'administracion_bincuadrilla'):
        referencias[tabla] = base[tabla].count_documents({}) if tabla in tablas else 0
    salida['jornadas_y_bines_existentes'] = referencias
    historial = sorted(d['name'] for d in base['django_migrations'].find({'app': 'administracion'}, {'name': 1, '_id': 0}))
    salida['historial_administracion'] = historial
    anteriores = sorted(p.stem for p in (Path(__file__).parent / 'administracion' / 'migrations').glob('*.py')
                        if p.stem[:4].isdigit() and int(p.stem[:4]) <= 10)
    salida['coincide_con_caso_revisado'] = bool(aptas and not any(referencias.values()) and historial and
        historial == anteriores)
    salida['huella_para_comparar_antes_de_autorizar'] = huella.hexdigest()
    salida['referencias_externas'] = buscar_referencias(base)
    salida['coincide_con_caso_revisado'] = salida['coincide_con_caso_revisado'] and not salida['referencias_externas']
    salida['puede_autorizarse_escritura_con_esta_cuenta'] = salida['coincide_con_caso_revisado'] and salida['permisos_limitados_a_base_principal']
    return salida


def identidad(valor):
    from bson import ObjectId
    if isinstance(valor, uuid.UUID):
        return ('uuid', valor.hex)
    if isinstance(valor, ObjectId):
        return ('oid', str(valor))
    if isinstance(valor, str):
        try:
            return ('uuid', uuid.UUID(valor).hex)
        except ValueError:
            if ObjectId.is_valid(valor):
                return ('oid', str(ObjectId(valor)))
    return None


def capturar_ajenas(base):
    """Comparar en memoria; no imprimir contraseñas, nombres ni documentos de otras colecciones."""
    from bson import BSON
    copia, total = {}, 0
    for nombre in sorted(set(base.list_collection_names()) - set(COLECCIONES)):
        documentos = list(islice(base[nombre].find({}), 10001 - total))
        total += len(documentos)
        if total > 10000:
            raise RuntimeError('Demasiados documentos para esta revisión limitada; detenerse.')
        documentos.sort(key=lambda d: str(d['_id']))
        indices = sorted(list(base[nombre].list_indexes()), key=lambda i: i['name'])
        copia[nombre] = {'documentos': documentos, 'indices': indices,
                        'huella': hashlib.sha256(BSON.encode({'documentos': documentos, 'indices': indices})).hexdigest()}
    return copia


def buscar_referencias(base):
    objetivos = set()
    tablas = set(base.list_collection_names())
    for nombre in COLECCIONES:
        if nombre not in tablas:
            continue
        for documento in base[nombre].find({}):
            valores = [documento.get('_id')]
            if nombre == 'administracion_cuadrilla':
                valores.append(documento.get('id'))
            objetivos.update(identidad(valor) for valor in valores if identidad(valor) is not None)
    def rutas(valor, ruta=''):
        if isinstance(valor, dict):
            for clave, contenido in valor.items():
                yield from rutas(contenido, ruta + '.' + clave)
        elif isinstance(valor, list):
            for indice, contenido in enumerate(valor):
                yield from rutas(contenido, ruta + '[' + str(indice) + ']')
        elif identidad(valor) in objetivos:
            yield ruta.lstrip('.')
    referencias = []
    for nombre, datos in capturar_ajenas(base).items():
        for documento in datos['documentos']:
            campos = list(rutas(documento))
            if campos:
                referencias.append({'coleccion': nombre, 'documento_id': str(documento['_id']), 'campos': campos})
    return referencias


def eliminar_incompletas(base, obtener_auth, *, huella, aplicacion_detenida):
    """Sin cascadas, migraciones ni reparaciones: solo dos nombres literales revisados."""
    if not aplicacion_detenida or huella != HUELLA_REVISADA or base.name != BASE:
        raise RuntimeError('Falta la confirmación exacta, la pausa de escrituras o el destino correcto.')
    plan = inspeccionar(base, obtener_auth())
    if not plan['puede_autorizarse_escritura_con_esta_cuenta'] or plan['huella_para_comparar_antes_de_autorizar'] != huella:
        raise RuntimeError('Cambiaron permisos, datos, índices, referencias o historial. No se elimina nada.')
    ajenas = capturar_ajenas(base)
    from bson import BSON
    def cuadrilla_actual():
        return BSON.encode({'documentos': list(base['administracion_cuadrilla'].find({})),
                            'indices': sorted(list(base['administracion_cuadrilla'].list_indexes()), key=lambda i: i['name'])})
    cuadrilla = cuadrilla_actual()
    # Repetir toda la revisión inmediatamente antes de la primera operación.
    repetido = inspeccionar(base, obtener_auth())
    if not repetido['puede_autorizarse_escritura_con_esta_cuenta'] or repetido['huella_para_comparar_antes_de_autorizar'] != huella:
        raise RuntimeError('La segunda comprobación no coincide: detenerse sin eliminar.')
    print('Operación 1/2: eliminar exclusivamente administracion_miembrocuadrilla.', flush=True)
    base.drop_collection('administracion_miembrocuadrilla')
    if ('administracion_miembrocuadrilla' in base.list_collection_names() or cuadrilla_actual() != cuadrilla
            or capturar_ajenas(base) != ajenas or buscar_referencias(base) or not permisos_limitados(obtener_auth())):
        raise RuntimeError('Detenerse: la primera operación quedó parcial o cambió el estado. No se intentará la segunda.')
    print('Operación 2/2: eliminar exclusivamente administracion_cuadrilla.', flush=True)
    base.drop_collection('administracion_cuadrilla')
    if set(COLECCIONES) & set(base.list_collection_names()) or capturar_ajenas(base) != ajenas:
        raise RuntimeError('No se confirmó la conservación del resto de la base. Detenerse sin reintentar.')
    print('Solo las dos colecciones revisadas fueron eliminadas; las demás conservan documentos e índices. Sin ejecutar migraciones.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modos = parser.add_mutually_exclusive_group()
    modos.add_argument('--inspeccionar', action='store_true', help='Conectar y consultar exclusivamente agrokodit_db; nunca escribir.')
    modos.add_argument('--eliminar-incompletas', action='store_true', help='ELIMINA solo las dos colecciones revisadas; exige huella, pausa y permisos limitados.')
    parser.add_argument('--confirmar-huella')
    parser.add_argument('--confirmar-aplicacion-detenida', action='store_true')
    opciones = parser.parse_args()
    if opciones.eliminar_incompletas and (opciones.confirmar_huella != HUELLA_REVISADA or not opciones.confirmar_aplicacion_detenida):
        raise RuntimeError('Faltan confirmaciones explícitas; no se inicia ninguna conexión.')
    if not opciones.inspeccionar and not opciones.eliminar_incompletas:
        print(json.dumps(plan_estatico(), ensure_ascii=True, indent=2))
        return
    # No iniciar Django ni ejecutar ready(), migraciones o consultas ORM de escritura.
    import agrokodit.settings as configuracion
    from pymongo import MongoClient
    destino = configuracion.DATABASES['default']
    if destino.get('NAME') != BASE or destino.get('ENGINE') != 'djongo':
        raise RuntimeError('La configuración no corresponde al destino previsto.')
    cliente = dict(destino['CLIENT'])
    cliente.update(connect=False, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000, socketTimeoutMS=5000)
    with MongoClient(**cliente) as conexion:
        # Igual que Djongo: elegir explícitamente NAME, no la base por defecto de la URI.
        base = conexion[BASE]
        def obtener_auth():
            from urllib.parse import urlsplit, unquote
            respuesta = conexion.admin.command('connectionStatus', showPrivileges=True)
            auth = respuesta.get('authInfo', {})
            esperado = cliente.get('username') or unquote(urlsplit(cliente.get('host', '')).username or '')
            if not esperado or auth.get('authenticatedUsers') != [{'user': esperado, 'db': 'admin'}]:
                raise RuntimeError('No se pudo confirmar la identidad configurada; detenerse.')
            return auth
        if opciones.eliminar_incompletas:
            eliminar_incompletas(base, obtener_auth, huella=opciones.confirmar_huella,
                                 aplicacion_detenida=opciones.confirmar_aplicacion_detenida)
        else:
            print(json.dumps(inspeccionar(base, obtener_auth()), ensure_ascii=True, indent=2))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print('OPERACION DETENIDA: ' + type(error).__name__ + '. Revisar la última fase; si comenzó una eliminación puede haber cambios parciales. No reintentar ni compartir credenciales o URI.')
        raise SystemExit(1)
