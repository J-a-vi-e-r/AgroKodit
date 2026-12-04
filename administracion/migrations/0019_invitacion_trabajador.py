import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    # Solo una colección nueva: sin ALTER, rellenos históricos ni cambios de cuentas.
    atomic = False
    dependencies = [('administracion', '0018_reporte_jornada'),
                    migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [migrations.CreateModel(name='InvitacionTrabajador', fields=[
        ('id', models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
        ('codigo_hash', models.CharField(max_length=64, unique=True, editable=False)),
        ('rut', models.CharField(max_length=12)),
        ('emisor', models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=django.db.models.deletion.PROTECT,
            editable=False, db_constraint=False, db_index=False)),
        ('cargo', models.CharField(max_length=50, default='Temporero/a', editable=False,
            choices=[('Temporero/a', 'Temporero/a')])),
        ('creada_en', models.DateTimeField(default=django.utils.timezone.now, editable=False)),
        ('vence_en', models.DateTimeField()),
        ('estado', models.CharField(max_length=16, default='PENDIENTE', editable=False,
            choices=[('PENDIENTE', 'Pendiente'), ('EN_PROCESO', 'En proceso'),
                     ('UTILIZADA', 'Utilizada'), ('REVOCADA', 'Revocada')])),
        ('reserva_uuid', models.UUIDField(null=True, blank=True, editable=False)),
        ('reservada_en', models.DateTimeField(null=True, blank=True, editable=False)),
        ('utilizada_en', models.DateTimeField(null=True, blank=True, editable=False)),
    ])]
