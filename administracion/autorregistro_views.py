"""Registro público desactivado por defecto y política informativa."""
import logging

from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST
from pymongo.errors import PyMongoError

from . import autorregistro
from .invitaciones import NO_DISPONIBLE

logger = logging.getLogger(__name__)


def _respuesta(request, contexto, status=200, plantilla='registration/registro_invitacion.html'):
    # En un fallo interno no reflejar secretos, igual que antes del ajuste visual.
    if status >= 500 and contexto.get('formulario') is not None:
        contexto['formulario'].fields['codigo'].widget.render_value = False
    respuesta = render(request, plantilla, contexto, status=status)
    respuesta['Referrer-Policy'] = 'no-referrer'
    respuesta['X-Content-Type-Options'] = 'nosniff'
    respuesta['Cache-Control'] = 'no-store, private'
    return respuesta


def _limite(request):
    # No registrar la dirección ni confiar en cabeceras reenviadas por el cliente.
    clave = 'autorregistro:' + salted_hmac('limite-registro', request.META.get('REMOTE_ADDR', '')).hexdigest()
    if cache.add(clave, 1, timeout=300):
        return False
    try:
        return cache.incr(clave) > 20
    except ValueError:
        # Si el contador desaparece durante la operación, este intento no escribe cuentas.
        return True


@never_cache
@require_http_methods(['GET', 'POST'])
@sensitive_post_parameters()
@sensitive_variables()
def registro(request):
    contexto = {'disponible': autorregistro.disponible()}
    if not contexto['disponible']:
        return _respuesta(request, contexto, 503)
    if request.user.is_authenticated:
        contexto.update(disponible=False, aviso='Cierra tu sesión antes de registrar una cuenta nueva.')
        return _respuesta(request, contexto, 403)
    formulario = autorregistro.RegistroInvitacionForm(request.POST if request.method == 'POST' else None)
    contexto['formulario'] = formulario
    status = 200
    if request.method == 'POST':
        if _limite(request):
            contexto.update(disponible=False, aviso='Demasiados intentos. Espera cinco minutos y vuelve a intentarlo.')
            return _respuesta(request, contexto, 429)
        if formulario.is_valid():
            try:
                autorregistro.registrar(request.POST)
            except ValidationError as error:
                formulario.add_error(None, ' '.join(error.messages))
            except (DatabaseError, PyMongoError, RuntimeError, NotImplementedError) as error:
                # No mostrar el mensaje del motor: puede contener RUT, consultas o URI.
                logger.warning('Autorregistro no confirmado (%s)', type(error).__name__)
                formulario.add_error(None, 'No pudimos confirmar el registro. Intenta iniciar sesión; '
                    'si no puedes, vuelve a usar tu código o contacta a Recursos Humanos.')
                status = 503
            else:
                messages.success(request, '✓ Creado: Cuenta creada. Inicia sesión con tu RUT. Recursos Humanos asignará tu lugar de trabajo.')
                respuesta = redirect('login')
                respuesta['Cache-Control'] = 'no-store, private'
                respuesta['Referrer-Policy'] = 'no-referrer'
                return respuesta
        if status == 200:
            status = 400
    return _respuesta(request, contexto, status)


@never_cache
@require_POST
@sensitive_post_parameters()
@sensitive_variables()
def comprobar_invitacion(request):
    def responder(status, mensaje=None):
        respuesta = JsonResponse({'valida': status == 200, **({'error': mensaje} if mensaje else {})}, status=status)
        respuesta['Cache-Control'] = 'no-store, private'
        respuesta['Referrer-Policy'] = 'no-referrer'
        respuesta['X-Content-Type-Options'] = 'nosniff'
        return respuesta

    if not autorregistro.disponible():
        return responder(503, 'El registro por invitación aún no está habilitado.')
    if request.user.is_authenticated:
        return responder(403, 'Cierra tu sesión antes de registrar una cuenta nueva.')
    # Comparte el límite existente: la comprobación no permite ensayos ilimitados.
    if _limite(request):
        return responder(429, 'Demasiados intentos. Espera cinco minutos y vuelve a intentarlo.')
    try:
        autorregistro.comprobar_invitacion(request.POST)
    except ValidationError:
        return responder(400, NO_DISPONIBLE)
    except (DatabaseError, PyMongoError, RuntimeError, NotImplementedError):
        # No registrar el secreto, los datos enviados ni excepciones del motor.
        return responder(503, 'No pudimos comprobar la invitación. Intenta nuevamente más tarde.')
    return responder(200)


@never_cache
@require_http_methods(['GET'])
def privacidad(request):
    # Solo pantallas de consulta conocidas; nunca una URL externa ni una operación.
    destinos = {reverse('login'), reverse('registro_invitacion')}
    regreso = reverse('login')
    if request.user.is_authenticated:
        regreso = reverse('mi_perfil')
        destinos.add(regreso)
    solicitado = request.GET.get('volver')
    if solicitado in destinos:
        regreso = solicitado
    return _respuesta(request, {
        'url_regreso': regreso,
        'texto_regreso': {
            reverse('login'): 'Volver al inicio de sesión',
            reverse('registro_invitacion'): 'Volver al registro',
            reverse('mi_perfil'): 'Volver a Mi perfil',
        }[regreso],
        'responsable': getattr(settings, 'PRIVACIDAD_RESPONSABLE', ''),
        'contacto': getattr(settings, 'PRIVACIDAD_CONTACTO', ''),
        'demostracion_academica': getattr(settings, 'DEMOSTRACION_ACADEMICA', False),
        'politica_revisada': autorregistro.privacidad_configurada(),
    }, plantilla='registration/privacidad.html')
