"""Formulario de RR. HH. para una incorporación inicial, sin gestiones generales."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from pymongo.errors import PyMongoError

from .asignaciones_personal import AsignarCuadrillaForm, asignar_pendiente, exigir_rrhh, validar_pendiente
from .models import Trabajador


@login_required
@require_http_methods(['GET', 'POST'])
@never_cache
def asignar(request, rut):
    exigir_rrhh(request.user)
    trabajador = get_object_or_404(Trabajador.objects.prefetch_related('usuario'), pk=rut)
    try:
        validar_pendiente(trabajador)
    except ValidationError as error:
        # No mostrar identidades de cuentas privilegiadas o ajenas a este flujo.
        return render(request, 'administracion/asignar_cuadrilla_rrhh.html', {
            'gestion_personal': True, 'no_disponible': ' '.join(error.messages)}, status=409)
    formulario = AsignarCuadrillaForm(request.POST if request.method == 'POST' else None,
                                     usuario=request.user)
    status = 200
    if request.method == 'POST':
        status = 400
        if formulario.is_valid():
            try:
                grupo = asignar_pendiente(usuario=request.user, rut=trabajador.pk, datos=request.POST)
            except ValidationError as error:
                formulario.add_error(None, error)
                status = 409
            except (DatabaseError, PyMongoError, RuntimeError):
                formulario.add_error(None, 'No se pudo confirmar la asignación. Actualiza la lista antes de reintentar.')
                status = 503
            else:
                from .actividad import registrar
                registrar(request.user, 'personal', 'asignar', trabajador.usuario_id, f'Cuadrilla {grupo.pk}')
                messages.success(request, 'Asignación confirmada: {} · {}. Su historial se conserva.'.format(
                    grupo.nombre, grupo.cuartel.nombre))
                return redirect(reverse('recursos_humanos') + '?asignacion=pendientes')
        # Solo al volver a mostrar el formulario hacen falta las demás opciones.
        formulario.cargar_opciones(request.user)
    return render(request, 'administracion/asignar_cuadrilla_rrhh.html', {
        'gestion_personal': True, 'trabajador': trabajador, 'formulario': formulario,
        'hay_cuadrillas': bool(formulario.grupos)}, status=status)
