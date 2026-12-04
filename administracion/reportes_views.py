"""Rutas futuras de reportes: apagadas hasta verificar y activar 0018."""
import logging
from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from .models import ReporteJornada
from .permisos import es_planillera, es_administrador_lectura as es_administrador
from . import reportes_jornada as servicio
logger = logging.getLogger(__name__)


def _comprobar():
    if not servicio.habilitados():
        raise Http404
    try:
        servicio.comprobar_esquema()
    except ValidationError as error:
        return JsonResponse({'error': ' '.join(error.messages)}, status=503)


def _lector(request):
    if not (es_administrador(request.user) or es_planillera(request.user)):
        raise PermissionDenied


@login_required
@require_GET
@never_cache
def lista(request):
    fallo = _comprobar()
    if fallo is not None:
        return fallo
    _lector(request)
    consulta = ReporteJornada.objects.order_by('-creada_en', 'jornada_id')
    if not es_administrador(request.user):
        consulta = consulta.filter(responsable_id=request.user.pk)
    pagina = Paginator(consulta, 25).get_page(request.GET.get('pagina'))
    filas = []
    for reporte in pagina:
        try:
            datos = servicio.datos_reporte(reporte)
        except (ValidationError, ValueError):
            filas.append({'id': reporte.pk, 'fecha': reporte.creada_en, 'nombre': 'Reporte pendiente de revisión', 'disponible': False})
        else:
            filas.append({'id': reporte.pk, 'fecha': datos['fecha'], 'nombre': datos['cuadrilla']['nombre'],
                          'entregas': datos['entregas_registradas'], 'bines': len(datos['bines']), 'disponible': True})
    return render(request, 'administracion/reportes_jornada.html', {'reportes': filas, 'pagina': pagina})


@login_required
@require_GET
@never_cache
def pdf(request, jornada_id):
    fallo = _comprobar()
    if fallo is not None:
        return fallo
    _lector(request)
    consulta = ReporteJornada.objects.all()
    if not es_administrador(request.user):
        consulta = consulta.filter(responsable_id=request.user.pk)
    reporte = get_object_or_404(consulta, pk=jornada_id)
    try:
        contenido = servicio.generar_pdf(servicio.datos_reporte(reporte))
    except (ValidationError, ValueError) as error:
        mensaje = ' '.join(error.messages) if isinstance(error, ValidationError) else 'El reporte requiere revisión de integridad.'
        return HttpResponse(mensaje + ' El cierre y su instantánea se conservan.', status=409, content_type='text/plain; charset=utf-8')
    except Exception as error:
        logger.error('PDF no disponible: %s', type(error).__name__)
        return HttpResponse('No se pudo generar el PDF. El cierre y su instantánea se conservan; puedes reintentar.', status=503, content_type='text/plain; charset=utf-8')
    respuesta = HttpResponse(contenido, content_type='application/pdf')
    respuesta['Content-Disposition'] = f'attachment; filename="AgroKODIT-jornada-{jornada_id}.pdf"'
    respuesta['X-Content-Type-Options'] = 'nosniff'
    return respuesta


@login_required
@require_GET
@never_cache
def revision(request, jornada_id):
    fallo = _comprobar()
    if fallo is not None:
        return fallo
    try:
        jornada, datos, token = servicio.preparar_revision(request.user, jornada_id)
    except ValidationError as error:
        return JsonResponse({'error': ' '.join(error.messages)}, status=409)
    if request.GET.get('formato') == 'pdf':
        contenido = servicio.generar_pdf(datos, preliminar=True)
        respuesta = HttpResponse(contenido, content_type='application/pdf')
        respuesta['Content-Disposition'] = f'attachment; filename="AgroKODIT-preliminar-{jornada_id}.pdf"'
        respuesta['X-Content-Type-Options'] = 'nosniff'
        return respuesta
    return JsonResponse({'token': token, 'fecha': datos['fecha'], 'cuadrilla': datos['cuadrilla']['nombre'],
        'entregas': datos['entregas_registradas'], 'trabajadores': datos['trabajadores_con_entregas'],
        'bines': len(datos['bines']), 'modalidad': datos['modalidad'],
        'puede_cerrar': bool(datos['bines'] and (datos['entregas'] or datos['modalidad'] == 'INDIVIDUAL')),
        'aviso': 'El sistema solo comprueba este dispositivo; confirma la revisión de los otros equipos utilizados.'})


@login_required
@require_POST
@never_cache
def finalizar(request, jornada_id):
    fallo = _comprobar()
    if fallo is not None:
        return fallo
    try:
        pendientes = forms.IntegerField(min_value=0).clean(request.POST.get('pendientes_dispositivo'))
        reporte = servicio.finalizar_con_reporte(usuario=request.user, jornada_id=jornada_id,
            token=request.POST.get('revision', ''), confirmado=request.POST.get('confirmar') == 'on',
            pendientes_dispositivo=pendientes, otros_dispositivos_revisados=request.POST.get('otros_dispositivos') == 'on')
    except ValidationError as error:
        return JsonResponse({'error': ' '.join(error.messages)}, status=409)
    # La instantánea ya está guardada. Un fallo de presentación nunca repite el cierre.
    aviso = ''
    try:
        servicio.generar_pdf(servicio.datos_reporte(reporte))
    except Exception as error:
        logger.error('Cierre conservado; PDF pendiente: %s', type(error).__name__)
        aviso = 'Jornada finalizada. La instantánea está guardada; el PDF requiere revisión y puede reintentarse sin cerrar otra vez.'
    return JsonResponse({'cerrada': True, 'cuadrilla': str(reporte.jornada.cuadrilla_id),
        'fecha': reporte.jornada.fecha.isoformat(), 'reportes_url': reverse('reportes_jornada'),
        'pdf_url': reverse('reporte_jornada_pdf', args=[reporte.pk]), 'aviso': aviso})
