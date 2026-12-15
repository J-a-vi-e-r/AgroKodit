"""MongoDB admite los campos nuevos sin reescribir los documentos históricos."""
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('administracion', '0002_asistencia')]

    operations = [
        migrations.SeparateDatabaseAndState(state_operations=[
            migrations.AlterField(
                model_name='trazabilidadcosecha', name='planillera_identificador',
                field=models.JSONField(editable=False),
            ),
            migrations.AddField(
                model_name='bincuadrilla', name='ubicacion_historica',
                field=models.JSONField(editable=False, null=True),
            ),
        ]),
    ]
