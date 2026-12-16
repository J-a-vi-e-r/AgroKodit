"""Rutas futuras de reportes: apagadas hasta verificar y activar 0018."""
import json
import logging
from django.utils import timezone
from django.utils.crypto import salted_hmac, constant_time_compare
import uuid
from . import actividad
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


class _PDF(HttpResponse):
    """El servidor agotó el cuerpo WSGI. No acredita recepción, apertura ni guardado."""
    def __iter__(self):
        yield from super().__iter__()
        if self.al_emitir:
            emitir, self.al_emitir = self.al_emitir, None
            emitir()


def _solicitud(usuario, jornada_id, tipo):
    if not actividad.activa():
        return None
    operacion = uuid.uuid4()
    detalle = f'{tipo} · Solicitud {operacion.hex[:12]}'

    def marcar(paso):
        actividad.registrar(usuario, 'reportes', paso, jornada_id, detalle, operacion=operacion)

    marcar('solicitar')
    return marcar


def _respuesta_pdf(contenido, marcar):
    if marcar is None:
        return HttpResponse(contenido, content_type='application/pdf')
    marcar('generar')
    respuesta = _PDF(contenido, content_type='application/pdf')
    respuesta.al_emitir = lambda: marcar('respuesta')
    return respuesta


def _comprobar():
    if not servicio.habilitados():
        raise Http404
    try:
        servicio.comprobar_esquema()
    except ValidationError as error:
        return JsonResponse({'error': ' '.join(error.messages)}, status=503)


@login_required
@require_GET
@never_cache
def lista(request):
    fallo = _comprobar()
    if fallo is not None:
        return fallo
    consulta = servicio.reportes_autorizados(request.user).select_related('jornada').order_by('-creada_en', 'jornada_id')
    pagina = Paginator(consulta, 25).get_page(request.GET.get('pagina'))
    from datetime import date
    filas = []
    for reporte in pagina:
        try:
            datos = servicio.datos_reporte(reporte)
            fecha = date.fromisoformat(datos['fecha'])
        except (ValidationError, TypeError, ValueError):
            filas.append({'id': reporte.pk, 'fecha': reporte.creada_en, 'nombre': 'Reporte pendiente de revisión', 'disponible': False})
        else:
            filas.append({'id': reporte.pk, 'fecha': fecha, 'nombre': datos['cuadrilla']['nombre'],
                          'entregas': datos['entregas_registradas'], 'bines': len(datos['bines']), 'disponible': True,
                          'hora': reporte.jornada.cerrada_en, 'responsable': datos['responsable'],
                          'rol': datos.get('rol_cierre', 'Planillera/o')})
    return render(request, 'administracion/reportes_jornada.html', {'reportes': filas, 'pagina': pagina, 'planilla': es_planillera(request.user)})


@login_required
@require_GET
@never_cache
def pdf(request, jornada_id):
    fallo = _comprobar()
    if fallo is not None:
        return fallo
    consulta = servicio.reportes_autorizados(request.user, jornada_id)
    reporte = get_object_or_404(consulta, pk=jornada_id)
    from . import documentos
    if documentos.activos():
        return _emitir(request, reporte)
    marcar = _solicitud(request.user, jornada_id, 'Confirmado')
    try:
        contenido = servicio.generar_pdf(servicio.datos_reporte(reporte),
                                          planillera=request.user if es_planillera(request.user) else None,
                                          jefe=not es_administrador(request.user) and not es_planillera(request.user))
    except (ValidationError, ValueError) as error:
        mensaje = ' '.join(error.messages) if isinstance(error, ValidationError) else 'El reporte requiere revisión de integridad.'
        return HttpResponse(mensaje + ' El cierre y su instantánea se conservan.', status=409, content_type='text/plain; charset=utf-8')
    except Exception as error:
        logger.error('PDF no disponible: %s', type(error).__name__)
        return HttpResponse('No se pudo generar el PDF. El cierre y su instantánea se conservan; puedes reintentar.', status=503, content_type='text/plain; charset=utf-8')
    respuesta = _respuesta_pdf(contenido, marcar)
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
        jornada, datos, token = servicio.preparar_revision(request.user, jornada_id, preliminar=request.GET.get('formato') == 'pdf')
    except ValidationError as error:
        return JsonResponse({'error': ' '.join(error.messages)}, status=409)
    if request.GET.get('formato') == 'pdf':
        from . import documentos
        if documentos.activos():
            return _emitir(request, jornada_previa=jornada)
        marcar = _solicitud(request.user, jornada_id, 'Preliminar')
        contenido = servicio.generar_pdf(datos, preliminar=True, planillera=request.user)
        respuesta = _respuesta_pdf(contenido, marcar)
        respuesta['Content-Disposition'] = f'attachment; filename="AgroKODIT-preliminar-{jornada_id}.pdf"'
        respuesta['X-Content-Type-Options'] = 'nosniff'
        return respuesta
    return JsonResponse({'token': token, 'fecha': datos['fecha'], 'cuadrilla': datos['cuadrilla']['nombre'],
        'entregas': datos['entregas_registradas'], 'trabajadores': datos['trabajadores_con_entregas'],
        'bines': len(datos['bines']), 'modalidad': datos['modalidad'],
        'puede_cerrar': bool((datos['entregas'] and datos['bines']) if datos['modalidad'] == 'COLECTIVO_BIN' else datos['entregas'] or datos['bines']),
        'aviso': 'El sistema solo comprueba este dispositivo; confirma la revisión de los otros equipos utilizados.'})


@login_required
@require_POST
@never_cache
def finalizar(request, jornada_id):
    fallo = _comprobar() if servicio.habilitados() else None
    if fallo is not None:
        return fallo
    try:
        pendientes = forms.IntegerField(min_value=0).clean(request.POST.get('pendientes_dispositivo'))
        reporte = servicio.finalizar_con_reporte(usuario=request.user, jornada_id=jornada_id,
            token=request.POST.get('revision', ''), confirmado=request.POST.get('confirmar') == 'on',
            pendientes_dispositivo=pendientes, otros_dispositivos_revisados=request.POST.get('otros_dispositivos') == 'on',
            motivo=request.POST.get('motivo', ''))
    except ValidationError as error:
        return JsonResponse({'error': ' '.join(error.messages)}, status=409)
    if not servicio.habilitados():
        return JsonResponse(dict(cerrada=True, cuadrilla=str(reporte.cuadrilla_id), fecha=reporte.fecha.isoformat()))
    # La instantánea ya está guardada. Un fallo de presentación nunca repite el cierre.
    aviso = ''
    try:
        from . import documentos
        if documentos.activos():
            from .pdf_roles import componer
            alcance = documentos.autorizar(request.user, {}, historico=reporte)
            componer(documentos.preparar(request.user, *alcance, modalidad='detallado'))
        else:
            servicio.generar_pdf(servicio.datos_reporte(reporte), jefe=not es_administrador(request.user))
        actividad.registrar(request.user, 'reportes', 'validar_pdf', jornada_id, 'Comprobación interna del cierre')
    except Exception as error:
        logger.error('Cierre conservado; PDF pendiente: %s', type(error).__name__)
        aviso = 'Jornada finalizada. La instantánea está guardada; el PDF requiere revisión y puede reintentarse sin cerrar otra vez.'
    return JsonResponse({'cerrada': True, 'cuadrilla': str(reporte.jornada.cuadrilla_id),
        'fecha': reporte.jornada.fecha.isoformat(), 'reportes_url': reverse('reportes_jornada'),
        'pdf_url': reverse('reporte_jornada_pdf', args=[reporte.pk]), 'aviso': aviso})


def _catalogo(consulta, padre=None):
    campos = ['pk', 'nombre'] + ([padre] if padre else [])
    return [[str(pk), nombre, str(resto[0]) if resto else '']
            for pk, nombre, *resto in consulta.order_by('nombre', 'pk').values_list(*campos)]


@never_cache
@login_required
@require_GET
def panel(request):
    from . import documentos as d
    if not d.panel_activo():
        raise Http404
    rol = d.rol_documento(request.user)
    opciones = {}
    if rol == d.ADMIN:
        opciones = {'predio': _catalogo(d.Predio.objects.all()),
                    'huerto': _catalogo(d.Huerto.objects.all(), 'predio_id'),
                    'cuartel': _catalogo(d.Cuartel.objects.all(), 'huerto_id'),
                    'cuadrilla': _catalogo(d.Cuadrilla.objects.all(), 'cuartel_id')}
    elif rol == d.JEFE:
        opciones['cuadrilla'] = _catalogo(d.cuadrillas_del_jefe(request.user))
    elif rol == d.PLANILLA:
        opciones['cuadrilla'] = _catalogo(d.cuadrillas_asignadas(request.user))
    return render(request, 'administracion/panel_reportes.html', {
        'periodos': ['Hoy', 'Ayer', 'Esta semana', 'Semana anterior', 'Este mes', 'Mes anterior', 'Personalizado'],
        'opciones': opciones, 'rol': rol, 'hoy': timezone.localdate(),
        'admin': rol == d.ADMIN, 'jefe': rol == d.JEFE, 'planilla': rol == d.PLANILLA,
        'personal': rol == d.PERSONAL,
    })


def _firma(request, datos):
    # Solo huella de comparación. Cada emisión vuelve a resolver permisos y alcance.
    contenido = {k: v for k, v in datos.items() if k != 'emision'}
    base = [str(request.user.pk), sorted(request.GET.items()), contenido]
    return salted_hmac('panel-reportes', json.dumps(base, default=str), algorithm='sha256').hexdigest()


@never_cache
@login_required
@require_GET
def resultados(request):
    from . import documentos
    if not documentos.panel_activo():
        raise Http404
    fallo = _comprobar()
    if fallo is not None:
        return fallo
    try:
        alcance = documentos.autorizar(request.user, request.GET)
    except ValidationError:
        return JsonResponse({'error': 'Revisa el alcance y el periodo de 1 a 31 días, hasta hoy.'}, status=400)
    rol, grupo, inicio, fin = alcance
    modo = request.GET.get('modalidad', 'resumido')
    try:
        doc = documentos.preparar(request.user, *alcance, modalidad=modo)
    except (ValueError, ValidationError):
        return JsonResponse({'error': 'La información histórica requiere revisión.'}, status=409)
    except Exception as exc:
        logger.error('Consulta de reportes (%s)', type(exc).__name__)
        return JsonResponse({'error': 'No se pudo consultar. Intenta de nuevo.'}, status=503)
    if actividad.activa():
        actividad.registrar(request.user, 'reportes', 'consultar', grupo.pk if grupo else request.user.pk,
                            f'{rol} {modo} {inicio} / {fin}')
    avisos = [texto for nombre, texto in doc['notas']
              if nombre in ('Sin ubicación histórica', 'Información parcial', 'Importes en pesos chilenos')]
    return JsonResponse(dict(titulo=doc['titulo'], periodo=doc['periodo'], alcance=doc['contexto'][0],
                             cifras=list(dict(doc['indicadores'] + doc['extras']).items()),
                             vacio=not doc['hay_produccion'], avisos=avisos, firma=_firma(request, doc)))


@never_cache
@login_required
@require_GET
def documento(request):
    from . import documentos
    if not documentos.activos():
        raise Http404
    fallo = _comprobar()
    if fallo is not None:
        return fallo
    return _emitir(request)


def _emitir(request, historico=None, jornada_previa=None):
    from . import documentos
    try:
        if jornada_previa:
            alcance = (documentos.PLANILLA, jornada_previa.cuadrilla, jornada_previa.fecha, jornada_previa.fecha)
        else:
            alcance = documentos.autorizar(request.user, request.GET, historico=historico)
    except ValidationError:
        return HttpResponse('Revisa la cuadrilla y el periodo de 1 a 31 días.', status=400)
    rol, grupo, inicio, fin = alcance
    referencia = historico.pk if historico else (grupo.pk if grupo else request.user.pk)
    modalidad = 'detallado' if historico or jornada_previa else request.GET.get('modalidad', 'resumido')
    uso = request.headers.get('X-Documento', 'descarga')
    firma = request.headers.get('X-Consulta')
    if uso not in ('vista', 'descarga') or ((firma is not None or uso == 'vista') and not documentos.panel_activo()):
        raise Http404
    marcar = _solicitud(request.user, referencia, f'{rol} {modalidad} {uso} {inicio} / {fin}')
    try:
        from .pdf_roles import componer
        datos = documentos.preparar(request.user, *alcance, modalidad=modalidad)
        if firma is not None and not constant_time_compare(firma, _firma(request, datos)):
            return HttpResponse('Los datos cambiaron. Actualiza la consulta.', status=409)
        respuesta = _respuesta_pdf(componer(datos), marcar)
    except (ValidationError, ValueError):
        return HttpResponse('Hay información histórica por revisar.', status=409)
    except Exception as error:
        logger.error('Documento no disponible (%s)', type(error).__name__)
        return HttpResponse('No se pudo generar el documento. Vuelve a intentarlo.', status=503)
    disposicion = 'inline' if uso == 'vista' else 'attachment'
    respuesta['Content-Disposition'] = f'{disposicion}; filename="AgroKODIT-reporte.pdf"'
    respuesta['X-Content-Type-Options'] = 'nosniff'
    respuesta['Cache-Control'] = 'private, no-store'
    return respuesta
