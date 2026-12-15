"""Emisión, reserva y consumo de invitaciones; códigos almacenados como huellas."""
from datetime import timedelta
import hashlib
import re
import secrets
import uuid

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import connection, IntegrityError, DatabaseError, transaction
from pymongo.errors import DuplicateKeyError
from django.utils import timezone

from .models import InvitacionTrabajador, Trabajador
from .personal import exigir_gestor, normalizar_rut
from .permisos import autorizacion_fresca

NO_DISPONIBLE = 'La invitación no está disponible o no corresponde al RUT. Solicita revisión a Recursos Humanos.'


def huella_codigo(codigo):
    if not isinstance(codigo, str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}', codigo.strip()):
        raise ValidationError(NO_DISPONIBLE)
    return hashlib.sha256(codigo.strip().encode('ascii')).hexdigest()


def _comprobar_almacenamiento():
    # No inicializar implícitamente una colección si 0019 aún no está aplicada.
    tabla = InvitacionTrabajador._meta.db_table
    if connection.vendor != 'djongo':
        if tabla not in connection.introspection.table_names():
            raise ValidationError('Primero aplica y verifica 0019 en el entorno autorizado.')
        return None
    connection.ensure_connection()
    base = connection.connection
    if tabla not in base.list_collection_names():
        raise ValidationError('Primero aplica y verifica 0019 en el entorno autorizado.')
    meta = base['__schema__'].find_one({'name': tabla})
    if not meta or meta.get('fields') != {f.column: {'type_code': f.db_type(connection)}
                                         for f in InvitacionTrabajador._meta.concrete_fields} or 'auto' in meta:
        raise ValidationError('Los metadatos de invitaciones están incompletos; no se realiza la operación.')
    indices = list(base[tabla].list_indexes())
    for campo in ('id', 'codigo_hash'):
        if not any(list(i['key'].items()) == [(campo, 1)] and i.get('unique') and not i.get('sparse')
                   and 'partialFilterExpression' not in i for i in indices):
            raise ValidationError('Falta un índice único completo de invitaciones; no se realiza la operación.')
    return base[tabla]


def _rut_disponible(rut, sesion=None):
    # Reconocer también las representaciones antiguas, sin JOIN ni cambios de identidad.
    if sesion is not None:
        for modelo, campo in ((Trabajador, 'rut'), (User, 'username')):
            documentos = connection.connection[modelo._meta.db_table].find({}, {campo: 1}, session=sesion)
            if any(normalizar_rut(d.get(campo), comprobar=False) == rut for d in documentos):
                raise ValidationError('Este RUT ya tiene una cuenta. Solicita su revisión o reactivación; no repitas el alta.')
        return
    for consulta, campo in ((Trabajador.objects, 'rut'), (User.objects, 'username')):
        if any(normalizar_rut(v, comprobar=False) == rut for v in consulta.values_list(campo, flat=True)):
            raise ValidationError('Este RUT ya tiene una cuenta. Solicita su revisión o reactivación; no repitas el alta.')


@autorizacion_fresca
def emitir_invitacion(*, usuario, rut, vigencia=timedelta(hours=24), operacion_uuid=None):
    exigir_gestor(usuario)
    rut = normalizar_rut(rut)
    if not isinstance(vigencia, timedelta) or vigencia <= timedelta(0):
        raise ValidationError('La vigencia debe ser un intervalo positivo.')
    _rut_disponible(rut)
    _comprobar_almacenamiento()
    from django.forms import UUIDField
    clave = UUIDField().clean(operacion_uuid) if operacion_uuid is not None else uuid.uuid4()
    repetida = 'Este envío ya generó una invitación; no se emitió otra. Revisa el listado. Por seguridad el código solo aparece en la primera respuesta.'
    if InvitacionTrabajador.objects.filter(pk=clave).exists():
        raise ValidationError(repetida)
    ahora = timezone.now()
    for _ in range(3):
        codigo = secrets.token_urlsafe(32)
        huella = huella_codigo(codigo)
        if InvitacionTrabajador.objects.filter(codigo_hash=huella).exists():
            continue
        invitacion = InvitacionTrabajador(id=clave, codigo_hash=huella, rut=rut, emisor=usuario,
            creada_en=ahora, vence_en=ahora + vigencia)
        invitacion.full_clean(validate_unique=False)
        # El índice único es la última defensa ante una colisión concurrente.
        try:
            with transaction.atomic():
                invitacion.save(force_insert=True)
        except (DatabaseError, DuplicateKeyError) as error:
            from .errores_mongo import es_duplicado
            if (isinstance(error, IntegrityError) or es_duplicado(error)) and InvitacionTrabajador.objects.filter(pk=clave).exists():
                raise ValidationError(repetida) from None
            raise
        from .actividad import registrar
        registrar(usuario, 'invitaciones', 'emitir', invitacion.pk)
        return invitacion, codigo
    raise ValidationError('No se pudo emitir un código distinto. Intenta nuevamente.')


def _fecha_mongo(momento):
    return timezone.make_naive(momento, timezone.utc) if timezone.is_aware(momento) else momento


def reservar_invitacion(*, codigo, rut, sesion=None):
    huella = huella_codigo(codigo)
    rut = normalizar_rut(rut)
    coleccion = _comprobar_almacenamiento()
    if sesion is None:
        _rut_disponible(rut)
    else:
        _rut_disponible(rut, sesion=sesion)
    ahora, reserva = timezone.now(), uuid.uuid4()
    if coleccion is not None:
        anterior = coleccion.find_one_and_update(
            {'codigo_hash': huella, 'rut': rut, 'cargo': 'Temporero/a', 'estado': 'PENDIENTE',
             'vence_en': {'$gt': _fecha_mongo(ahora)}, 'reserva_uuid': None, 'reservada_en': None, 'utilizada_en': None},
            {'$set': {'estado': 'EN_PROCESO', 'reserva_uuid': reserva.hex, 'reservada_en': _fecha_mongo(ahora)}},
            **({'session': sesion} if sesion is not None else {}))
        if anterior is None:
            raise ValidationError(NO_DISPONIBLE)
        identificador = uuid.UUID(str(anterior['id']))
    else:
        consulta = InvitacionTrabajador.objects.filter(codigo_hash=huella, rut=rut, cargo='Temporero/a',
            estado='PENDIENTE', vence_en__gt=ahora, reserva_uuid__isnull=True,
            reservada_en__isnull=True, utilizada_en__isnull=True)
        if consulta.update(estado='EN_PROCESO', reserva_uuid=reserva, reservada_en=ahora) != 1:
            raise ValidationError(NO_DISPONIBLE)
        identificador = InvitacionTrabajador.objects.get(codigo_hash=huella).pk
    return identificador, reserva


def confirmar_uso(*, invitacion_id, reserva_uuid, sesion=None):
    try:
        identificador, reserva = uuid.UUID(str(invitacion_id)), uuid.UUID(str(reserva_uuid))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError(NO_DISPONIBLE) from None
    coleccion = _comprobar_almacenamiento()
    ahora = timezone.now()
    if coleccion is not None:
        anterior = coleccion.find_one_and_update(
            {'id': {'$in': [identificador, identificador.hex]}, 'reserva_uuid': reserva.hex,
             'cargo': 'Temporero/a', 'estado': 'EN_PROCESO', 'vence_en': {'$gt': _fecha_mongo(ahora)},
             'reservada_en': {'$ne': None}, 'utilizada_en': None},
            {'$set': {'estado': 'UTILIZADA', 'utilizada_en': _fecha_mongo(ahora)}},
            **({'session': sesion} if sesion is not None else {}))
        cambiado = anterior is not None
    else:
        cambiado = InvitacionTrabajador.objects.filter(pk=identificador, reserva_uuid=reserva,
            cargo='Temporero/a', estado='EN_PROCESO', vence_en__gt=ahora,
            reservada_en__isnull=False, utilizada_en__isnull=True).update(estado='UTILIZADA', utilizada_en=ahora) == 1
    if not cambiado:
        raise ValidationError(NO_DISPONIBLE)
    # El consumo no crea ni activa cuentas por sí solo.
