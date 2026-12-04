import uuid

from django.core.validators import MinValueValidator
from django.db import migrations, models
from django.db.migrations.state import ProjectState


def campos_entrega(final=False):
    return [
        ('unidad_aplicada', models.CharField(blank=True, null=True, max_length=20, choices=[
            ('KG', 'Kilos'), ('CAPACHO', 'Capachos'), ('CAJA', 'Cajas'), ('BIN', 'Bines'),
        ])),
        ('tarifa_aplicada', models.IntegerField(blank=True, null=True, validators=[MinValueValidator(0)])),
        ('entrega_uuid', models.UUIDField(default=uuid.uuid4, unique=True, editable=False) if final
         else models.UUIDField(null=True, editable=False)),
    ]


def comprobar_duplicados(coleccion):
    duplicados = coleccion.aggregate([
        {'$match': {'entrega_uuid': {'$ne': None}}},
        {'$group': {'_id': '$entrega_uuid', 'cantidad': {'$sum': 1}}},
        {'$match': {'cantidad': {'$gt': 1}}}, {'$limit': 1},
    ])
    if next(iter(duplicados), None) is not None:
        raise RuntimeError('Existen UUID duplicados. Se detiene la migración sin reasignarlos.')


def indice_uuid_existente(coleccion):
    encontrado = False
    for indice in coleccion.list_indexes():
        if list(indice['key'].items()) != [('entrega_uuid', 1)]:
            continue
        if not indice.get('unique') or indice.get('sparse') or 'partialFilterExpression' in indice:
            raise RuntimeError('Existe un índice UUID incompatible. No se elimina automáticamente.')
        encontrado = True
    return encontrado


def preparar_entregas_djongo(apps, schema_editor):
    # Utilizar solamente el cliente de la base seleccionada por Django.
    conexion = schema_editor.connection
    conexion.ensure_connection()
    Registro = apps.get_model('administracion', 'RegistroCosecha')
    nombre = Registro._meta.db_table
    base = conexion.connection
    if nombre not in base.list_collection_names():
        raise RuntimeError('Falta la colección del esquema anterior; revisar la preparación de la base.')
    coleccion = base[nombre]
    metadatos = base['__schema__']
    esquema = metadatos.find_one({'name': nombre}, {'fields': 1})
    if esquema is None:
        raise RuntimeError('Faltan metadatos de Djongo del esquema anterior; no se inicializan implícitamente.')
    tipos = {'unidad_aplicada': 'string', 'tarifa_aplicada': 'int', 'entrega_uuid': 'string'}
    pendientes = {}
    for campo, tipo in tipos.items():
        anterior = esquema.get('fields', {}).get(campo)
        if anterior is not None and anterior.get('type_code') != tipo:
            raise RuntimeError('Los metadatos de un campo son incompatibles; revisar antes de continuar.')
        if anterior is None:
            pendientes['fields.' + campo] = {'type_code': tipo}
    # UUIDField guarda hexadecimal en Djongo. No normalizar ni reemplazar UUID existentes.
    for documento in coleccion.find({'entrega_uuid': {'$ne': None}}, {'entrega_uuid': 1}):
        valor = documento['entrega_uuid']
        try:
            valido = isinstance(valor, str) and uuid.UUID(valor).hex == valor
        except ValueError:
            valido = False
        if not valido:
            raise RuntimeError('Existe un UUID con formato incompatible; no se modificó su valor.')
    comprobar_duplicados(coleccion)
    tiene_indice = indice_uuid_existente(coleccion)
    # Solo completar campos ausentes; nunca copiar precios actuales al pasado.
    for campo in ('unidad_aplicada', 'tarifa_aplicada'):
        coleccion.update_many({campo: {'$exists': False}}, {'$set': {campo: None}})
    for documento in coleccion.find({'entrega_uuid': None}, {'_id': 1}):
        for intento in range(100):
            identificador = uuid.uuid4().hex
            if coleccion.find_one({'entrega_uuid': identificador}, {'_id': 1}) is None:
                break
        else:
            raise RuntimeError('No se pudo generar un UUID libre; se detiene para investigar.')
        resultado = coleccion.update_one(
            {'_id': documento['_id'], 'entrega_uuid': None}, {'$set': {'entrega_uuid': identificador}},
        )
        if resultado.matched_count != 1:
            raise RuntimeError('Una entrega cambió concurrentemente; pausar escrituras antes de reanudar.')
    if coleccion.count_documents({'entrega_uuid': None}):
        raise RuntimeError('Quedan entregas sin UUID; no se crea el índice.')
    comprobar_duplicados(coleccion)
    if pendientes:
        resultado = metadatos.update_one({'name': nombre}, {'$set': pendientes})
        if resultado.matched_count != 1:
            raise RuntimeError('No se pudieron actualizar los metadatos de Djongo.')
    if not tiene_indice:
        # El servidor verifica otra vez la unicidad. Propagar cualquier error;
        # no borrar índices ni intentar reparar datos de forma automática.
        coleccion.create_index([('entrega_uuid', 1)], name='registrocosecha_entrega_uuid_uniq', unique=True)
    if not indice_uuid_existente(coleccion):
        raise RuntimeError('El servidor no confirmó el índice único; no se finaliza la migración.')


def asignar_uuid_antiguos(apps, schema_editor):
    # No copiar precios actuales sobre entregas históricas desconocidas.
    Registro = apps.get_model('administracion', 'RegistroCosecha')
    registros = Registro.objects.using(schema_editor.connection.alias)
    for registro in registros.filter(entrega_uuid__isnull=True).iterator():
        identificador = uuid.uuid4()
        # También comprobar una posible colisión antes de crear el índice.
        while registros.filter(entrega_uuid=identificador).exists():
            identificador = uuid.uuid4()
        registros.filter(pk=registro.pk).update(entrega_uuid=identificador)


def preparar_entregas(apps, schema_editor):
    if schema_editor.connection.vendor == 'djongo':
        preparar_entregas_djongo(apps, schema_editor)
        return
    # Respaldo portable para SQLite: construir el estado intermedio en memoria.
    estado = ProjectState.from_apps(apps)
    for nombre, campo in campos_entrega():
        migrations.AddField('registrocosecha', nombre, campo).state_forwards('administracion', estado)
    Registro = estado.apps.get_model('administracion', 'RegistroCosecha')
    for nombre, _ in campos_entrega():
        schema_editor.add_field(Registro, Registro._meta.get_field(nombre))
    asignar_uuid_antiguos(estado.apps, schema_editor)
    anterior = Registro._meta.get_field('entrega_uuid')
    nuevo = anterior.clone()
    nuevo.null = False
    nuevo._unique = True
    nuevo.set_attributes_from_name(anterior.name)
    nuevo.model = Registro
    schema_editor.alter_field(Registro, anterior, nuevo)


class Migration(migrations.Migration):
    # Djongo no garantiza transacciones de migraciones; validar primero en una copia.
    atomic = False
    dependencies = [('administracion', '0010_auto_20261011_2326')]

    operations = [migrations.SeparateDatabaseAndState(
        # Sin reversión automática ni cambios a 0001–0010. El historial solo se
        # registra cuando termina la operación; sus errores nunca se silencian.
        database_operations=[migrations.RunPython(preparar_entregas)],
        state_operations=[migrations.AddField('registrocosecha', nombre, campo)
                          for nombre, campo in campos_entrega(final=True)],
    )]
