"""Activación explícita después de verificar 0016; sin acceso implícito a Atlas."""
import json
import os
from django.conf import settings
from django.utils import timezone
from django.db import connection
from django.core.exceptions import ValidationError
from django.utils.dateparse import parse_datetime
from .models import TrazabilidadCosecha


def habilitada():
    configurada = getattr(settings, 'COSECHA_TRAZABILIDAD_ACTIVA', None)
    return configurada is True if configurada is not None else os.environ.get('AGROKODIT_TRAZABILIDAD_ACTIVA', '0') == '1'


def comprobar_esquema():
    if not habilitada():
        return
    tabla = TrazabilidadCosecha._meta.db_table
    if tabla not in connection.introspection.table_names():
        raise ValidationError('Falta aplicar y verificar 0016 antes de activar la trazabilidad.')
    if connection.vendor == 'djongo':
        esquema = connection.connection['__schema__'].find_one({'name': tabla})
        if not esquema or any(esquema.get('fields', {}).get(campo.column, {}).get('type_code') != campo.db_type(connection)
                               for campo in TrazabilidadCosecha._meta.concrete_fields):
            raise ValidationError('Los metadatos de 0016 están incompletos. Desactiva la trazabilidad y revisa la migración.')
        if not any(indice.get('unique') and indice.get('key') == [('entrega_uuid', 1)]
                   for indice in connection.connection[tabla].index_information().values()):
            raise ValidationError('Falta verificar el índice único de trazabilidad. Conserva el pendiente.')


def confirmar(registro):
    if habilitada():
        # Sin fila significa histórico desconocido: no inventarlo en un reintento.
        TrazabilidadCosecha.objects.filter(pk=registro.entrega_uuid).update(estado='CONFIRMADO')


def recepcion_reanudable(trabajador, clave, momento):
    if not habilitada():
        return False
    detalle = TrazabilidadCosecha.objects.filter(pk=clave, estado='RECIBIDO').first()
    if detalle is None:
        return False
    datos = json.loads(detalle.ubicacion_historica)
    return datos.get('trabajador_qr') == str(trabajador.qr_uuid) and parse_datetime(datos['capturada_en']) == momento


def guardar(registro, usuario, instantanea=None, recibida_en=None):
    if not habilitada():
        return
    if TrazabilidadCosecha.objects.filter(pk=registro.entrega_uuid).exists():
        anterior = TrazabilidadCosecha.objects.get(pk=registro.entrega_uuid)
        datos = json.loads(anterior.ubicacion_historica)
        if parse_datetime(datos['capturada_en']) != registro.registrada_en or datos.get('trabajador_qr') != str(registro.trabajador.qr_uuid) or anterior.planillera_identificador != usuario.pk or datos.get('cantidad') != registro.cantidad or datos.get('tarifa') != registro.tarifa_aplicada or datos.get('unidad') != registro.unidad_aplicada or datos.get('cuartel_id') != registro.cuartel_id:
            raise ValidationError('Existe una recepción incompleta con este UUID. Conserva la entrega para revisión.')
        return  # Un reintento nunca cambia la hora de recepción ni la autoría.
    cuartel = registro.cuartel
    if instantanea is None:
        ubicacion = {'predio_id': cuartel.huerto.predio_id, 'predio': cuartel.huerto.predio.nombre,
                     'huerto_id': cuartel.huerto_id, 'huerto': cuartel.huerto.nombre,
                     'cuartel_id': cuartel.pk, 'cuartel': cuartel.nombre}
    else:
        ubicacion = {campo: instantanea.get(campo) for campo in ('predio_id', 'predio', 'huerto_id', 'huerto', 'cuartel_id', 'cuartel')}
    ubicacion.update(capturada_en=registro.registrada_en.isoformat(), trabajador_qr=str(registro.trabajador.qr_uuid), cantidad=registro.cantidad, tarifa=registro.tarifa_aplicada, unidad=registro.unidad_aplicada,
                     jornada_id=str(registro.jornada_cuadrilla_id) if registro.jornada_cuadrilla_id else None,
                     cuadrilla_id=str(registro.jornada_cuadrilla.cuadrilla_id) if registro.jornada_cuadrilla_id else None)
    TrazabilidadCosecha.objects.create(entrega_uuid=registro.entrega_uuid, recibida_en=recibida_en or timezone.now(), estado='RECIBIDO',
        planillera_identificador=usuario.pk, ubicacion_historica=json.dumps(ubicacion, ensure_ascii=False))
