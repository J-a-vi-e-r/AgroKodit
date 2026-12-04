from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    # Solo crea la asignación: no altera ni rellena cuadrillas, usuarios o cosechas.
    atomic = False
    dependencies = [
        ('administracion', '0016_trazabilidad_cosecha'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [migrations.CreateModel(name='AsignacionJefeCuadrilla', fields=[
        ('cuadrilla', models.OneToOneField(
            'administracion.Cuadrilla', primary_key=True, serialize=False,
            on_delete=django.db.models.deletion.CASCADE)),
        ('jefe', models.ForeignKey(
            settings.AUTH_USER_MODEL, related_name='cuadrillas_supervisadas',
            on_delete=django.db.models.deletion.CASCADE)),
    ])]
