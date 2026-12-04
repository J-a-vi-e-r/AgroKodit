from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('administracion', '0011_registrocosecha_datos_entrega')]
    operations = [
        # Choices solo modifica la validación Django, no la estructura MongoDB.
        migrations.SeparateDatabaseAndState(state_operations=[
            migrations.AlterField(
                model_name='tarifa', name='tipo_unidad',
                field=models.CharField(default='kilo', max_length=20, choices=[
                    ('kilo', 'Por Kilo'), ('tarro', 'Por Tarro'), ('capacho', 'Por Capacho'),
                    ('bandeja', 'Por Bandeja'), ('caja', 'Por Caja'), ('bin', 'Por Bin'),
                ]),
            ),
        ]),
    ]
