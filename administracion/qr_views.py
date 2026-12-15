"""El QR identifica al trabajador; nunca concede permisos ni registra entregas."""
from django import forms
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import JsonResponse
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.utils import timezone
from datetime import timedelta
import re
import unicodedata
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from .forms import trabajadores_cosecha
from .models import Trabajador
from .permisos import (es_planillera, puede_gestionar_personal_lectura as puede_gestionar_personal,
                       es_administrador_lectura as es_administrador)
from .servicios_cuadrillas import datos_modalidad, disponibilidad, motivo_cierre


def clave_rut_busqueda(valor):
    # Solo para comparar; nunca concede autorización ni cambia el RUT guardado.
    return re.sub(r'[.\s-]', '', valor or '').upper()


def texto_busqueda(valor):
    return ''.join(c for c in unicodedata.normalize('NFD', valor.casefold()) if not unicodedata.combining(c))


def datos_identificacion(trabajador, miembro=None):
    cuartel = trabajador.cuartel_asignado
    huerto = cuartel.huerto if cuartel else None
    return {
        'trabajador': trabajador.pk, 'nombre': trabajador.usuario.get_full_name() or 'Nombre no disponible',
        'qr_uuid': str(trabajador.qr_uuid),
        'ultima': trabajador.ultima_entrega_en.isoformat() if trabajador.ultima_entrega_en else None,
        'cuartel': cuartel.nombre if cuartel else 'Sin cuartel asignado',
        'huerto': huerto.nombre if huerto else '', 'predio': huerto.predio.nombre if huerto else '',
        'unidad': huerto.get_tipo_unidad_display() if huerto else '',
        'tipo_unidad': huerto.tipo_unidad if huerto else '',
        'cuadrilla_id': str(miembro.cuadrilla_id) if miembro else None,
        'cuartel_id': str(trabajador.cuartel_asignado_id),
        **datos_modalidad(trabajador),
    }


@require_POST
@never_cache
def buscar(request):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Inicia sesión para buscar trabajadores. Tus pendientes se conservan.'}, status=401)
    if not es_planillera(request.user):
        return JsonResponse({'error': 'Esta búsqueda corresponde a Planillera/o.'}, status=403)
    try:
        consulta = forms.CharField(min_length=2, max_length=80).clean(request.POST.get('consulta'))
    except ValidationError:
        return JsonResponse({'error': 'Escribe al menos dos letras del nombre o el RUT completo.'}, status=400)
    encontrados = []
    # Consultas separadas: no introducir JOIN incompatibles con Djongo.
    autorizados = list(trabajadores_cosecha(request.user))
    usuarios = {u.pk: u for u in User.objects.filter(pk__in=[t.usuario_id for t in autorizados])
                .only('pk', 'first_name', 'last_name')}
    palabras = texto_busqueda(consulta).split()
    rut = clave_rut_busqueda(consulta)
    es_rut = bool(re.fullmatch(r'[0-9]{1,8}[0-9K]', rut))
    coincide_nombre_ajeno = False
    cierres = set()
    for trabajador in autorizados:
        usuario = usuarios.get(trabajador.usuario_id)
        if usuario is None:
            continue
        nombre = texto_busqueda(usuario.get_full_name())
        if not (rut == clave_rut_busqueda(trabajador.pk) if es_rut else all(palabra in nombre for palabra in palabras)):
            continue
        # Reutilizar el usuario consultado; no abrir una consulta por cada nombre.
        trabajador.usuario = usuario
        try:
            miembro, jornada = disponibilidad(request.user, trabajador)
        except PermissionDenied:
            continue
        if motivo := motivo_cierre(jornada):
            cierres.add(motivo)
            continue
        encontrados.append(datos_identificacion(trabajador, miembro))
        if es_rut or len(encontrados) == 20:
            break
    if not encontrados and not es_rut:
        # Solo un indicador de existencia; nunca devolver perfiles o asignaciones ajenas.
        permitidos = {t.pk for t in autorizados}
        perfiles = list(Trabajador.objects.filter(cargo__in=['Temporero/a', 'Temporero', 'TEMPORERO'])
                        .only('rut', 'usuario_id'))
        nombres = {u.pk: u.get_full_name() for u in User.objects.filter(pk__in=[t.usuario_id for t in perfiles])
                   .only('pk', 'first_name', 'last_name')}
        coincide_nombre_ajeno = any(t.pk not in permitidos and all(p in texto_busqueda(nombres.get(t.usuario_id, ''))
            for p in palabras) for t in perfiles)
    mensaje = ''
    if not encontrados:
        mensaje = (next(iter(cierres)) if len(cierres) == 1 else
                   'Las jornadas coincidentes ya están cerradas.' if cierres else
                   'No encontramos un trabajador autorizado con ese RUT.' if es_rut else
                   'Hay trabajadores registrados con ese nombre, pero no pertenecen a tus cuadrillas o cuarteles asignados'
                   if coincide_nombre_ajeno else
                   'No encontramos trabajadores con ese nombre')
    return JsonResponse({'trabajadores': encontrados, 'mensaje': mensaje})


def temporero(usuario):
    if not usuario.is_authenticated or not usuario.is_active or es_administrador(usuario):
        return False
    try:
        return usuario.trabajador.cargo.strip().casefold() in ('temporero/a', 'temporero')
    except Trabajador.DoesNotExist:
        return False


@require_GET
@never_cache
def mi_qr_datos(request):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Inicia sesión para abrir tu QR.'}, status=401)
    if not temporero(request.user):
        return JsonResponse({'error': 'Esta opción corresponde al QR propio de Temporero/a.'}, status=403)
    from .sesion_views import limite
    hasta = limite(request)
    if not hasta or hasta <= timezone.now():
        return JsonResponse({'error': 'Vuelve a iniciar sesión.'}, status=401)
    return JsonResponse({'qr': str(request.user.trabajador.qr_uuid), 'hasta': hasta.isoformat()})


@login_required
@require_GET
@never_cache
def mi_qr(request):
    if not temporero(request.user):
        raise PermissionDenied
    return render(request, 'administracion/mi_qr.html')


@require_GET
def mi_qr_publico(request):
    # Plantilla vacía, independiente de la identidad y sin token CSRF.
    respuesta = HttpResponse(render_to_string('administracion/mi_qr.html', {'offline_publica': True, 'offline_qr': True}))
    respuesta['Cache-Control'] = 'public, max-age=0, must-revalidate'
    return respuesta


@login_required
@require_GET
@never_cache
def identificar(request):
    if not es_planillera(request.user):
        raise PermissionDenied
    try:
        identificador = forms.UUIDField().clean(request.GET.get('identificador'))
    except ValidationError:
        return JsonResponse({'error': 'El QR no contiene un identificador válido.'}, status=400)
    trabajador = trabajadores_cosecha(request.user).filter(qr_uuid=identificador).first()
    try:
        if trabajador is None:
            raise PermissionDenied
        miembro, jornada = disponibilidad(request.user, trabajador)
        if motivo := motivo_cierre(jornada):
            return JsonResponse({'error': motivo}, status=409)
    except PermissionDenied:
        return JsonResponse({'error': 'Este trabajador no está autorizado para tu jornada. Revisa las asignaciones.'}, status=404)
    return JsonResponse(datos_identificacion(trabajador, miembro))


@login_required
@require_GET
@never_cache
def imprimir(request, identificador):
    # Comprobar el rol antes de buscar, sin permitir enumerar perfiles ajenos.
    gestor = puede_gestionar_personal(request.user)
    autorizado = request.user.is_active and (gestor or es_planillera(request.user))
    consulta = Trabajador.objects.filter(qr_uuid=identificador)
    if gestor:
        from .personal import personal_visible
        permitidos = list(personal_visible(request.user).values_list('pk', flat=True))
        propio = getattr(request.user, 'trabajador', None)
        if propio is not None:
            permitidos.append(propio.pk)
        consulta = consulta.filter(pk__in=permitidos)
    elif autorizado:
        permitidos = list(trabajadores_cosecha(request.user).values_list('pk', flat=True))
        permitidos.append(request.user.trabajador.pk)
        consulta = consulta.filter(pk__in=permitidos)
    if not autorizado:
        consulta = consulta.filter(usuario_id=request.user.pk)
    trabajador = get_object_or_404(consulta)
    return render(request, 'administracion/trabajador_qr.html', {
        'perfil_qr': trabajador, 'gestion_personal': gestor and not es_administrador(request.user)})
