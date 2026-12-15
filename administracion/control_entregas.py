from datetime import timedelta, timezone as dt_timezone
import math
import os
import uuid

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import connection
from django.db.models import Q
from django.utils import timezone

from .models import RegistroCosecha, Trabajador


def intervalo_minimo():
    valor = getattr(settings, 'COSECHA_INTERVALO_SEGUNDOS', os.environ.get('AGROKODIT_COSECHA_INTERVALO_SEGUNDOS', '60'))
    try:
        intervalo = int(valor)
    except (TypeError, ValueError):
        raise ImproperlyConfigured('El intervalo de cosecha debe ser un entero no negativo.') from None
    if isinstance(valor, bool) or intervalo < 0 or str(intervalo) != str(valor):
        raise ImproperlyConfigured('El intervalo de cosecha debe ser un entero no negativo.')
    return intervalo


def fecha_mongo(fecha):
    return timezone.make_naive(fecha, dt_timezone.utc) if fecha is not None and timezone.is_aware(fecha) else fecha


def esperar(ultima, ahora, intervalo):
    if ultima is not None and timezone.is_aware(ahora) and timezone.is_naive(ultima):
        ultima = timezone.make_aware(ultima, dt_timezone.utc)
    segundos = max(1, math.ceil(intervalo - (ahora - ultima).total_seconds())) if ultima else intervalo
    mensaje = 'Espera %(segundos)s ' + ('segundo' if segundos == 1 else 'segundos') + ' antes de registrar otra entrega de este trabajador.'
    raise ValidationError(mensaje,
                          code='cooldown', params={'segundos': segundos})


def reservar_entrega(trabajador, identificador, ahora, intervalo):
    limite = ahora - timedelta(seconds=intervalo)
    if connection.vendor == 'djongo':
        from pymongo import ReturnDocument
        connection.ensure_connection()
        base = connection.connection
        requisitos = {
            RegistroCosecha._meta.db_table: {'registrada_en': 'date'},
            Trabajador._meta.db_table: {'ultima_entrega_en': 'date', 'ultima_entrega_uuid': 'string'},
        }
        for tabla, campos in requisitos.items():
            esquema = base['__schema__'].find_one({'name': tabla})
            if not esquema or any(esquema.get('fields', {}).get(campo, {}).get('type_code') != tipo
                                  for campo, tipo in campos.items()):
                raise ValidationError('Falta preparar la migración 0013 de hora y control antes de registrar nuevas entregas.')
        if intervalo == 0:
            return None
        reciente = base[RegistroCosecha._meta.db_table].find_one(
            {'trabajador_id': trabajador.pk, 'registrada_en': {'$gt': fecha_mongo(limite)}},
            {'registrada_en': 1}, sort=[('registrada_en', -1)],
        )
        if reciente:
            esperar(reciente['registrada_en'], ahora, intervalo)
        coleccion = base[Trabajador._meta.db_table]
        anterior = coleccion.find_one_and_update(
            {'rut': trabajador.pk, '$or': [{'ultima_entrega_en': None}, {'ultima_entrega_en': {'$lte': fecha_mongo(limite)}}]},
            {'$set': {'ultima_entrega_en': fecha_mongo(ahora), 'ultima_entrega_uuid': identificador.hex}},
            return_document=ReturnDocument.BEFORE,
        )
        if anterior is None:
            actual = coleccion.find_one({'rut': trabajador.pk}, {'ultima_entrega_en': 1})
            esperar(actual.get('ultima_entrega_en') if actual else None, ahora, intervalo)
        return anterior.get('ultima_entrega_en'), anterior.get('ultima_entrega_uuid')
    if intervalo == 0:
        return None
    reciente = RegistroCosecha.objects.filter(trabajador_id=trabajador.pk, registrada_en__gt=limite).order_by('-registrada_en').first()
    if reciente:
        esperar(reciente.registrada_en, ahora, intervalo)
    anterior = trabajador.ultima_entrega_en, trabajador.ultima_entrega_uuid
    # Comparar y actualizar en una única sentencia, sin depender de un bloqueo en memoria.
    actualizado = Trabajador.objects.filter(
        pk=trabajador.pk, ultima_entrega_en=anterior[0], ultima_entrega_uuid=anterior[1],
    ).filter(Q(ultima_entrega_en__isnull=True) | Q(ultima_entrega_en__lte=limite)).update(
        ultima_entrega_en=ahora, ultima_entrega_uuid=identificador,
    )
    if not actualizado:
        actual = Trabajador.objects.get(pk=trabajador.pk)
        esperar(actual.ultima_entrega_en, ahora, intervalo)
    return anterior


def reservar_entrega_historica(trabajador, identificador, momento, intervalo):
    """Compara horas de captura, también cuando llegan fuera de orden."""
    if intervalo == 0:
        return None, momento
    inferior, superior = momento - timedelta(seconds=intervalo), momento + timedelta(seconds=intervalo)
    ocupado = 'Hay otra entrega procesándose. Conserva el pendiente y vuelve a sincronizar.'
    if connection.vendor == 'djongo':
        from pymongo import ReturnDocument
        connection.ensure_connection()
        base = connection.connection
        for tabla, campos in ((RegistroCosecha._meta.db_table, ('registrada_en',)),
                             (Trabajador._meta.db_table, ('ultima_entrega_en', 'ultima_entrega_uuid'))):
            esquema = base['__schema__'].find_one({'name': tabla})
            if not esquema or any(campo not in esquema.get('fields', {}) for campo in campos):
                raise ValidationError('Falta preparar la migración 0013 antes de sincronizar.')
        coleccion = base[Trabajador._meta.db_table]
        actual = coleccion.find_one({'rut': trabajador.pk})
        if actual is None:
            raise ValidationError('El trabajador ya no existe.')
        anterior = actual.get('ultima_entrega_en'), actual.get('ultima_entrega_uuid')
        if anterior[1]:
            # Djongo 1.3.7 guarda UUID nativos, aunque la reserva usa texto hex.
            # Admitir también las representaciones históricas, sin reescribirlas.
            clave = uuid.UUID(str(anterior[1]))
            representaciones = [clave, clave.hex, str(clave)]
            if not base[RegistroCosecha._meta.db_table].find_one({'entrega_uuid': {'$in': representaciones}}, {'_id': 1}):
                from .trazabilidad import recepcion_reanudable
                if clave != identificador or not recepcion_reanudable(trabajador, identificador, momento):
                    raise ValidationError(ocupado)
        if base[RegistroCosecha._meta.db_table].find_one({'trabajador_id': trabajador.pk,
                'registrada_en': {'$gt': fecha_mongo(inferior), '$lt': fecha_mongo(superior)}}, {'_id': 1}):
            raise ValidationError('Existe otra entrega a menos de %(segundos)s segundos. Revisa el pendiente.', params={'segundos': intervalo})
        reserva_en = max(fecha_mongo(momento), anterior[0]) if anterior[0] else fecha_mongo(momento)
        resultado = coleccion.find_one_and_update({'rut': trabajador.pk, 'ultima_entrega_en': anterior[0], 'ultima_entrega_uuid': anterior[1]},
            {'$set': {'ultima_entrega_en': reserva_en, 'ultima_entrega_uuid': identificador.hex}}, return_document=ReturnDocument.BEFORE)
        if resultado is None:
            raise ValidationError(ocupado)
        return anterior, reserva_en
    actual = Trabajador.objects.get(pk=trabajador.pk)
    anterior = actual.ultima_entrega_en, actual.ultima_entrega_uuid
    if anterior[1] and not RegistroCosecha.objects.filter(entrega_uuid=anterior[1]).exists():
        from .trazabilidad import recepcion_reanudable
        if anterior[1] != identificador or not recepcion_reanudable(trabajador, identificador, momento):
            raise ValidationError(ocupado)
    if RegistroCosecha.objects.filter(trabajador_id=trabajador.pk, registrada_en__gt=inferior, registrada_en__lt=superior).exists():
        raise ValidationError('Existe otra entrega a menos de %(segundos)s segundos. Revisa el pendiente.', params={'segundos': intervalo})
    reserva_en = max(momento, anterior[0]) if anterior[0] else momento
    if not Trabajador.objects.filter(pk=trabajador.pk, ultima_entrega_en=anterior[0], ultima_entrega_uuid=anterior[1]).update(
            ultima_entrega_en=reserva_en, ultima_entrega_uuid=identificador):
        raise ValidationError(ocupado)
    return anterior, reserva_en


def liberar_reserva(trabajador, identificador, ahora, anterior):
    if anterior is None:
        return
    # Solo restaurar una reserva propia fallida; nunca borrar registros de cosecha.
    if connection.vendor == 'djongo':
        connection.connection[Trabajador._meta.db_table].update_one(
            {'rut': trabajador.pk, 'ultima_entrega_uuid': identificador.hex, 'ultima_entrega_en': fecha_mongo(ahora)},
            {'$set': {'ultima_entrega_en': anterior[0], 'ultima_entrega_uuid': anterior[1]}},
        )
    else:
        Trabajador.objects.filter(pk=trabajador.pk, ultima_entrega_uuid=identificador, ultima_entrega_en=ahora).update(
            ultima_entrega_en=anterior[0], ultima_entrega_uuid=anterior[1],
        )
