"""Añade identidad al catálogo futuro. No clasifica ni rellena tarifas antiguas."""
import re
from copy import deepcopy

from django.db import migrations, models

CAMPO = 'clave_automatica'
INDICE = 'tarifa_auto_clave_unica'
PARCIAL = {CAMPO: {'$type': 'string'}}
UNIDADES = {'KG': 'kilo', 'CAPACHO': 'capacho', 'CAJA': 'caja', 'BIN': 'bin'}


def _indice_correcto(indice):
    return (list(indice['key'].items()) == [(CAMPO, 1)] and indice.get('unique') is True
            and not indice.get('sparse', False) and indice.get('partialFilterExpression') == PARCIAL
            and indice.get('collation', {}).get('locale', 'simple') == 'simple')


def preparar(apps, schema_editor):
    conexion = schema_editor.connection
    Tarifa = apps.get_model('administracion', 'Tarifa')
    if conexion.vendor != 'djongo':
        # Rama SQL útil en pruebas; no se ejecuta ALTER en MongoDB.
        estado_campo = models.CharField(max_length=100, null=True, blank=True, editable=False)
        estado_campo.set_attributes_from_name(CAMPO)
        if CAMPO not in {f.name for f in Tarifa._meta.fields}:
            Tarifa.add_to_class(CAMPO, estado_campo)
        estado_campo = Tarifa._meta.get_field(CAMPO)
        schema_editor.add_field(Tarifa, estado_campo)
        schema_editor.add_constraint(Tarifa, models.UniqueConstraint(fields=[CAMPO],
            condition=models.Q(clave_automatica__isnull=False), name=INDICE))
        return
    conexion.ensure_connection()
    base = conexion.connection
    tabla = Tarifa._meta.db_table
    if base.name != conexion.settings_dict['NAME'] or not {tabla, '__schema__'}.issubset(base.list_collection_names()):
        raise RuntimeError('Destino o colección de tarifas no verificados.')
    coleccion = base[tabla]
    metas = list(base['__schema__'].find({'name': tabla}))
    if len(metas) != 1:
        raise RuntimeError('Se requiere una sola entrada de metadatos de tarifas.')
    meta = metas[0]
    antiguos = {f.column: {'type_code': f.db_type(conexion)}
                for f in Tarifa._meta.concrete_fields if f.column != CAMPO}
    # Perfiles históricos expresos: 0003 creó BigAutoField (long) y 0004
    # declaró AutoField (int). Solo varía este descriptor; nada más se tolera.
    perfiles = [dict(antiguos, id={'type_code': tipo}) for tipo in ('int', 'long')]
    originales = meta.get('fields', {})
    anteriores = {k: v for k, v in originales.items() if k != CAMPO}
    if (anteriores not in perfiles or
            (CAMPO in originales and originales[CAMPO] != {'type_code': 'string'})):
        raise RuntimeError('Metadatos anteriores inesperados; detener sin reparar.')
    # Conservar la descripción observada, no reconstruirla desde el modelo.
    nuevos = deepcopy(originales)
    nuevos[CAMPO] = {'type_code': 'string'}
    auto = meta.get('auto', {})
    mayor = coleccion.find_one({}, {'id': 1}, sort=[('id', -1)])
    if (auto.get('field_names') != ['id'] or not isinstance(auto.get('seq'), int)
            or isinstance(auto.get('seq'), bool) or auto['seq'] < 0
            or (mayor and (not isinstance(mayor.get('id'), int) or isinstance(mayor.get('id'), bool) or mayor['id'] > auto['seq']))):
        raise RuntimeError('Contador de tarifas no compatible; no se modifica.')
    previos = list(coleccion.list_indexes())
    if not any(list(i['key'].items()) == [('id', 1)] and i.get('unique')
               and not i.get('sparse') and 'partialFilterExpression' not in i for i in previos):
        raise RuntimeError('Falta el índice único anterior de tarifas.')
    existentes = [i for i in previos if i['name'] == INDICE or list(i['key'].items()) == [(CAMPO, 1)]]
    if existentes and (len(existentes) != 1 or existentes[0]['name'] != INDICE or not _indice_correcto(existentes[0])):
        raise RuntimeError('Existe un índice de clave diferente. No se sustituye automáticamente.')
    repetidas = list(coleccion.aggregate([{'$match': {CAMPO: {'$type': 'string'}}},
        {'$group': {'_id': '$' + CAMPO, 'n': {'$sum': 1}}}, {'$match': {'n': {'$gt': 1}}}, {'$limit': 1}]))
    if repetidas:
        raise RuntimeError('Hay claves automáticas repetidas; no se fusionan.')
    for documento in coleccion.find({CAMPO: {'$exists': True}}, {'_id': 0}):
        valor = documento.get(CAMPO)
        if valor is None:
            continue
        patron = re.fullmatch(r'v1:h([1-9][0-9]*):u(KG|CAPACHO|CAJA|BIN):p([0-9]+):a0', valor) if isinstance(valor, str) else None
        if not patron:
            raise RuntimeError('Clave anterior no válida. Requiere revisión sin correcciones automáticas.')
        huerto, unidad, precio = int(patron[1]), patron[2], int(patron[3])
        if (huerto > 9223372036854775807 or precio > 2147483647
                or valor != 'v1:h{}:u{}:p{}:a0'.format(huerto, unidad, precio)
                or documento.get('nombre') != 'Cosecha huerto {} · {}'.format(huerto, unidad)
                or documento.get('tipo_unidad') != UNIDADES[unidad]
                or not isinstance(documento.get('precio'), int) or isinstance(documento.get('precio'), bool)
                or documento['precio'] != precio or documento.get('activa') is not False):
            raise RuntimeError('Clave anterior incompatible con sus datos. No se modifica.')
    # Orden deliberado: índice primero, metadatos después. El servicio exige ambos.
    if not existentes:
        coleccion.create_index([(CAMPO, 1)], name=INDICE, unique=True,
            partialFilterExpression=PARCIAL, collation={'locale': 'simple'})
    actuales = {i['name']: i for i in coleccion.list_indexes()}
    if not _indice_correcto(actuales[INDICE]) or any(actuales.get(i['name']) != i for i in previos):
        raise RuntimeError('No se verificó el índice nuevo o un índice anterior cambió.')
    cambio = base['__schema__'].update_one({'_id': meta['_id'], 'fields': meta['fields'], 'auto': auto},
        {'$set': {'fields.' + CAMPO: {'type_code': 'string'}}})
    if cambio.matched_count != 1:
        raise RuntimeError('Los metadatos o el contador cambiaron. Detener y revisar la etapa parcial.')
    final = base['__schema__'].find_one({'_id': meta['_id']})
    esperado = dict(meta, fields=nuevos)
    if final != esperado:
        raise RuntimeError('La verificación de metadatos no coincide; no se revierte automáticamente.')


class Migration(migrations.Migration):
    atomic = False
    dependencies = [('administracion', '0019_invitacion_trabajador')]
    operations = [migrations.SeparateDatabaseAndState(
        database_operations=[migrations.RunPython(preparar)],
        state_operations=[
            migrations.AddField(model_name='tarifa', name=CAMPO,
                field=models.CharField(max_length=100, null=True, blank=True, editable=False)),
            migrations.AddConstraint(model_name='tarifa', constraint=models.UniqueConstraint(
                fields=[CAMPO], condition=models.Q(clave_automatica__isnull=False), name=INDICE)),
        ],
    )]
