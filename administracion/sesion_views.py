"""Comprobación de sesión sin renovarla ni guardar identidad en el navegador."""
from django.http import JsonResponse
from django.urls import reverse
from django.utils.cache import add_never_cache_headers, patch_vary_headers
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from django.conf import settings
from django.db import connection
from time import perf_counter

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
