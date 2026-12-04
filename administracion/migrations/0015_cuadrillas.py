import uuid

from django.conf import settings
from django.db import migrations, models
from django.db.migrations.state import ProjectState
import django.db.models.deletion
import django.utils.timezone


def campo_aporte():
    return models.ForeignKey('administracion.JornadaCuadrilla', on_delete=django.db.models.deletion.PROTECT, null=True, blank=True, editable=False)


def preparar_aportes(apps, schema_editor):
    conexion = schema_editor.connection
    tabla = apps.get_model('administracion', 'RegistroCosecha')._meta.db_table
    if conexion.vendor == 'djongo':
        conexion.ensure_connection()
        base = conexion.connection
        esquema = base['__schema__'].find_one({'name': tabla})
        if esquema is None or tabla not in base.list_collection_names():
            raise RuntimeError('Falta el esquema previo de entregas; no se inicializa implícitamente.')
        anterior = esquema.get('fields', {}).get('jornada_cuadrilla_id')
        if anterior is not None and anterior.get('type_code') != 'string':
            raise RuntimeError('Los metadatos de la jornada son incompatibles.')
        # Solo campos ausentes: ninguna entrega anterior pasa a ser un aporte.
        base[tabla].update_many({'jornada_cuadrilla_id': {'$exists': False}}, {'$set': {'jornada_cuadrilla_id': None}})
        resultado = base['__schema__'].update_one({'name': tabla}, {'$set': {'fields.jornada_cuadrilla_id': {'type_code': 'string'}}})
        if resultado.matched_count != 1:
            raise RuntimeError('No se pudieron confirmar los metadatos de aportes.')
        return
    estado = ProjectState.from_apps(apps)
    migrations.AddField('registrocosecha', 'jornada_cuadrilla', campo_aporte()).state_forwards('administracion', estado)
    Registro = estado.apps.get_model('administracion', 'RegistroCosecha')
    schema_editor.add_field(Registro, Registro._meta.get_field('jornada_cuadrilla'))


class Migration(migrations.Migration):
    atomic = False
    dependencies = [('administracion', '0014_trabajador_qr'), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(name='Cuadrilla', fields=[
            ('id', models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
            ('nombre', models.CharField(max_length=100)),
            ('modalidad_pago', models.CharField(max_length=20, choices=[('INDIVIDUAL', 'Individual por entregas'), ('COLECTIVO_BIN', 'Colectivo por bin')], default='COLECTIVO_BIN')),
            ('cuartel', models.ForeignKey('administracion.Cuartel', on_delete=django.db.models.deletion.PROTECT)),
            ('planillera', models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=django.db.models.deletion.PROTECT)),
        ]),
        migrations.CreateModel(name='JornadaCuadrilla', fields=[
            ('id', models.UUIDField(primary_key=True, editable=False, serialize=False)),
            ('fecha', models.DateField()),
            ('modalidad_pago', models.CharField(max_length=20, choices=[('INDIVIDUAL', 'Individual por entregas'), ('COLECTIVO_BIN', 'Colectivo por bin')], default='COLECTIVO_BIN', editable=False)),
            ('cerrada_en', models.DateTimeField(null=True, blank=True, editable=False)),
            ('bloqueo', models.UUIDField(null=True, editable=False)),
            ('cuadrilla', models.ForeignKey('administracion.Cuadrilla', on_delete=django.db.models.deletion.PROTECT)),
            ('cerrada_por', models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=django.db.models.deletion.PROTECT, null=True, blank=True)),
        ]),
        migrations.CreateModel(name='MiembroCuadrilla', fields=[
            ('trabajador', models.OneToOneField('administracion.Trabajador', primary_key=True, serialize=False, on_delete=django.db.models.deletion.CASCADE)),
            ('cuadrilla', models.ForeignKey('administracion.Cuadrilla', on_delete=django.db.models.deletion.PROTECT)),
        ]),
        migrations.CreateModel(name='BinCuadrilla', fields=[
            ('id', models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
            ('registrada_en', models.DateTimeField(default=django.utils.timezone.now, editable=False)),
            ('tarifa_aplicada', models.PositiveIntegerField()),
            ('jornada', models.ForeignKey('administracion.JornadaCuadrilla', on_delete=django.db.models.deletion.PROTECT)),
            ('planillera', models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=django.db.models.deletion.PROTECT)),
        ]),
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunPython(preparar_aportes)],
            state_operations=[migrations.AddField('registrocosecha', 'jornada_cuadrilla', campo_aporte())],
        ),
    ]
