"""Administración privada de invitaciones; no incluye registro público de trabajadores."""
from datetime import UTC, datetime
import logging
import uuid

from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import DatabaseError
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods
from pymongo.errors import PyMongoError

from . import invitaciones
from .autorregistro import disponible as autorregistro_disponible
from .models import InvitacionTrabajador
from .personal import exigir_gestor, exigir_gestor_lectura, normalizar_rut

logger = logging.getLogger(__name__)


class EmitirInvitacionForm(forms.Form):
    operacion_uuid = forms.UUIDField(required=False, initial=uuid.uuid4, widget=forms.HiddenInput())
    rut = forms.CharField(max_length=12, label='RUT del trabajador', widget=forms.TextInput(attrs={
        'class': 'form-control form-control-lg', 'id': 'rutInvitacion', 'inputmode': 'text',
        'autocomplete': 'off', 'placeholder': '12.345.678-5', 'aria-describedby': 'ayudaRutInvitacion'}))

    def clean_rut(self):
        return normalizar_rut(self.cleaned_data['rut'])

    def clean(self):
        datos = super().clean()
        if set(self.data) - {'rut', 'csrfmiddlewaretoken', 'operacion_uuid'}:
            raise forms.ValidationError('Solo puedes indicar el RUT. El cargo y los permisos los controla AgroKODIT.')
        if hasattr(self.data, 'getlist') and len(self.data.getlist('rut')) != 1:
            raise forms.ValidationError('Ingresa un solo RUT por invitación.')
        if hasattr(self.data, 'getlist') and len(self.data.getlist('operacion_uuid')) > 1:
            raise forms.ValidationError('Envía una sola operación por invitación.')
        return datos


def _fila(datos, ahora):
    creacion = datos['creada_en']
    if isinstance(creacion, datetime) and timezone.is_naive(creacion):
        creacion = timezone.make_aware(creacion, UTC)
    vencimiento = datos['vence_en']
    if isinstance(vencimiento, datetime) and timezone.is_naive(vencimiento):
        vencimiento = timezone.make_aware(vencimiento, UTC)
    estado, estilo = 'Requiere revisión', 'warning'
    if datos['estado'] == 'UTILIZADA':
        estado, estilo = 'Utilizada', 'success'
    elif datos['estado'] == 'REVOCADA':
        estado, estilo = 'Revocada', 'secondary'
    elif datos['estado'] == 'EN_PROCESO':
        estado, estilo = ('En revisión' if isinstance(vencimiento, datetime) and vencimiento <= ahora else 'En proceso'), 'warning'
    elif datos['estado'] == 'PENDIENTE' and isinstance(vencimiento, datetime):
        estado, estilo = ('Vencida', 'secondary') if vencimiento <= ahora else ('Pendiente', 'primary')
    # No incluir huella del código, UUID de reserva ni otros datos internos en el contexto.
    return {'rut': datos['rut'], 'creada_en': creacion, 'vence_en': vencimiento,
            'estado': estado, 'estilo': estilo}


@sensitive_variables('contexto')
def _responder(request, contexto, status=200):
    respuesta = render(request, 'administracion/invitaciones.html', contexto, status=status)
    # Edge envía Origin null en el POST de un formulario con no-referrer.
    formulario = contexto.get('formulario') is not None and not contexto.get('codigo_generado')
    respuesta['Referrer-Policy'] = 'same-origin' if formulario else 'no-referrer'
    respuesta['X-Content-Type-Options'] = 'nosniff'
    return respuesta


@login_required
@require_http_methods(['GET', 'POST'])
@never_cache
@sensitive_post_parameters('rut')
@sensitive_variables()
def gestionar(request):
    if request.method == 'GET':
        exigir_gestor_lectura(request.user)
    else:
        exigir_gestor(request.user)
    contexto = {'gestion_personal': True, 'disponible': False,
                'autorregistro_disponible': autorregistro_disponible()}
    # No consultar la colección pendiente ni cambiar configuración del servidor.
    if getattr(settings, 'INVITACIONES_ACTIVAS', False) is not True:
        return _responder(request, contexto, status=503 if request.method == 'POST' else 200)
    try:
        invitaciones._comprobar_almacenamiento()
    except (ValidationError, DatabaseError, RuntimeError, PyMongoError) as error:
        logger.warning('Invitaciones: almacenamiento no disponible (%s)', type(error).__name__)
        return _responder(request, contexto, status=503)
    formulario = EmitirInvitacionForm(request.POST if request.method == 'POST' else None)
    contexto.update(disponible=True, formulario=formulario)
    status = 200
    if request.method == 'POST':
        if formulario.is_valid():
            try:
                invitacion, codigo = invitaciones.emitir_invitacion(usuario=request.user, rut=formulario.cleaned_data['rut'],
                    operacion_uuid=formulario.cleaned_data['operacion_uuid'])
            except ValidationError as error:
                formulario.add_error(None, ' '.join(error.messages))
            except (DatabaseError, RuntimeError, PyMongoError) as error:
                logger.warning('Invitaciones: emisión no confirmada (%s)', type(error).__name__)
                formulario.add_error(None, 'No se pudo confirmar la emisión. Revisa el listado antes de volver a intentarlo.')
            else:
                # Solo la respuesta de este POST recibe el código; nunca sesión, mensajes o URL.
                contexto.update(codigo_generado=codigo, rut_generado=invitacion.rut, vence_generada=invitacion.vence_en)
        if 'codigo_generado' not in contexto:
            status = 400
    try:
        consulta = InvitacionTrabajador.objects.order_by('-creada_en', '-id').values('rut', 'creada_en', 'vence_en', 'estado')
        pagina = Paginator(consulta, 20).get_page(request.GET.get('pagina'))
        ahora = timezone.now()
        contexto.update(pagina=pagina, invitaciones=[_fila(datos, ahora) for datos in pagina.object_list])
    except (DatabaseError, RuntimeError, PyMongoError) as error:
        logger.warning('Invitaciones: listado no disponible (%s)', type(error).__name__)
        contexto['aviso_lista'] = 'No pudimos cargar el listado. Intenta consultarlo nuevamente.'
        if 'codigo_generado' not in contexto:
            status = 503
    return _responder(request, contexto, status=status)
