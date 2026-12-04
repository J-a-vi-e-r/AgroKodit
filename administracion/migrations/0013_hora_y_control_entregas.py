from django.db import migrations, models
from django.db.migrations.state import ProjectState


def campos_nuevos():
    return [
        ('registrocosecha', 'registrada_en', models.DateTimeField(null=True, blank=True, editable=False)),
        ('trabajador', 'ultima_entrega_en', models.DateTimeField(null=True, blank=True, editable=False)),
        ('trabajador', 'ultima_entrega_uuid', models.UUIDField(null=True, blank=True, editable=False)),
    ]


def preparar_hora(apps, schema_editor):
    conexion = schema_editor.connection
    if conexion.vendor == 'djongo':
        conexion.ensure_connection()
        base = conexion.connection
        # Verificar todo antes de escribir; no inventar horas para registros antiguos.
        pendientes = []
        for modelo, nombre, campo in campos_nuevos():
            tabla = apps.get_model('administracion', modelo)._meta.db_table
            tipo = 'string' if campo.get_internal_type() == 'UUIDField' else 'date'
            esquema = base['__schema__'].find_one({'name': tabla})
            if esquema is None or tabla not in base.list_collection_names():
                raise RuntimeError('Falta el esquema previo de cosechas o trabajadores.')
            anterior = esquema.get('fields', {}).get(nombre)
            if anterior is not None and anterior.get('type_code') != tipo:
                raise RuntimeError('El tipo del campo de hora/control es incompatible.')
            pendientes.append((tabla, nombre, tipo, anterior is None))
        for tabla, nombre, tipo, agregar_metadata in pendientes:
            base[tabla].update_many({nombre: {'$exists': False}}, {'$set': {nombre: None}})
            if agregar_metadata:
                resultado = base['__schema__'].update_one(
                    {'name': tabla}, {'$set': {'fields.' + nombre: {'type_code': tipo}}},
                )
                if resultado.matched_count != 1:
                    raise RuntimeError('No se pudieron actualizar los metadatos de hora/control.')
        return
    estado = ProjectState.from_apps(apps)
    for modelo, nombre, campo in campos_nuevos():
        migrations.AddField(modelo, nombre, campo).state_forwards('administracion', estado)
    for modelo, nombre, _ in campos_nuevos():
        Modelo = estado.apps.get_model('administracion', modelo)
        schema_editor.add_field(Modelo, Modelo._meta.get_field(nombre))


class Migration(migrations.Migration):
    atomic = False
    dependencies = [('administracion', '0012_tarifa_unidades_cosecha')]
    operations = [migrations.SeparateDatabaseAndState(
        database_operations=[migrations.RunPython(preparar_hora)],
        state_operations=[migrations.AddField(modelo, nombre, campo) for modelo, nombre, campo in campos_nuevos()],
    )]
