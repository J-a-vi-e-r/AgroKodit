from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    atomic = False
    dependencies = [('administracion', '0020_tarifa_clave_automatica'),
                    migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [migrations.CreateModel(name='DatosCuenta', fields=[
        ('usuario', models.OneToOneField(to=settings.AUTH_USER_MODEL, primary_key=True,
            serialize=False, db_constraint=False, related_name='datos_cuenta',
            on_delete=django.db.models.deletion.CASCADE)),
        ('telefono', models.CharField(max_length=32, blank=True, default='')),
        ('telefono_emergencia', models.CharField(max_length=32, blank=True, default='')),
        ('version_aviso_presentado', models.CharField(max_length=32, blank=True, default='', editable=False)),
        ('aviso_presentado_en', models.DateTimeField(null=True, blank=True, editable=False)),
    ])]
