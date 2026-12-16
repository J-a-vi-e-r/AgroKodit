from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST
from pymongo.errors import PyMongoError

from . import perfil


@never_cache
@login_required
@require_http_methods(['GET', 'POST'])
@sensitive_post_parameters()
def mi_perfil(request):
    try:
        cuenta, datos = perfil.consultar(request.user)
    except (ValidationError, DatabaseError, PyMongoError):
        return render(request, 'administracion/mi_perfil.html', {'no_disponible': True}, status=503)
    formulario = perfil.PerfilForm(request.POST if request.method == 'POST' else None,
        initial={'email': cuenta.email, 'telefono': datos.telefono if datos else '',
                 'telefono_emergencia': datos.telefono_emergencia if datos else ''})
    estado = 200
    if request.method == 'POST':
        if formulario.is_valid():
            try:
                perfil.guardar(usuario=request.user, datos=request.POST)
            except (ValidationError, DatabaseError, PyMongoError, RuntimeError, NotImplementedError):
                formulario.add_error(None, 'No pudimos confirmar el guardado. Consulta tu perfil antes de reintentar.')
                estado = 503
            else:
                perfil.actualizar_recordatorio(
                    request, formulario.cleaned_data['email'], formulario.cleaned_data['telefono'])
                messages.success(request, 'Datos de contacto guardados.')
                return redirect('mi_perfil')
        else:
            estado = 400
    return render(request, 'administracion/mi_perfil.html', {'formulario': formulario,
        'aviso_version': perfil.VERSION_AVISO if not datos or datos.version_aviso_presentado != perfil.VERSION_AVISO else '',
        'nombre_cuenta': cuenta.get_full_name() or 'Mi cuenta'}, status=estado)


@never_cache
@login_required
@require_POST
@sensitive_post_parameters()
def posponer_contacto(request):
    if request.session.get('recordatorio_contacto') == 'pendiente':
        request.session['recordatorio_contacto'] = 'pospuesto'
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'cerrado': True})
    return redirect('inicio')


@never_cache
@login_required
@require_POST
@sensitive_post_parameters()
def aviso(request):
    json = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    if set(request.POST) - {'version', 'csrfmiddlewaretoken'} or len(request.POST.getlist('version')) != 1:
        return JsonResponse({'error': 'Petición de aviso inválida.'}, status=400)
    try:
        perfil.cerrar_aviso(usuario=request.user, version=request.POST.get('version'))
    except ValidationError:
        return JsonResponse({'error': 'El aviso cambió. Abre Mi perfil para consultar la versión actual.'}, status=400)
    except (DatabaseError, PyMongoError, RuntimeError, NotImplementedError):
        return JsonResponse({'error': 'No pudimos confirmar el cierre. Puedes reintentar.'}, status=503)
    request.session.pop('aviso_uso_pendiente', None)
    return JsonResponse({'cerrado': True}) if json else redirect('mi_perfil')
