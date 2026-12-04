"""Candidata EXCLUSIVA del ensayo. No se importa desde la aplicación habitual.

Campo propuesto: clave_automatica nullable. Se prueba sin modificar models.py.
El ejecutor propietario verifica además PID, carpeta, topología y bloquea red externa.
"""
import re

from django.core.exceptions import ValidationError
from django.db import connection
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

CAMPO = 'clave_automatica'
INDICE = 'tarifa_auto_clave_unica'
PARCIAL = {CAMPO: {'$type': 'string'}}
UNIDADES = {'KG': 'kilo', 'CAPACHO': 'capacho', 'CAJA': 'caja', 'BIN': 'bin'}


def exigir_aislamiento(base):
    if (not base.name.startswith('agrokodit_asignacion_')
            or base.client.address[0] != '127.0.0.1'):
        raise RuntimeError('Candidata bloqueada: solo admite la instancia desechable del ejecutor.')
    # Django mantiene una conexión independiente por hilo, también en el ensayo.
    if (connection.vendor != 'djongo' or connection.settings_dict.get('NAME') != base.name
            or connection.settings_dict.get('CLIENT', {}).get('host') != '127.0.0.1'
            or connection.settings_dict.get('CLIENT', {}).get('port') != base.client.address[1]):
        raise RuntimeError('La configuración del hilo no corresponde al ensayo.')
    connection.ensure_connection()
    if (connection.connection.name != base.name
            or connection.client_connection.address != base.client.address):
        raise RuntimeError('Candidata bloqueada: solo admite la instancia desechable del ejecutor.')


def clave(huerto_id, unidad, precio):
    # No convertir NULL, bool, fracciones ni unidades desconocidas a valores válidos.
    if (not isinstance(huerto_id, int) or isinstance(huerto_id, bool) or not 0 < huerto_id <= 9223372036854775807
            or not isinstance(unidad, str) or unidad not in UNIDADES
            or not isinstance(precio, int) or isinstance(precio, bool) or not 0 <= precio <= 2147483647):
        raise ValidationError('La tarifa automática necesita huerto, unidad y precio válidos.')
    return 'v1:h{}:u{}:p{}:a0'.format(huerto_id, unidad, precio)


def esperado(huerto_id, unidad, precio):
    return {CAMPO: clave(huerto_id, unidad, precio),
            'nombre': 'Cosecha huerto {} · {}'.format(huerto_id, unidad),
            'tipo_unidad': UNIDADES[unidad], 'precio': precio, 'activa': False}


def _modelo(documento, datos):
    from administracion.models import Tarifa
    if (documento is None or any(documento.get(k) != v for k, v in datos.items())
            or documento.get('activa') is not False
            or not isinstance(documento.get('precio'), int) or isinstance(documento.get('precio'), bool)
            or not isinstance(documento.get('id'), int) or isinstance(documento.get('id'), bool)
            or documento['id'] <= 0):
        raise ValidationError('La tarifa guardada no coincide. Conserva la entrega y solicita revisión del catálogo.')
    campos = list(Tarifa._meta.concrete_fields)
    return Tarifa.from_db(connection.alias, [f.attname for f in campos], [documento[f.column] for f in campos])


def comprobar_indice(base):
    exigir_aislamiento(base)
    from administracion.models import Tarifa
    indice = next((i for i in base[Tarifa._meta.db_table].list_indexes() if i['name'] == INDICE), None)
    if (not indice or list(indice['key'].items()) != [(CAMPO, 1)] or indice.get('unique') is not True
            or indice.get('sparse', False) or indice.get('partialFilterExpression') != PARCIAL
            or indice.get('collation', {}).get('locale', 'simple') != 'simple'):
        raise ValidationError('Falta verificar el índice del catálogo. La entrega no se confirmó; conserva su UUID.')


def obtener(base, *, huerto_id, unidad, precio):
    """Upsert único persistente, no «existe + crear» ni una transacción supuesta."""
    comprobar_indice(base)
    from administracion.models import Tarifa
    tabla = Tarifa._meta.db_table
    datos = esperado(huerto_id, unidad, precio)
    documento = base[tabla].find_one({CAMPO: datos[CAMPO]})
    if documento is not None:
        return _modelo(documento, datos), False
    # Leer primero el mayor id y después el contador evita diagnosticar como
    # atrasado un contador que otra solicitud acaba de avanzar legítimamente.
    mayor = base[tabla].find_one({}, {'id': 1}, sort=[('id', -1)])
    meta = base['__schema__'].find_one({'name': tabla})
    auto = (meta or {}).get('auto', {})
    if (auto.get('field_names') != ['id'] or not isinstance(auto.get('seq'), int)
            or isinstance(auto.get('seq'), bool) or auto['seq'] < 0):
        raise ValidationError('El contador de tarifas requiere revisión. No se confirmó la entrega.')
    if mayor and (not isinstance(mayor.get('id'), int) or isinstance(mayor.get('id'), bool) or mayor['id'] > auto['seq']):
        raise ValidationError('El contador de tarifas está atrasado. No se confirmó la entrega.')
    meta = base['__schema__'].find_one_and_update({'name': tabla, 'auto.field_names': ['id']},
        {'$inc': {'auto.seq': 1}}, return_document=ReturnDocument.AFTER)
    if meta is None:
        raise ValidationError('No se pudo reservar la tarifa. Conserva la entrega para revisión.')
    # Como con el ORM, el contador puede tener huecos. Nunca se decrementa ni recicla.
    nuevo = dict(datos, id=meta['auto']['seq'])
    try:
        respuesta = base[tabla].update_one({CAMPO: datos[CAMPO]}, {'$setOnInsert': nuevo}, upsert=True)
        creada = respuesta.upserted_id is not None
    except DuplicateKeyError as error:
        # Resolver solo una colisión de ESTA clave, no la de id u otro índice.
        if (error.details or {}).get('keyPattern') != {CAMPO: 1}:
            raise
        creada = False
    documento = base[tabla].find_one({CAMPO: datos[CAMPO]})
    return _modelo(documento, datos), creada


def auditar(base):
    """Solo lecturas. Los nombres parecidos NO prueban el origen automático."""
    exigir_aislamiento(base)
    from administracion.models import Tarifa
    coleccion = base[Tarifa._meta.db_table]
    tipos = list(coleccion.aggregate([{'$group': {'_id': {
        k: {'$type': '$' + k} for k in ('nombre', 'tipo_unidad', 'precio', 'activa', CAMPO)},
        'cantidad': {'$sum': 1}}}]))
    grupos = list(coleccion.aggregate([
        {'$group': {'_id': {k: {'valor': '$' + k, 'tipo': {'$type': '$' + k}}
                          for k in ('nombre', 'tipo_unidad', 'precio', 'activa')},
                    'cantidad': {'$sum': 1}, 'ids': {'$push': '$id'}}},
        {'$match': {'cantidad': {'$gt': 1}}}]))
    claves = list(coleccion.aggregate([{'$match': {CAMPO: {'$type': 'string'}}},
        {'$group': {'_id': '$' + CAMPO, 'cantidad': {'$sum': 1}, 'ids': {'$push': '$id'}}},
        {'$match': {'cantidad': {'$gt': 1}}}]))
    # MongoDB compara números por su valor, incluso int/long/double. No usar
    # solamente la agrupación por tipos para detectar las colisiones reales.
    equivalentes = list(coleccion.aggregate([
        {'$match': {'$expr': {'$and': [
            {'$eq': [{'$type': '$nombre'}, 'string']},
            {'$eq': [{'$type': '$tipo_unidad'}, 'string']},
            {'$eq': [{'$type': '$activa'}, 'bool']}, {'$eq': ['$activa', False]},
            {'$in': [{'$type': '$precio'}, ['int', 'long', 'double', 'decimal']]},
        ]}}},
        {'$group': {'_id': {'nombre': '$nombre', 'tipo_unidad': '$tipo_unidad', 'precio': '$precio'},
                    'cantidad': {'$sum': 1}, 'ids': {'$push': '$id'}}},
        {'$match': {'cantidad': {'$gt': 1}}},
    ]))
    ambiguas = 0
    incoherentes = 0
    for documento in coleccion.find({}, {'_id': 0, 'id': 1, 'nombre': 1, 'tipo_unidad': 1,
                                         'precio': 1, 'activa': 1, CAMPO: 1}):
        valor = documento.get(CAMPO)
        if valor is None:
            nombre = documento.get('nombre')
            if isinstance(nombre, str) and re.fullmatch(r'Cosecha huerto [1-9][0-9]* · (KG|CAPACHO|CAJA|BIN)', nombre):
                ambiguas += 1
            continue
        coincidencia = re.fullmatch(r'v1:h([1-9][0-9]*):u(KG|CAPACHO|CAJA|BIN):p([0-9]+):a0', valor) if isinstance(valor, str) else None
        if not coincidencia:
            incoherentes += 1
            continue
        try:
            _modelo(documento, esperado(int(coincidencia[1]), coincidencia[2], int(coincidencia[3])))
        except (ValidationError, KeyError):
            incoherentes += 1
    return {'tipos': tipos, 'tuplas_repetidas_con_tipos': grupos,
            'equivalentes_lookup_actual': equivalentes, 'claves_repetidas': claves,
            'origen_ambiguo_sin_clave': ambiguas, 'claves_incoherentes': incoherentes}
