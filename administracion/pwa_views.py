from pathlib import Path

from django.http import HttpResponse, JsonResponse
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.http import require_GET


@require_GET
def manifest(request):
    respuesta = JsonResponse({
        'id': reverse('inicio'), 'name': 'AgroKODIT', 'short_name': 'AgroKODIT', 'lang': 'es-CL',
        'start_url': reverse('inicio'), 'scope': reverse('inicio'), 'display': 'standalone',
        'background_color': '#f8f9fa', 'theme_color': '#198754',
        'description': 'Gestión agrícola AgroKODIT',
        'icons': [{'src': static(f'administracion/pwa/icon-{size}.png'), 'sizes': f'{size}x{size}',
                   'type': 'image/png', 'purpose': 'any maskable'} for size in (192, 512)],
    }, content_type='application/manifest+json')
    respuesta['Cache-Control'] = 'no-cache'
    return respuesta


@require_GET
def service_worker(request):
    contenido = (Path(__file__).parent / 'static/administracion/pwa/service-worker.js').read_text(encoding='utf-8')
    respuesta = HttpResponse(contenido, content_type='application/javascript')
    respuesta['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    respuesta['Service-Worker-Allowed'] = reverse('inicio')
    respuesta['X-Content-Type-Options'] = 'nosniff'
    return respuesta
