from django.db import migrations, models


class Migration(migrations.Migration):
    # Colección independiente: no ejecuta ALTER ni rellena cosechas anteriores.
    atomic = False
    dependencies = [('administracion', '0015_cuadrillas')]
    operations = [migrations.CreateModel(name='TrazabilidadCosecha', fields=[
        ('entrega_uuid', models.UUIDField(primary_key=True, serialize=False, editable=False)),
        ('recibida_en', models.DateTimeField(editable=False)),
        ('planillera_identificador', models.BigIntegerField(editable=False)),
        ('ubicacion_historica', models.TextField(editable=False)),
        ('estado', models.CharField(default='CONFIRMADO', max_length=20, editable=False)),
    ])]
