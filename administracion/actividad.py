"""Eventos de aplicación. Sin cuerpos HTTP, nombres, RUT, sesiones ni códigos."""
import logging
import uuid

from django.conf import settings
from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.db import transaction
from django.dispatch import receiver
from django.utils import timezone

from .models import ActividadAdministrativa, Predio, Huerto, Cuartel
from .permisos import es_administrador, es_jefe_cuadrilla, es_planillera, es_recursos_humanos

logger = logging.getLogger(__name__)
SIN_DATOS = 'Sin información histórica'
GEOGRAFIA = {Predio: 'predios', Huerto: 'huertos', Cuartel: 'cuarteles'}
MODULOS = {
    'observaciones': 'Observaciones de jornada',
    'personal': 'Personal', 'cuadrillas': 'Cuadrillas', 'tarifas': 'Tarifas',
    'predios': 'Predios', 'huertos': 'Huertos', 'cuarteles': 'Cuarteles',
    'invitaciones': 'Invitaciones', 'jornadas': 'Jornadas',
    'reportes': 'Reportes', 'sesiones': 'Sesiones',
}
ACCIONES = {
    'bin': 'Bin registrado', 'retirar': 'Observación retirada',
    'crear': 'Creación', 'editar': 'Modificación', 'eliminar': 'Eliminación',
    'activar': 'Cuenta activada', 'desactivar': 'Cuenta desactivada',
    'cargo': 'Cambio de cargo', 'asignar': 'Cambio de asignación',
    'tarifa': 'Tarifa actualizada', 'cierre': 'Jornada cerrada',
    'emitir': 'Invitación creada', 'consumir': 'Invitación utilizada',
    'consultar': 'Consulta de resultados', 'solicitar': 'Solicitud de PDF', 'generar': 'PDF generado',
    'respuesta': 'Respuesta PDF emitida', 'validar_pdf': 'PDF de cierre generado',
    'inicio': 'Inicio de sesión', 'salida': 'Solicitud de cierre de sesión',
}


def activa():
    return getattr(settings, 'ACTIVIDAD_ADMIN_ACTIVA', False) is True


def _rol(usuario):
    if es_administrador(usuario):
        return 'Administrador'
    if es_recursos_humanos(usuario):
        return 'Recursos Humanos'
    if es_planillera(usuario):
        return 'Planillera/o'
    if es_jefe_cuadrilla(usuario):
        return 'Jefe/a de Cuadrilla'
    perfil = getattr(usuario, 'trabajador', None)
    return 'Temporero/a' if perfil and perfil.cargo.casefold() == 'temporero/a' else SIN_DATOS


def _persistir(evento):
    # La operación principal ya se confirmó. También cubre la pérdida del acuse.
    for intento in range(2):
        try:
            evento.save(force_insert=True)
            return
        except Exception as error:
            try:
                if ActividadAdministrativa.objects.filter(pk=evento.pk).exists():
                    return
            except Exception:
                pass
            if intento:
                logger.error('Actividad sin confirmar: %s %s %s (%s)', evento.pk,
                             evento.modulo, evento.accion, type(error).__name__)


def registrar(usuario, modulo, accion, entidad, detalle='', *, operacion=None):
    if not activa():
        return
    try:
        # Solo hechos irrepetibles o pasos de una misma respuesta comparten clave.
        if accion in ('crear', 'emitir', 'consumir', 'cierre', 'bin', 'validar_pdf'):
            operacion = entidad
        clave = (uuid.uuid5(uuid.NAMESPACE_URL, f'agrokodit/{modulo}/{accion}/{operacion}')
                 if operacion is not None else uuid.uuid4())
        evento = ActividadAdministrativa(id=clave, fecha=timezone.now(), responsable=str(usuario.pk),
            rol=_rol(usuario), modulo=modulo, accion=accion, entidad=str(entidad), detalle=detalle)
        transaction.on_commit(lambda: _persistir(evento))
    except Exception as error:
        logger.error('Actividad no preparada: %s %s (%s)', modulo, accion, type(error).__name__)


@receiver(user_logged_in)
def inicio(sender, user, **kwargs):
    if activa():
        registrar(user, 'sesiones', 'inicio', user.pk)


@receiver(user_logged_out)
def salida(sender, user, **kwargs):
    # Django emite la señal antes del vaciado de la sesión.
    if activa() and user is not None:
        registrar(user, 'sesiones', 'salida', user.pk)
