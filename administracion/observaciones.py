"""Observaciones privadas, sin crear jornadas ni alimentar la cola offline."""
import uuid
from datetime import date

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, IntegrityError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods
from pymongo.errors import PyMongoError

from . import actividad
from .errores_mongo import es_duplicado
from .models import ObservacionJornada as Nota, Cuadrilla, JornadaCuadrilla
from .panel_jefe import cuadrillas_del_jefe
from .permisos import es_administrador_lectura


def activas():
    return getattr(settings, 'OBSERVACIONES_ACTIVAS', False) is True


def _ultima(grupo, fecha):
    return Nota.objects.filter(cuadrilla_id=grupo, fecha=fecha).order_by('-version').first()


def _insertar(grupo, fecha, anterior, **datos):
    # Edición y cierre compiten por la misma clave primaria, incluso sin nota previa.
    version = anterior.version + 1 if anterior else 1
    clave = uuid.uuid5(grupo, f'{fecha.isoformat()}/{version}')
    return Nota.objects.create(id=clave, cuadrilla_id=grupo, fecha=fecha, version=version, **datos)


def sellar(jornada, usuario, momento):
    anterior = _ultima(jornada.cuadrilla_id, jornada.fecha)
    if anterior and anterior.cierre:
        raise ValidationError('La observación ya está cerrada.')
    try:
        _insertar(jornada.cuadrilla_id, jornada.fecha, anterior, cierre=jornada.pk,
                  responsable=str(usuario.pk), momento=momento)
    except (DatabaseError, PyMongoError):
        raise ValidationError('No se confirmó el cierre. Actualiza la jornada y reintenta.') from None


def _vigente(ultima):
    if ultima and ultima.cierre:
        if ultima.version == 1:
            return None
        return Nota.objects.get(cuadrilla_id=ultima.cuadrilla_id, fecha=ultima.fecha,
                                version=ultima.version - 1)
    return ultima


def complemento(usuario, jornada):
    if not activas():
        return None
    if not es_administrador_lectura(usuario):
        get_object_or_404(cuadrillas_del_jefe(usuario), pk=jornada.cuadrilla_id)
    sello = _ultima(jornada.cuadrilla_id, jornada.fecha)
    if not jornada.cerrada_en or not sello or sello.cierre != jornada.pk:
        return None
    nota = _vigente(sello)
    if nota and nota.texto:
        return dict(texto=nota.texto, responsable=nota.responsable, nombre=nota.nombre,
                    momento=nota.momento.isoformat(), revision=str(nota.pk))


def contexto(grupo, fecha, cerrada):
    ultima = _ultima(grupo.pk, fecha)
    return dict(grupo=grupo, fecha=fecha, nota=_vigente(ultima),
                cerrada=cerrada or bool(ultima and ultima.cierre),
                editable=fecha == timezone.localdate() and not cerrada and not (ultima and ultima.cierre))


def _confirmar(nota):
    return JsonResponse(dict(ok=True, version=nota.version, texto=nota.texto, nombre=nota.nombre,
                             momento=timezone.localtime(nota.momento).strftime('%d/%m/%Y %H:%M')))


def _error(mensaje, estado=400):
    return JsonResponse({'error': mensaje}, status=estado)


@never_cache
@login_required
@sensitive_post_parameters('texto')
@require_http_methods(['GET', 'POST'])
def observacion(request, cuadrilla_id):
    if not activas():
        raise Http404
    usuario = request.user
    admin = es_administrador_lectura(usuario)
    if admin and request.method == 'POST':
        raise PermissionDenied
    grupo = get_object_or_404(Cuadrilla if admin else cuadrillas_del_jefe(usuario), pk=cuadrilla_id)
    hoy = timezone.localdate()
    datos = request.POST if request.method == 'POST' else request.GET
    try:
        fecha = date.fromisoformat(datos.get('fecha', hoy.isoformat() if request.method == 'GET' else ''))
    except ValueError:
        return _error('Fecha inválida.')
    if fecha > hoy:
        return _error('No puedes consultar fechas futuras.')
    jornada = JornadaCuadrilla.objects.filter(cuadrilla_id=grupo.pk, fecha=fecha).first()
    if request.method == 'GET':
        info = contexto(grupo, fecha, bool(jornada and jornada.cerrada_en))
        info['editable'] = False
        return render(request, 'administracion/consulta_observacion.html', {'obs': info, 'hoy': hoy})
    if fecha != hoy or (jornada and (jornada.cerrada_en or jornada.bloqueo)):
        return _error('Solo puedes editar hoy, antes del cierre y con la jornada disponible.', 409)
    anterior = _ultima(grupo.pk, fecha)
    conflicto = 'La jornada o la observación cambió. Actualiza la página antes de editar.'
    if (anterior and anterior.cierre) or datos.get('version') != str(anterior.version if anterior else 0):
        return _error(conflicto, 409)
    accion = datos.get('accion', 'guardar')
    texto = datos.get('texto', '').replace('\r\n', '\n').strip()
    if accion == 'retirar' and anterior and anterior.texto:
        texto = ''
    elif accion != 'guardar' or not texto or len(texto) > 500:
        return _error('Escribe una observación de 1 a 500 caracteres.')
    if anterior and anterior.texto == texto:
        return _confirmar(anterior)
    try:
        fila = _insertar(grupo.pk, fecha, anterior, texto=texto, responsable=str(usuario.pk),
                         nombre=usuario.get_full_name())
    except (DatabaseError, PyMongoError) as error:
        if isinstance(error, IntegrityError) or es_duplicado(error):
            return _error(conflicto, 409)
        return _error('No fue posible confirmar el guardado. Revisa la jornada antes de reintentar.', 503)
    tipo = 'retirar' if not texto else ('editar' if anterior and anterior.texto else 'crear')
    actividad.registrar(usuario, 'observaciones', tipo, fila.pk, operacion=fila.pk)
    return _confirmar(fila)
