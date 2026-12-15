"""Catálogo automático inmutable; la clave se emite solo desde este servicio."""
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation
from bson import ObjectId

from django.core.exceptions import ValidationError
from django.db import connections, transaction
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

CAMPO = 'clave_automatica'
INDICE = 'tarifa_auto_clave_unica'
PARCIAL = {CAMPO: {'$type': 'string'}}
UNIDADES = {'KG': 'kilo', 'CAPACHO': 'capacho', 'CAJA': 'caja', 'BIN': 'bin'}
_emision = ContextVar('emision_tarifa_automatica', default=False)


def precio_entero(valor):
    if valor is None or isinstance(valor, bool):
        raise ValidationError('Indica un precio válido en pesos enteros.')
    try:
        numero = Decimal(str(valor))
        if not numero.is_finite() or numero != numero.to_integral_value() or not 0 <= numero <= 2147483647:
            raise InvalidOperation
        return int(numero)
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError('El precio debe ser un número entero de pesos, sin fracciones.') from None


def datos_tarifa(huerto_id, unidad, precio):
    if isinstance(huerto_id, ObjectId):
        identidad = 'v2:o{}'.format(huerto_id)
    elif isinstance(huerto_id, int) and not isinstance(huerto_id, bool) and 0 < huerto_id <= 9223372036854775807:
        identidad = 'v1:h{}'.format(huerto_id)
    else:
        raise ValidationError('La tarifa necesita un huerto y una unidad válidos.')
    if not isinstance(unidad, str) or unidad not in UNIDADES:
        raise ValidationError('La tarifa necesita un huerto y una unidad válidos.')
    precio = precio_entero(precio)
    return {CAMPO: '{}:u{}:p{}:a0'.format(identidad, unidad, precio),
            'nombre': 'Cosecha huerto {} · {}'.format(huerto_id, unidad),
            'tipo_unidad': UNIDADES[unidad], 'precio': precio, 'activa': False}


def comprobar_estructura(alias='default'):
    """Solo lecturas. No inicializa ni repara el catálogo desde una entrega."""
    from .models import Tarifa
    conexion = connections[alias]
    if conexion.vendor not in ('djongo', 'mongodb'):
        return None
    conexion.ensure_connection()
    base = conexion.database if conexion.vendor == 'mongodb' else conexion.connection
    if base.name != conexion.settings_dict['NAME'] or Tarifa._meta.db_table not in base.list_collection_names():
        raise ValidationError('No se pudo verificar el catálogo de tarifas. Conserva la entrega.')
    indice = next((i for i in base[Tarifa._meta.db_table].list_indexes() if i['name'] == INDICE), None)
    meta = base['__schema__'].find_one({'name': Tarifa._meta.db_table}) if conexion.vendor == 'djongo' else None
    if (not indice or list(indice['key'].items()) != [(CAMPO, 1)] or indice.get('unique') is not True
            or indice.get('sparse', False) or indice.get('partialFilterExpression') != PARCIAL
            or indice.get('collation', {}).get('locale', 'simple') != 'simple'
            or (conexion.vendor == 'djongo' and (not meta or meta.get('fields', {}).get(CAMPO) != {'type_code': 'string'}))):
        raise ValidationError('Falta verificar la actualización de tarifas. La entrega no se confirmó; conserva su UUID.')
    return base if conexion.vendor == 'djongo' else None


def _modelo(documento, datos, alias):
    from .models import Tarifa
    identificador = (documento or {}).get(Tarifa._meta.pk.column)
    id_valido = (isinstance(identificador, ObjectId) if Tarifa._meta.pk.get_internal_type() == 'ObjectIdAutoField'
                 else isinstance(identificador, int) and not isinstance(identificador, bool) and identificador > 0)
    if (documento is None or any(documento.get(k) != v for k, v in datos.items())
            or documento.get('activa') is not False
            or not isinstance(documento.get('precio'), int) or isinstance(documento.get('precio'), bool)
            or not id_valido):
        raise ValidationError('La tarifa guardada no coincide. Conserva la entrega y solicita revisión del catálogo.')
    campos = list(Tarifa._meta.concrete_fields)
    return Tarifa.from_db(alias, [f.attname for f in campos], [documento.get(f.column) for f in campos])


def obtener_tarifa_automatica(*, huerto_id, unidad, precio, alias='default'):
    from .models import Tarifa
    datos = datos_tarifa(huerto_id, unidad, precio)
    base = comprobar_estructura(alias)
    if base is None:
        # La restricción persistente protege la clave; usar la transacción del motor.
        atomic = transaction.atomic
        if connections[alias].vendor == 'mongodb':
            from django_mongodb_backend.transaction import atomic
        token = _emision.set(True)
        try:
            with atomic(using=alias):
                tarifa, creada = Tarifa.objects.using(alias).get_or_create(
                    clave_automatica=datos[CAMPO], defaults={k: v for k, v in datos.items() if k != CAMPO})
        finally:
            _emision.reset(token)
        _modelo({f.column: getattr(tarifa, f.attname) for f in Tarifa._meta.concrete_fields}, datos, alias)
        return tarifa, creada
    tabla = Tarifa._meta.db_table
    documento = base[tabla].find_one({CAMPO: datos[CAMPO]})
    if documento is not None:
        return _modelo(documento, datos, alias), False
    mayor = base[tabla].find_one({}, {'id': 1}, sort=[('id', -1)])
    meta = base['__schema__'].find_one({'name': tabla})
    auto = (meta or {}).get('auto', {})
    if (auto.get('field_names') != ['id'] or not isinstance(auto.get('seq'), int)
            or isinstance(auto.get('seq'), bool) or auto['seq'] < 0
            or (mayor and (not isinstance(mayor.get('id'), int) or isinstance(mayor.get('id'), bool) or mayor['id'] > auto['seq']))):
        raise ValidationError('El contador de tarifas requiere revisión. Conserva la entrega.')
    meta = base['__schema__'].find_one_and_update({'name': tabla, 'auto.field_names': ['id']},
        {'$inc': {'auto.seq': 1}}, return_document=ReturnDocument.AFTER)
    if meta is None:
        raise ValidationError('No se pudo reservar la tarifa. Conserva la entrega.')
    try:
        respuesta = base[tabla].update_one({CAMPO: datos[CAMPO]},
            {'$setOnInsert': dict(datos, id=meta['auto']['seq'])}, upsert=True)
        creada = respuesta.upserted_id is not None
    except DuplicateKeyError as error:
        if (error.details or {}).get('keyPattern') != {CAMPO: 1}:
            raise
        creada = False
    return _modelo(base[tabla].find_one({CAMPO: datos[CAMPO]}), datos, alias), creada


def proteger_guardado(objeto, alias):
    """Las tarifas manuales conservan su funcionamiento; las automáticas no se editan."""
    from .models import Tarifa
    clave = objeto.clave_automatica
    anterior = Tarifa.objects.using(alias).filter(pk=objeto.pk).first() if objeto.pk is not None else None
    if anterior and anterior.clave_automatica is not None:
        campos = ('id', 'nombre', 'tipo_unidad', 'precio', 'activa', CAMPO)
        if any(getattr(anterior, k) != getattr(objeto, k) for k in campos):
            raise ValidationError('Las tarifas automáticas son históricas e inmutables. Cambia la tarifa del huerto para nuevas entregas.')
        return
    if clave not in (None, ''):
        if anterior or not _emision.get():
            raise ValidationError('Solo el servicio de cosechas puede emitir una clave automática.')
        # También validar la carga antes de una creación SQL autorizada.
        import re
        coincidencia = re.fullmatch(r'(?:v1:h([1-9][0-9]*)|v2:o([0-9a-f]{24})):u(KG|CAPACHO|CAJA|BIN):p([0-9]+):a0', clave)
        if not coincidencia:
            raise ValidationError('Clave automática no válida.')
        huerto_id = int(coincidencia[1]) if coincidencia[1] else ObjectId(coincidencia[2])
        datos = datos_tarifa(huerto_id, coincidencia[3], int(coincidencia[4]))
        if any(getattr(objeto, k) != v for k, v in datos.items()) or objeto.activa is not False:
            raise ValidationError('Los datos no coinciden con la clave automática.')
    else:
        objeto.clave_automatica = None


def auditar_catalogo(alias='default'):
    """Auditoría de solo lectura; no atribuye origen a filas sin clave."""
    import re
    from .models import Tarifa
    conexion = connections[alias]
    conexion.ensure_connection()
    base = conexion.connection
    coleccion = base[Tarifa._meta.db_table]
    duplicadas = list(coleccion.aggregate([{'$match': {CAMPO: {'$type': 'string'}}},
        {'$group': {'_id': '$' + CAMPO, 'cantidad': {'$sum': 1}, 'ids': {'$push': '$id'}}},
        {'$match': {'cantidad': {'$gt': 1}}}]))
    equivalentes = list(coleccion.aggregate([
        {'$match': {'$expr': {'$and': [
            {'$eq': [{'$type': '$nombre'}, 'string']},
            {'$eq': [{'$type': '$tipo_unidad'}, 'string']},
            {'$eq': [{'$type': '$activa'}, 'bool']}, {'$eq': ['$activa', False]},
            {'$in': [{'$type': '$precio'}, ['int', 'long', 'double', 'decimal']]},
        ]}}},
        {'$group': {'_id': {'nombre': '$nombre', 'unidad': '$tipo_unidad', 'precio': '$precio'},
                    'cantidad': {'$sum': 1}, 'ids': {'$push': '$id'}}},
        {'$match': {'cantidad': {'$gt': 1}}},
    ]))
    tipos = list(coleccion.aggregate([{'$group': {'_id': {k: {'$type': '$' + k}
        for k in ('nombre', 'tipo_unidad', 'precio', 'activa', CAMPO)}, 'cantidad': {'$sum': 1}}}]))
    incoherentes, legadas = [], 0
    for documento in coleccion.find({}, {'_id': 0}):
        valor = documento.get(CAMPO)
        if valor is None:
            legadas += 1
            continue
        coincidencia = re.fullmatch(r'v1:h([1-9][0-9]*):u(KG|CAPACHO|CAJA|BIN):p([0-9]+):a0', valor) if isinstance(valor, str) else None
        try:
            if not coincidencia:
                raise ValidationError('Clave no válida')
            _modelo(documento, datos_tarifa(int(coincidencia[1]), coincidencia[2], int(coincidencia[3])), alias)
        except (ValidationError, KeyError):
            incoherentes.append(documento.get('id'))
    return {'tipos': tipos, 'claves_repetidas': duplicadas, 'tuplas_legadas_equivalentes': equivalentes,
            'ids_incoherentes': incoherentes, 'legadas_sin_clave': legadas}
