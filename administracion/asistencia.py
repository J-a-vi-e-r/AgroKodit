"""Asistencia diaria independiente de la cosecha. Solo se escribe desde la lista del jefe."""
from collections import Counter
from contextlib import nullcontext
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.conf import settings
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from pymongo.errors import PyMongoError

from .models import Asistencia, MiembroCuadrilla, RegistroCosecha, Trabajador
from .panel_jefe import contar_marcas, cuadrillas_del_jefe, elegible
from .servicios_cuadrillas import obtener_jornada, reservar_jornada


def _firma(valor):
    return salted_hmac('asistencia', valor, algorithm='sha256').hexdigest()


def lista(cuadrilla, fecha, hoy, jornada):
    cerrada = bool(jornada and jornada.cerrada_en)
    marcas = {m.trabajador_id: m for m in Asistencia.objects.filter(
        cuadrilla=cuadrilla, fecha=fecha)}
    # No reconstruir la nómina de días pasados a partir de la actual.
    actuales = set()
    if fecha == hoy and not cerrada:
        actuales = set(MiembroCuadrilla.objects.filter(cuadrilla=cuadrilla)
                       .values_list('trabajador_id', flat=True))
    personas = list(Trabajador.objects.filter(pk__in=list(actuales | marcas.keys()))
                    .only('usuario', 'cargo', 'cuartel_asignado'))
    usuarios = User.objects.only('first_name', 'last_name', 'is_active').in_bulk(
        [t.usuario_id for t in personas])
    produjeron = set(RegistroCosecha.objects.filter(jornada_cuadrilla=jornada)
                     .values_list('trabajador_id', flat=True)) if jornada else set()
    filas = []
    for persona in personas:
        usuario = usuarios.get(persona.usuario_id)
        marca = marcas.get(persona.pk)
        editable = persona.pk in actuales and elegible(persona, usuario, cuadrilla)
        if not editable and not marca:
            continue
        nombre = (usuario.get_full_name() if usuario else '') or 'Sin nombre'
        # Identificador de formulario ligado a esta lista, sin exponer RUT ni QR.
        campo = 'm_' + _firma(f'{cuadrilla.pk}/{fecha}/{persona.pk}')[:32]
        filas.append(dict(nombre=nombre, campo=campo, editable=editable, trabajador=persona.pk,
                          estado=marca.estado if marca else '', marca=marca,
                          produccion=persona.pk in produjeron))
    filas.sort(key=lambda f: (f['nombre'].casefold(), f['campo']))
    nombres = Counter(f['nombre'].casefold() for f in filas)
    for fila in filas:
        if nombres[fila['nombre'].casefold()] > 1 or fila['nombre'] == 'Sin nombre':
            fila['distintivo'] = fila['trabajador'][-5:]
    conteo = contar_marcas([f['estado'] for f in filas])
    version = _firma(str([(f['campo'], f['editable'], f['estado'],
                          f['marca'].actualizada_en if f['marca'] else None) for f in filas]))
    return dict(filas=filas, conteo=conteo, version=version, cerrada=cerrada,
                editable=any(f['editable'] for f in filas))


def _guardar(datos, contexto, usuario, cuadrilla, fecha, jornada):
    filas = {f['campo']: f for f in contexto['filas'] if f['editable']}
    campos = set(datos) - {'csrfmiddlewaretoken', 'fecha', 'version'}
    if (campos != filas.keys() or not filas or not datos.get('version')
            or any(len(datos.getlist(k)) != 1 for k in datos)
            or any(datos[k] not in dict(Asistencia.ESTADOS) for k in filas)):
        return 400, 'Revisa los integrantes y vuelve a abrir la lista.'
    cambios = [f for k, f in filas.items() if datos[k] != f['estado']]
    if not cambios:
        return None  # Reenvío idéntico, incluso si se perdió la respuesta.
    if datos['version'] != contexto['version']:
        return 409, 'La lista cambió. Recarga y revisa las marcas antes de guardar.'
    # Reservar solo después de validar el formulario completo y solo si hay cambios.
    with reservar_jornada(jornada) if jornada else nullcontext():
        nuevas = []
        correcciones = {}
        for fila in cambios:
            marca = fila['marca']
            estado = datos[fila['campo']]
            if marca:
                correcciones.setdefault(estado, []).append(marca.pk)
            else:
                nuevas.append(Asistencia(cuadrilla=cuadrilla, trabajador_id=fila['trabajador'],
                                         fecha=fecha, estado=estado, responsable=usuario))
        # La lista se validó dentro de la transacción. update no aplica auto_now.
        for estado, claves in correcciones.items():
            total = Asistencia.objects.filter(pk__in=claves, cuadrilla=cuadrilla, fecha=fecha).update(
                estado=estado, responsable=usuario, actualizada_en=timezone.now())
            if total != len(claves):
                raise ValidationError('La lista cambió.')
        if nuevas:
            Asistencia.objects.bulk_create(nuevas)
    return None


def _registrar(request, clave, fecha):
    atomic = transaction.atomic
    if connection.vendor == 'mongodb':
        from django_mongodb_backend.transaction import atomic
    with atomic():
        usuario = get_object_or_404(User, pk=request.user.pk, is_active=True)
        grupo = get_object_or_404(cuadrillas_del_jefe(usuario), pk=clave)
        jornada = obtener_jornada(grupo, fecha)
        if jornada and (jornada.cerrada_en or jornada.bloqueo):
            return 409, 'La jornada está cerrada u ocupada. Actualiza la lista.'
        hoy = timezone.localdate()
        if fecha != hoy:
            return 400, 'Solo puedes guardar la asistencia de hoy.'
        contexto = lista(grupo, fecha, hoy, jornada)
        return _guardar(request.POST, contexto, usuario, grupo, fecha, jornada)


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def asistencia(request, cuadrilla_id):
    if not getattr(settings, "ASISTENCIA_ACTIVA", True):
        raise Http404
    hoy = timezone.localdate()
    guardar = request.method == 'POST'
    try:
        fecha = date.fromisoformat(request.POST.get('fecha', '') if guardar
                                   else request.GET.get('fecha', hoy.isoformat()))
        if fecha > hoy:
            raise ValueError
    except ValueError:
        return JsonResponse({'error': 'Elige una fecha válida de hoy o anterior.'}, status=400)
    if guardar:
        try:
            error = _registrar(request, cuadrilla_id, fecha)
        except ValidationError:
            error = 409, 'La jornada cambió. Actualiza la lista.'
        except (DatabaseError, PyMongoError) as exc:
            from .errores_mongo import es_duplicado
            causa = exc.__cause__ or exc
            if es_duplicado(exc) or getattr(causa, 'code', None) == 112:
                return JsonResponse({'error': 'Otro envío coincidió con el tuyo. Revisa la lista.'}, status=409)
            error = 503, 'No se pudo confirmar el guardado. Reintenta o recarga para verificar.'
        if error:
            return JsonResponse({'error': error[1]}, status=error[0])
        messages.success(request, 'Asistencia guardada.')
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'guardada': True})
        return redirect('asistencia_jefe', cuadrilla_id=cuadrilla_id)
    grupo = get_object_or_404(cuadrillas_del_jefe(request.user).select_related('cuartel__huerto'), pk=cuadrilla_id)
    return render(request, 'administracion/asistencia.html', {
        'grupo': grupo, 'estados': Asistencia.ESTADOS, 'fecha': fecha, 'hoy': hoy,
        **lista(grupo, fecha, hoy, obtener_jornada(grupo, fecha)),
    })
