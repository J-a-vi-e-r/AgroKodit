import uuid

from django.db import migrations, models
from django.db.migrations.state import ProjectState


def preparar_qr(apps, schema_editor):
    """Inicialización reanudable sin ALTER ni reemplazo de identidades existentes."""
    conexion = schema_editor.connection
    Trabajador = apps.get_model('administracion', 'Trabajador')
    tabla = Trabajador._meta.db_table
    if conexion.vendor == 'djongo':
        conexion.ensure_connection()
        base = conexion.connection
        esquema = base['__schema__'].find_one({'name': tabla})
        if esquema is None or tabla not in base.list_collection_names():
            raise RuntimeError('Falta el esquema previo de trabajadores.')
        descriptor = esquema.get('fields', {}).get('qr_uuid')
        if descriptor is not None and descriptor.get('type_code') != 'string':
            raise RuntimeError('Los metadatos del identificador QR son incompatibles.')
        coleccion = base[tabla]
        vistos = set()
        # Djongo 1.3.7 declara UUID nativo: usar el mismo valor que envía su ORM.
        # PyMongo lo codifica como UUID BSON según las opciones de esta conexión.
        for documento in coleccion.find({}, {'qr_uuid': 1}):
            valor = documento.get('qr_uuid')
            if valor is None:
                continue
            try:
                valido = isinstance(valor, uuid.UUID) and valor.version == 4
            except (ValueError, TypeError, AttributeError):
                valido = False
            if not valido or valor in vistos:
                raise RuntimeError('Hay identificadores QR inválidos o duplicados; no se modificarán.')
            vistos.add(valor)
        for indice in coleccion.index_information().values():
            if indice.get('key') == [('qr_uuid', 1)] and not (
                indice.get('unique') and not indice.get('sparse') and not indice.get('partialFilterExpression')
            ):
                raise RuntimeError('Existe un índice QR incompatible; requiere revisión manual.')
        for documento in coleccion.find({'qr_uuid': None}, {'_id': 1}):
            nuevo = uuid.uuid4()
            for intento in range(100):
                if nuevo not in vistos:
                    break
                nuevo = uuid.uuid4()
            else:
                raise RuntimeError('No se pudo generar un identificador QR libre.')
            resultado = coleccion.update_one({'_id': documento['_id'], 'qr_uuid': None}, {'$set': {'qr_uuid': nuevo}})
            if resultado.matched_count != 1:
                raise RuntimeError('Cambió un trabajador durante la preparación; detener y revisar.')
            vistos.add(nuevo)
        # Nueva comprobación por si hubo cambios concurrentes antes de crear el índice.
        verificados = set()
        for documento in coleccion.find({}, {'qr_uuid': 1}):
            valor = documento.get('qr_uuid')
            if valor is None or valor in verificados:
                raise RuntimeError('Faltan identificadores QR o existen duplicados.')
            verificados.add(valor)
        indices = coleccion.index_information()
        if not any(indice.get('key') == [('qr_uuid', 1)] and indice.get('unique') for indice in indices.values()):
            coleccion.create_index([('qr_uuid', 1)], unique=True, name='trabajador_qr_uuid_unico')
        if not any(indice.get('key') == [('qr_uuid', 1)] and indice.get('unique') for indice in coleccion.index_information().values()):
            raise RuntimeError('No se pudo confirmar el índice único QR.')
        resultado = base['__schema__'].update_one(
            {'name': tabla}, {'$set': {'fields.qr_uuid': {'type_code': 'string'}}},
        )
        if resultado.matched_count != 1:
            raise RuntimeError('No se pudieron actualizar los metadatos QR.')
        return
    # Ruta local para SQLite: nullable primero, valor distinto por fila y después unicidad.
    estado = ProjectState.from_apps(apps)
    campo = models.UUIDField(null=True, editable=False)
    migrations.AddField('trabajador', 'qr_uuid', campo).state_forwards('administracion', estado)
    Temporal = estado.apps.get_model('administracion', 'Trabajador')
    anterior = Temporal._meta.get_field('qr_uuid')
    schema_editor.add_field(Temporal, anterior)
    for trabajador in Temporal.objects.using(conexion.alias).all():
        Temporal.objects.using(conexion.alias).filter(pk=trabajador.pk).update(qr_uuid=uuid.uuid4())
    migrations.AlterField('trabajador', 'qr_uuid', models.UUIDField(default=uuid.uuid4, unique=True, editable=False)).state_forwards('administracion', estado)
    Definitivo = estado.apps.get_model('administracion', 'Trabajador')
    schema_editor.alter_field(Definitivo, anterior, Definitivo._meta.get_field('qr_uuid'))


class Migration(migrations.Migration):
    atomic = False
    dependencies = [('administracion', '0013_hora_y_control_entregas')]
    operations = [migrations.SeparateDatabaseAndState(
        database_operations=[migrations.RunPython(preparar_qr)],
        state_operations=[migrations.AddField('trabajador', 'qr_uuid', models.UUIDField(default=uuid.uuid4, unique=True, editable=False))],
    )]
