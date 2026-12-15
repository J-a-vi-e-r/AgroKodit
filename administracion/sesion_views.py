"""Comprobación de sesión sin renovarla ni guardar identidad en el navegador."""
from django.http import JsonResponse
from django.urls import reverse
from django.utils.cache import add_never_cache_headers, patch_vary_headers
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from django.conf import settings
from django.db import connection
from time import perf_counter
from datetime import timedelta
from secrets import token_hex

from django.contrib.auth import logout
from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver
from django.utils import timezone
from django.utils.dateparse import parse_datetime


@receiver(user_logged_in, dispatch_uid='agro.plazo.absoluto')
def iniciar_plazo(sender, request, **kwargs):
    if request is None:
        return
    recordar = request.POST.get('mantener_sesion') == 'on'
    fin = timezone.now() + timedelta(hours=24 if recordar else 8)
    request.session['limite_absoluto'] = fin.isoformat()
    # Referencia pública sin capacidad de autenticación, distinta en cada acceso.
    request.session['marca_acceso'] = token_hex(16)
    request.session['recordada'] = recordar
    request.session.set_expiry(fin if recordar else 0)


def limite(request):
    return parse_datetime(request.session.get('limite_absoluto') or '')


def validar_plazo(request):
    if not getattr(request, 'session', {}).get('_auth_user_id'):
        return
    marca = request.session.get('marca_acceso')
    fin = limite(request)
    if not marca or not fin or timezone.now() >= fin or request.COOKIES.get('agro_bloqueo_' + marca):
        logout(request)


from .permisos import panel_usuario
from .diagnostico_tiempos import seleccionada


@require_GET
@never_cache
def estado(request):
    if not request.user.is_authenticated or not request.user.is_active:
        return JsonResponse({'autenticado': False}, status=401)
    # Identidad de la propia sesión para detectar otra cuenta; sin nombre, RUT o QR.
    return JsonResponse({'autenticado': True, 'cuenta': str(request.user.pk),
                         'destino': reverse(panel_usuario(request.user))})


class RespuestaPrivadaMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        validar_plazo(request)
        medir = settings.DEBUG and request.method == 'GET' and request.path in (
            '/', '/cuarteles/', '/trabajadores/', '/cuadrillas/', '/sesion/estado/')
        # Solo el diagnostico optativo amplía rutas; app conserva sus limites.
        medir = medir or seleccionada(request)
        if medir:
            consultas = 0
            def contar(execute, sql, params, many, context):
                nonlocal consultas
                consultas += 1
                return execute(sql, params, many, context)
            inicio = perf_counter()
            with connection.execute_wrapper(contar):
                respuesta = self.get_response(request)
            # Sin SQL, parámetros, identidad ni sesiones en la cabecera. El tiempo
            # incluye el render y las esperas; no confundir execute con fetch Mongo.
            respuesta['Server-Timing'] = f'app;dur={(perf_counter() - inicio) * 1000:.2f},orm;desc="{consultas} consultas"'
        else:
            respuesta = self.get_response(request)
        if (getattr(request, 'user', None) is not None and request.user.is_authenticated
                and not request.path.startswith(('/static/', '/pwa/'))
                and respuesta.get('Content-Type', '').startswith(('text/html', 'application/json'))):
            add_never_cache_headers(respuesta)
            patch_vary_headers(respuesta, ['Cookie'])
        return respuesta
