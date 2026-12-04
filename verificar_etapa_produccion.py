"""Control de solo lectura antes/después de cada migración normal de Django."""
import argparse
import hashlib
import json
import uuid
from pathlib import Path
from urllib.parse import urlsplit, unquote

from preparar_integracion_produccion import BASE, MIGRACIONES, permisos_limitados, revisar_archivos
from probar_migraciones_atlas import capturar_estado

CONTEOS = {'auth_user': 4, 'administracion_trabajador': 3, 'administracion_predio': 2,
           'administracion_huerto': 4, 'administracion_cuartel': 3,
           'administracion_tarifa': 0, 'administracion_registrocosecha': 0}
NUEVAS = {'administracion_' + nombre for nombre in ('cuadrilla', 'miembrocuadrilla', 'jornadacuadrilla', 'bincuadrilla')}
CAMPOS = {
    'administracion_registrocosecha': {'entrega_uuid': (11, 'string'), 'unidad_aplicada': (11, 'string'),
        'tarifa_aplicada': (11, 'int'), 'registrada_en': (13, 'date'), 'jornada_cuadrilla_id': (15, 'string')},
    'administracion_trabajador': {'ultima_entrega_en': (13, 'date'), 'ultima_entrega_uuid': (13, 'string'), 'qr_uuid': (14, 'string')},
}


def exigir(condicion, mensaje):
    if not condicion:
        raise RuntimeError(mensaje)


def indice_unico(indices, campo):
    return any(list(i['key'].items()) == [(campo, 1)] and i.get('unique') and not i.get('sparse')
               and 'partialFilterExpression' not in i for i in indices)


def comprobar(base, auth, etapa):
    from bson import BSON
    from copy import deepcopy
    revisar_archivos()
    exigir(base.name == BASE and permisos_limitados(auth), 'Destino o privilegios incompatibles.')
    exigir(etapa in range(10, 16), 'Etapa no permitida.')
    copia = capturar_estado(base)
    exigir(set(CONTEOS) | {'__schema__', 'django_migrations'} <= set(copia), 'Faltan colecciones anteriores.')
    esperadas = sorted(p.stem for p in (Path(__file__).parent / 'administracion' / 'migrations').glob('*.py')
                       if p.stem[:4].isdigit() and int(p.stem[:4]) <= etapa)
    historial = sorted(d['name'] for d in copia['django_migrations']['documentos'] if d.get('app') == 'administracion')
    exigir(historial == esperadas, 'El historial no coincide con la etapa solicitada; detenerse sin reparar.')
    for tabla, cantidad in CONTEOS.items():
        exigir(len(copia[tabla]['documentos']) == cantidad, 'Cambiaron los conteos ficticios revisados; revisar antes de continuar.')
    metadata = {d['name']: d for d in copia['__schema__']['documentos']}
    for tabla, campos in CAMPOS.items():
        exigir(tabla in metadata, 'Faltan metadatos anteriores.')
        for campo, (numero, tipo) in campos.items():
            descriptor = metadata[tabla].get('fields', {}).get(campo)
            exigir((descriptor is not None) == (etapa >= numero), 'Los metadatos indican una etapa parcial o inesperada.')
            if etapa >= numero:
                exigir(descriptor.get('type_code') == tipo, 'Un campo nuevo tiene un tipo incompatible.')
            for documento in copia[tabla]['documentos']:
                exigir((campo in documento) == (etapa >= numero), 'Los documentos indican una operación parcial.')
                if etapa >= numero and campo != 'qr_uuid':
                    exigir(documento[campo] is None, 'Un control histórico dejó de ser NULL antes de terminar la integración.')
    if etapa >= 11:
        exigir(indice_unico(copia['administracion_registrocosecha']['indices'], 'entrega_uuid'), 'Falta el índice único de entregas.')
    if etapa >= 14:
        valores = [d.get('qr_uuid') for d in copia['administracion_trabajador']['documentos']]
        exigir(all(isinstance(v, uuid.UUID) and v.version == 4 for v in valores) and len(set(valores)) == len(valores), 'QR ausentes o duplicados.')
        exigir(indice_unico(copia['administracion_trabajador']['indices'], 'qr_uuid'), 'Falta el índice único QR.')
    exigir((set(copia) & NUEVAS) == (NUEVAS if etapa == 15 else set()), 'Hay colecciones nuevas parciales o inesperadas.')
    exigir((set(metadata) & NUEVAS) == (NUEVAS if etapa == 15 else set()), 'Hay metadatos de cuadrillas parciales.')
    for tabla in NUEVAS if etapa == 15 else ():
        exigir(not copia[tabla]['documentos'], 'Entraron datos de cuadrillas antes de terminar la integración.')
        campo = 'trabajador_id' if tabla.endswith('miembrocuadrilla') else 'id'
        exigir(indice_unico(copia[tabla]['indices'], campo), 'Falta una clave única de las cuadrillas nuevas.')
    # Huellas sin datos personales: retirar únicamente los campos/índices añadidos
    # por estas migraciones para comparar los documentos e índices anteriores.
    huella = hashlib.sha256()
    for tabla in sorted(CONTEOS):
        datos = deepcopy(copia[tabla])
        campos = CAMPOS.get(tabla, {})
        for documento in datos['documentos']:
            for campo in campos:
                documento.pop(campo, None)
        datos['documentos'].sort(key=lambda d: str(d['_id']))
        datos['indices'] = [i for i in datos['indices'] if not any(columna in campos for columna in i['key'])]
        anterior = deepcopy(metadata[tabla])
        for campo in campos:
            anterior.get('fields', {}).pop(campo, None)
        huella.update(BSON.encode({'tabla': tabla, 'datos': datos, 'metadata': anterior}))
    filas_protegidas = {}
    indices_protegidos = {}
    for tabla in set(copia) - NUEVAS - {'__schema__'}:
        filas = {}
        for original in copia[tabla]['documentos']:
            documento = deepcopy(original)
            # Django agrega un registro de historial por migración y puede crear
            # permisos/content types nuevos. Las filas anteriores deben conservarse.
            if tabla == 'django_migrations' and documento.get('app') == 'administracion' and documento.get('name') in MIGRACIONES:
                continue
            for campo in CAMPOS.get(tabla, {}):
                documento.pop(campo, None)
            filas[str(documento['_id'])] = hashlib.sha256(BSON.encode(documento)).hexdigest()
        filas_protegidas[tabla] = filas
    for tabla in set(copia) - NUEVAS:
        indices_protegidos[tabla] = copia[tabla]['indices']
    return {'base': BASE, 'etapa_verificada': f'{etapa:04d}', 'conteos': CONTEOS,
            'huella_datos_e_indices_anteriores': huella.hexdigest(),
            'filas_protegidas': filas_protegidas, 'indices_protegidos': indices_protegidos,
            'siguiente': MIGRACIONES[etapa - 10] if etapa < 15 else 'Integración completa; validar interfaz sin introducir datos antes de este control final.'}


def verificar_referencia(resultado, ruta):
    referencia = json.loads(Path(ruta).read_text(encoding='utf-8'))
    exigir(referencia.get('base') == BASE and referencia.get('etapa_verificada') == '0010'
           and referencia.get('huella_datos_e_indices_anteriores') == resultado['huella_datos_e_indices_anteriores'],
           'Los datos o índices anteriores no coinciden con la referencia; detenerse.')
    for tabla, filas in referencia.get('filas_protegidas', {}).items():
        exigir(tabla in resultado['filas_protegidas'] and all(
            resultado['filas_protegidas'][tabla].get(clave) == huella for clave, huella in filas.items()),
            'Se modificó o eliminó una fila anterior; detenerse.')
    for tabla, indices in referencia.get('indices_protegidos', {}).items():
        exigir(tabla in resultado['indices_protegidos'] and all(i in resultado['indices_protegidos'][tabla] for i in indices),
               'Se modificó o eliminó un índice anterior; detenerse.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--esperada', required=True, choices=[f'{i:04d}' for i in range(10, 16)])
    parser.add_argument('--guardar-referencia', help='Archivo local NUEVO con conteos/huellas; no contiene documentos ni contraseñas.')
    parser.add_argument('--referencia', help='Comparar con el archivo generado antes de 0011.')
    args = parser.parse_args()
    exigir(not (args.guardar_referencia and args.referencia), 'No combinar creación y comparación de referencia.')
    exigir(args.esperada == '0010' or bool(args.referencia), 'Después de 0010 es obligatorio comparar la referencia original.')
    exigir(not args.guardar_referencia or args.esperada == '0010', 'La referencia debe capturarse antes de 0011.')
    exigir(not args.guardar_referencia or not Path(args.guardar_referencia).exists(), 'No sobrescribir la referencia existente.')
    import agrokodit.settings as config
    from pymongo import MongoClient
    destino = config.DATABASES['default']
    exigir(destino.get('NAME') == BASE and destino.get('ENGINE') == 'djongo', 'Configuración inesperada.')
    opciones = dict(destino['CLIENT'])
    usuario = opciones.get('username') or unquote(urlsplit(opciones.get('host', '')).username or '')
    opciones.update(connect=False, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000, socketTimeoutMS=5000)
    with MongoClient(**opciones) as cliente:
        auth = cliente.admin.command('connectionStatus', showPrivileges=True).get('authInfo', {})
        exigir(bool(usuario) and auth.get('authenticatedUsers') == [{'user': usuario, 'db': 'admin'}], 'Identidad inesperada.')
        resultado = comprobar(cliente[BASE], auth, int(args.esperada))
    if args.referencia:
        verificar_referencia(resultado, args.referencia)
    if args.guardar_referencia:
        # Escritura exclusivamente local, con modo exclusivo para no reemplazar archivos.
        with Path(args.guardar_referencia).open('x', encoding='utf-8') as archivo:
            json.dump(resultado, archivo, ensure_ascii=True, indent=2)
    print(json.dumps({k: v for k, v in resultado.items() if k not in ('filas_protegidas', 'indices_protegidos')}, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print('VERIFICACION DETENIDA: ' + type(error).__name__ + '. Revisar historial y estructura sin reintentar migraciones ni compartir credenciales.')
        raise SystemExit(1)
