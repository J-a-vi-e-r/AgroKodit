from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    # Solo crear una colección nueva; sin ALTER, cargas históricas ni cambios de pagos.
    atomic = False
    dependencies = [('administracion', '0017_asignacion_jefe_cuadrilla'),
                    migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [migrations.CreateModel(name='ReporteJornada', fields=[
        ('jornada', models.OneToOneField('administracion.JornadaCuadrilla', primary_key=True,
            serialize=False, editable=False, db_constraint=False, on_delete=django.db.models.deletion.PROTECT)),
        ('responsable', models.ForeignKey(settings.AUTH_USER_MODEL, editable=False,
            db_constraint=False, db_index=False, on_delete=django.db.models.deletion.PROTECT)),
        ('creada_en', models.DateTimeField(default=django.utils.timezone.now, editable=False)),
        ('version', models.PositiveSmallIntegerField(default=1, editable=False)),
        ('estado', models.CharField(default='PREPARADO', max_length=16, editable=False,
            choices=[('PREPARADO', 'Preparado'), ('CONFIRMADO', 'Confirmado')])),
        ('instantanea', models.TextField(editable=False)),
        ('huella', models.CharField(max_length=64, editable=False)),
    ])]
