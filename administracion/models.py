from django.db import models
from django.contrib.auth.models import User
from django.core.validators import MinValueValidator
import uuid
from django.utils import timezone

# 1. El nivel más alto: El Predio (El terreno general)
class Predio(models.Model):
    nombre = models.CharField(max_length=100)
    ubicacion = models.CharField(max_length=200)

    def __str__(self):
        return self.nombre

# 2. El nivel medio: El Huerto (Pertenece a un Predio)
class Huerto(models.Model):
    ESTADOS_COSECHA = [
        ('NO_INICIADO', 'No Cosechado'),
        ('EN_PROCESO', 'En Proceso'),
        ('COSECHADO', 'Cosechado'),
    ]

    UNIDADES_COSECHA = [
        ('KG', 'Kilos'),
        ('CAPACHO', 'Capachos'),
        ('CAJA', 'Cajas'),
        ('BIN', 'Bines'),
    ]

    nombre = models.CharField(max_length=100)
    predio = models.ForeignKey(Predio, on_delete=models.CASCADE)
    estado_cosecha = models.CharField(max_length=20, choices=ESTADOS_COSECHA, default='NO_INICIADO')

    tipo_unidad = models.CharField(max_length=20, choices=UNIDADES_COSECHA, default='KG')
    tarifa_pago = models.IntegerField(default=150, help_text="Precio a pagar por cada unidad recolectada")

    def __str__(self):
        return f"{self.nombre} (De: {self.predio.nombre})"

# 3. El nivel más bajo: El Cuartel (Pertenece a un Huerto)
class Cuartel(models.Model):
    nombre = models.CharField(max_length=100)
    # Conecta este cuartel obligatoriamente a un Huerto
    huerto = models.ForeignKey(Huerto, on_delete=models.CASCADE)
    hectareas = models.FloatField(help_text="Tamaño en hectáreas")

    def __str__(self):
        return f"{self.nombre} (De: {self.huerto.nombre})"

class DatosCuenta(models.Model):
    """Contactos opcionales y acuse informativo; no cambia la identidad laboral."""
    usuario = models.OneToOneField(User, primary_key=True, on_delete=models.CASCADE,
        db_constraint=False, related_name='datos_cuenta')
    telefono = models.CharField(max_length=32, blank=True, default='')
    telefono_emergencia = models.CharField(max_length=32, blank=True, default='')
    version_aviso_presentado = models.CharField(max_length=32, blank=True, default='', editable=False)
    aviso_presentado_en = models.DateTimeField(null=True, blank=True, editable=False)


class Trabajador(models.Model):
    rut = models.CharField(max_length=12, primary_key=True)
    # Identidad permanente; no depende de la asignación ni identifica una entrega.
    qr_uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    usuario = models.OneToOneField(User, on_delete=models.CASCADE)
    cargo = models.CharField(max_length=50, default="Temporero/a")
    cuartel_asignado = models.ForeignKey(Cuartel, on_delete=models.SET_NULL, null=True, blank=True)
    
    recolectado_hoy = models.IntegerField(default=0)
    recolectado_semana = models.IntegerField(default=0)
    # Reserva atómica para impedir dos entregas nuevas simultáneas del trabajador.
    ultima_entrega_en = models.DateTimeField(null=True, blank=True, editable=False)
    ultima_entrega_uuid = models.UUIDField(null=True, blank=True, editable=False)

    @property
    def rut_formateado(self):
        try:
            cuerpo, dv = self.rut.split('-')
            cuerpo_limpio = cuerpo.replace('.','')
            cuerpo_con_puntos = f"{int(cuerpo_limpio):,}".replace(',','.')
            return f"{cuerpo_con_puntos}-{dv}"
        except:
            return self.rut

class TarifaQuerySet(models.QuerySet):
    def update(self, **kwargs):
        from django.core.exceptions import ValidationError
        if 'clave_automatica' in kwargs:
            raise ValidationError('Solo el servicio puede emitir una clave automática; no puede modificarse.')
        protegidos = {'id', 'nombre', 'tipo_unidad', 'precio', 'activa'}
        if protegidos.intersection(kwargs):
            if self.filter(clave_automatica__isnull=False).exists():
                raise ValidationError('Las tarifas automáticas son inmutables. Cambia el huerto para nuevas entregas.')
            # La condición forma parte del UPDATE: una alta concurrente no puede
            # quedar incluida entre la comprobación y la escritura.
            return super(TarifaQuerySet, self.filter(clave_automatica__isnull=True)).update(**kwargs)
        return super().update(**kwargs)

    def bulk_create(self, objs, *args, **kwargs):
        from django.core.exceptions import ValidationError
        objs = list(objs)
        if any(o.clave_automatica not in (None, '') for o in objs):
            raise ValidationError('Las claves automáticas se crean únicamente mediante el servicio.')
        for objeto in objs:
            objeto.clave_automatica = None
        return super().bulk_create(objs, *args, **kwargs)

    def bulk_update(self, objs, fields, batch_size=None):
        from django.core.exceptions import ValidationError
        objs = tuple(objs)
        if 'clave_automatica' in fields:
            raise ValidationError('La clave automática no puede cambiarse en bloque.')
        if {'id', 'nombre', 'tipo_unidad', 'precio', 'activa'}.intersection(fields):
            if self.filter(pk__in=[o.pk for o in objs], clave_automatica__isnull=False).exists():
                # Validar antes del atomic interno de bulk_update; un rechazo
                # no deja inutilizada una transacción exterior de solo revisión.
                raise ValidationError('Las tarifas automáticas son inmutables.')
        return super().bulk_update(objs, fields, batch_size=batch_size)


class Tarifa(models.Model):
    TIPOS_PAGO = [
        ('kilo', 'Por Kilo'),
        ('tarro', 'Por Tarro'),
        ('capacho', 'Por Capacho'),
        ('bandeja', 'Por Bandeja'),
        ('caja', 'Por Caja'),
        ('bin', 'Por Bin'),
    ]
    nombre = models.CharField(max_length=100, help_text="Ej: Cosecha Manzana Gala 2026")
    tipo_unidad = models.CharField(max_length=20, choices=TIPOS_PAGO, default='kilo')
    precio = models.IntegerField(help_text="Valor a pagar por unidad")
    activa = models.BooleanField(default=True, help_text="Indica si esta tarifa se esta usando hoy")
    clave_automatica = models.CharField(max_length=100, null=True, blank=True, editable=False)
    objects = TarifaQuerySet.as_manager()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['clave_automatica'], name='tarifa_auto_clave_unica')]

    def save(self, force_insert=False, force_update=False, using=None, update_fields=None):
        from django.db import router
        from .tarifas_automaticas import proteger_guardado
        alias = using or router.db_for_write(type(self), instance=self)
        proteger_guardado(self, alias)
        return super().save(force_insert=force_insert, force_update=force_update, using=alias, update_fields=update_fields)

    def __str__(self):
        return f"{self.nombre} - ${self.precio}/{self.tipo_unidad}"

class RegistroCosecha(models.Model):
    trabajador = models.ForeignKey(Trabajador, on_delete=models.CASCADE)
    cuartel = models.ForeignKey(Cuartel, on_delete=models.CASCADE)
    tarifa = models.ForeignKey(Tarifa, on_delete=models.PROTECT)
    fecha = models.DateField(auto_now_add=True)
    cantidad = models.FloatField(help_text="Cantidad recolectada")
    entrega_uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    registrada_en = models.DateTimeField(null=True, blank=True, editable=False)
    # Los valores nulos indican que no conocemos el histórico de la entrega.
    unidad_aplicada = models.CharField(
        max_length=20, choices=Huerto.UNIDADES_COSECHA, null=True, blank=True,
    )
    tarifa_aplicada = models.IntegerField(
        null=True, blank=True, validators=[MinValueValidator(0)],
    )
    # Un aporte participa solo del reparto de esta jornada; no genera pago individual.
    jornada_cuadrilla = models.ForeignKey('JornadaCuadrilla', on_delete=models.PROTECT, null=True, blank=True, editable=False)

    def save(self, *args, **kwargs):
        if self._state.adding and self.registrada_en is None:
            self.registrada_en = timezone.now()
        # Solo una entrega nueva copia la configuración: editar no recalcula el pasado.
        if self._state.adding and (self.unidad_aplicada is None or self.tarifa_aplicada is None):
            huerto = self.cuartel.huerto
            if self.unidad_aplicada is None:
                self.unidad_aplicada = huerto.tipo_unidad
            if self.tarifa_aplicada is None:
                self.tarifa_aplicada = huerto.tarifa_pago
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.fecha} | {self.trabajador.usuario.username} | {self.cantidad} {self.tarifa.tipo_unidad}s"    


class TrazabilidadCosecha(models.Model):
    # Extensión opcional: las consultas actuales no necesitan la colección nueva.
    entrega_uuid = models.UUIDField(primary_key=True, editable=False)
    recibida_en = models.DateTimeField(editable=False)
    # Entero histórico o cadena hexadecimal del ObjectId, sin consultar la cuenta actual.
    planillera_identificador = models.JSONField(editable=False)
    ubicacion_historica = models.TextField(editable=False)
    estado = models.CharField(max_length=20, default='CONFIRMADO', editable=False)


class Cuadrilla(models.Model):
    MODALIDADES_PAGO = [('INDIVIDUAL', 'Individual por entregas'), ('COLECTIVO_BIN', 'Colectivo por bin')]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    nombre = models.CharField(max_length=100)
    # El valor anterior era siempre colectivo; conservarlo por defecto en los modelos.
    modalidad_pago = models.CharField(max_length=20, choices=MODALIDADES_PAGO, default='COLECTIVO_BIN')
    cuartel = models.ForeignKey(Cuartel, on_delete=models.PROTECT)
    planillera = models.ForeignKey(User, on_delete=models.PROTECT)

    def __str__(self):
        return self.nombre

    def clean(self):
        from django.core.exceptions import ValidationError
        from .permisos import es_planillera
        if self.modalidad_pago == 'COLECTIVO_BIN' and self.cuartel_id and self.cuartel.huerto.tipo_unidad != 'BIN':
            raise ValidationError({'cuartel': 'Selecciona un huerto que pague por BIN.'})
        if self.planillera_id and not es_planillera(self.planillera):
            raise ValidationError({'planillera': 'Selecciona un usuario activo con cargo Planillera/o.'})


class MiembroCuadrilla(models.Model):
    # Una sola cuadrilla actual por trabajador; las entregas conservan su jornada anterior.
    trabajador = models.OneToOneField(Trabajador, primary_key=True, on_delete=models.CASCADE)
    cuadrilla = models.ForeignKey(Cuadrilla, on_delete=models.PROTECT)

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.trabajador_id and self.cuadrilla_id:
            trabajador = self.trabajador
            if not trabajador.usuario.is_active or trabajador.cargo not in ('Temporero/a', 'Temporero', 'TEMPORERO'):
                raise ValidationError({'trabajador': 'Selecciona un trabajador activo de cosecha.'})
            if trabajador.cuartel_asignado_id != self.cuadrilla.cuartel_id:
                raise ValidationError({'trabajador': 'El trabajador debe estar asignado al cuartel de la cuadrilla.'})


class Asistencia(models.Model):
    # Una fila ausente también equivale a pendiente. Conservar la fila al
    # corregir a pendiente permite detectar formularios desactualizados.
    ESTADOS = [('', 'Pendiente'), ('P', 'Presente'), ('A', 'Ausente')]
    cuadrilla = models.ForeignKey(Cuadrilla, on_delete=models.PROTECT)
    fecha = models.DateField()
    trabajador = models.ForeignKey(Trabajador, on_delete=models.PROTECT)
    estado = models.CharField(max_length=1, choices=ESTADOS, blank=True)
    responsable = models.ForeignKey(User, on_delete=models.PROTECT)
    creada_en = models.DateTimeField(auto_now_add=True)
    actualizada_en = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['cuadrilla', 'fecha', 'trabajador'],
                                    name='asistencia_diaria_unica'),
        ]


class JornadaCuadrilla(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    cuadrilla = models.ForeignKey(Cuadrilla, on_delete=models.PROTECT)
    fecha = models.DateField()
    modalidad_pago = models.CharField(max_length=20, choices=Cuadrilla.MODALIDADES_PAGO, default='COLECTIVO_BIN', editable=False)
    cerrada_en = models.DateTimeField(null=True, blank=True, editable=False)
    cerrada_por = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True)
    # Reserva compartida por aportes, bines y cierre: evita modificar un reparto cerrado.
    bloqueo = models.UUIDField(null=True, editable=False)


class BinCuadrilla(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    jornada = models.ForeignKey(JornadaCuadrilla, on_delete=models.PROTECT)
    planillera = models.ForeignKey(User, on_delete=models.PROTECT)
    registrada_en = models.DateTimeField(default=timezone.now, editable=False)
    tarifa_aplicada = models.PositiveIntegerField()
    ubicacion_historica = models.JSONField(null=True, editable=False)


class ReporteJornada(models.Model):
    # Extensión independiente: nunca rellenar ni reinterpretar cierres históricos.
    # MongoDB no aplica claves foráneas; evitar ALTER de constraints sin perder relaciones ORM.
    jornada = models.OneToOneField(JornadaCuadrilla, primary_key=True, on_delete=models.PROTECT, editable=False, db_constraint=False)
    responsable = models.ForeignKey(User, on_delete=models.PROTECT, editable=False, db_constraint=False, db_index=False)
    creada_en = models.DateTimeField(default=timezone.now, editable=False)
    version = models.PositiveSmallIntegerField(default=1, editable=False)
    estado = models.CharField(max_length=16, default='PREPARADO', editable=False,
                             choices=[('PREPARADO', 'Preparado'), ('CONFIRMADO', 'Confirmado')])
    instantanea = models.TextField(editable=False)
    huella = models.CharField(max_length=64, editable=False)


class AsignacionJefeCuadrilla(models.Model):
    # Colección independiente: no añade campos obligatorios a las cuadrillas existentes.
    cuadrilla = models.OneToOneField(Cuadrilla, primary_key=True, on_delete=models.CASCADE)
    # Al eliminar la cuenta solo desaparece su asignación actual, nunca la cuadrilla.
    jefe = models.ForeignKey(User, on_delete=models.CASCADE, related_name='cuadrillas_supervisadas')

    def clean(self):
        from django.core.exceptions import ValidationError
        from .permisos import es_jefe_cuadrilla
        if self.jefe_id and not es_jefe_cuadrilla(self.jefe):
            raise ValidationError({'jefe': 'Selecciona un usuario activo con cargo Jefe/a de Cuadrilla.'})


class InvitacionTrabajador(models.Model):
    # El código original solo se entrega al emitir; nunca se guarda en el modelo.
    ESTADOS = [('PENDIENTE', 'Pendiente'), ('EN_PROCESO', 'En proceso'),
               ('UTILIZADA', 'Utilizada'), ('REVOCADA', 'Revocada')]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    codigo_hash = models.CharField(max_length=64, unique=True, editable=False)
    rut = models.CharField(max_length=12)
    emisor = models.ForeignKey(User, on_delete=models.PROTECT, editable=False,
                              db_constraint=False, db_index=False)
    cargo = models.CharField(max_length=50, default='Temporero/a', editable=False,
                             choices=[('Temporero/a', 'Temporero/a')])
    creada_en = models.DateTimeField(default=timezone.now, editable=False)
    vence_en = models.DateTimeField()
    estado = models.CharField(max_length=16, choices=ESTADOS, default='PENDIENTE', editable=False)
    reserva_uuid = models.UUIDField(null=True, blank=True, editable=False)
    reservada_en = models.DateTimeField(null=True, blank=True, editable=False)
    utilizada_en = models.DateTimeField(null=True, blank=True, editable=False)

    def __str__(self):
        return 'Invitación de trabajador: ' + self.get_estado_display()

    def clean(self):
        import re
        from datetime import datetime
        from django.core.exceptions import ValidationError
        from .personal import normalizar_rut
        from .permisos import puede_gestionar_personal
        self.rut = normalizar_rut(self.rut)
        if not re.fullmatch(r'[0-9a-f]{64}', self.codigo_hash or ''):
            raise ValidationError({'codigo_hash': 'La invitación requiere una huella válida del código.'})
        if self.cargo != 'Temporero/a':
            raise ValidationError({'cargo': 'Esta primera versión solo permite invitar temporeros/as.'})
        if self._state.adding and self.emisor_id:
            try:
                permitido = puede_gestionar_personal(self.emisor)
            except User.DoesNotExist:
                permitido = False
            if not permitido:
                raise ValidationError({'emisor': 'Solo administración o Recursos Humanos puede emitir invitaciones.'})
        if isinstance(self.creada_en, datetime) and isinstance(self.vence_en, datetime):
            if timezone.is_aware(self.creada_en) != timezone.is_aware(self.vence_en):
                raise ValidationError({'vence_en': 'Utiliza fechas con la misma zona horaria.'})
            if self.vence_en <= self.creada_en:
                raise ValidationError({'vence_en': 'La caducidad debe ser posterior a la creación.'})
        if self.estado == 'PENDIENTE' and any((self.reserva_uuid, self.reservada_en, self.utilizada_en)):
            raise ValidationError('Una invitación pendiente no puede tener una reserva ni un uso anterior.')
        if self.estado in ('EN_PROCESO', 'UTILIZADA') and (not self.reserva_uuid or not self.reservada_en):
            raise ValidationError('La invitación requiere una reserva antes de utilizarse.')
        if (self.estado == 'UTILIZADA') != (self.utilizada_en is not None):
            raise ValidationError('La fecha de uso no corresponde al estado de la invitación.')


class ActividadAdministrativa(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    fecha = models.DateTimeField(default=timezone.now, editable=False)
    responsable = models.CharField(max_length=24, editable=False)
    rol = models.CharField(max_length=50, editable=False)
    modulo = models.CharField(max_length=24, editable=False)
    accion = models.CharField(max_length=32, editable=False)
    entidad = models.CharField(max_length=36, editable=False)
    detalle = models.CharField(max_length=180, blank=True, editable=False)

    class Meta:
        ordering = ['-fecha', '-id']
        indexes = [
            models.Index(fields=['-fecha', '-id'], name='actividad_fecha'),
            models.Index(fields=['responsable', '-fecha', '-id'], name='actividad_autor'),
            models.Index(fields=['modulo', '-fecha', '-id'], name='actividad_modulo'),
            models.Index(fields=['accion', '-fecha', '-id'], name='actividad_accion'),
        ]


class ObservacionJornada(models.Model):
    """Revisiones inmutables. El sello de cierre ocupa la siguiente versión."""
    id = models.UUIDField(primary_key=True, editable=False)
    cuadrilla = models.ForeignKey(Cuadrilla, on_delete=models.PROTECT)
    fecha = models.DateField()
    version = models.PositiveIntegerField()
    texto = models.CharField(max_length=500, blank=True)
    responsable = models.CharField(max_length=24)
    nombre = models.CharField(max_length=310, blank=True)
    momento = models.DateTimeField(default=timezone.now)
    cierre = models.UUIDField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=['cuadrilla', 'fecha', '-version'], name='observacion_diaria')]
