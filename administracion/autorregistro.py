"""Alta pública limitada a temporeros; sin escrituras parciales en Djongo."""
from datetime import datetime
from copy import deepcopy

from django import forms
from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import (
    CommonPasswordValidator, MinimumLengthValidator, NumericPasswordValidator,
    UserAttributeSimilarityValidator, validate_password,
)
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.template import TemplateDoesNotExist, TemplateSyntaxError
from django.template.loader import get_template
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from pymongo import ReturnDocument, ReadPreference
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from . import invitaciones
from .models import InvitacionTrabajador, Trabajador
from .personal import normalizar_rut


def privacidad_configurada():
    # La revisión es responsabilidad humana; nunca se infiere a partir de nombres ficticios.
    responsable = getattr(settings, 'PRIVACIDAD_RESPONSABLE', '')
    contacto = getattr(settings, 'PRIVACIDAD_CONTACTO', '')
    if not (getattr(settings, 'PRIVACIDAD_POLITICA_REVISADA', False) is True
            and isinstance(responsable, str) and bool(responsable.strip())
            and isinstance(contacto, str) and bool(contacto.strip())):
        return False
    try:
        get_template('registration/privacidad.html')
    except (TemplateDoesNotExist, TemplateSyntaxError):
        return False
    return True


def disponible():
    # Sin consultas a MongoDB ni cambios de configuración al mostrar el login.
    return (getattr(settings, 'INVITACIONES_ACTIVAS', False) is True
            and getattr(settings, 'AUTORREGISTRO_ACTIVO', False) is True
            and privacidad_configurada())


class RegistroInvitacionForm(forms.Form):
    codigo = forms.CharField(max_length=43, label='Código de invitación',
        widget=forms.PasswordInput(render_value=True, attrs={
            'autocomplete': 'off', 'spellcheck': 'false', 'autocapitalize': 'none',
            'autocorrect': 'off', 'inputmode': 'text',
            'aria-describedby': 'ayudaCodigoInvitacion estadoCodigoInvitacion contadorCodigoInvitacion',
        }))
    rut = forms.CharField(max_length=12, label='Confirma tu RUT')
    nombre = forms.CharField(max_length=150, label='Nombre(s)')
    apellido = forms.CharField(max_length=150, label='Apellido(s)')
    password1 = forms.CharField(min_length=10, max_length=256, strip=False, label='Contraseña',
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password', 'id': 'id_password'}))
    password2 = forms.CharField(max_length=256, strip=False, label='Repite la contraseña',
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))
    privacidad = forms.BooleanField(label='He leído el aviso y la política de privacidad.')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nombre, campo in self.fields.items():
            campo.widget.attrs['class'] = 'form-check-input' if nombre == 'privacidad' else 'form-control form-control-lg'
        self.fields['nombre'].widget.attrs['autocomplete'] = 'given-name'
        self.fields['apellido'].widget.attrs['autocomplete'] = 'family-name'
        self.fields['rut'].widget.attrs['autocomplete'] = 'off'

    def clean_codigo(self):
        valor = self.cleaned_data['codigo']
        invitaciones.huella_codigo(valor)
        return valor

    def clean_rut(self):
        return normalizar_rut(self.cleaned_data['rut'])

    def clean(self):
        datos = super().clean()
        if set(self.data) - (set(self.fields) | {'csrfmiddlewaretoken'}):
            raise ValidationError('El cargo y los permisos los controla AgroKODIT.')
        if hasattr(self.data, 'getlist') and any(len(self.data.getlist(k)) > 1 for k in self.fields):
            raise ValidationError('Envía una sola respuesta por campo.')
        for campo in ('nombre', 'apellido'):
            if any(ord(letra) < 32 for letra in datos.get(campo, '')):
                self.add_error(campo, 'Revisa este dato.')
        clave = datos.get('password1')
        if clave:
            usuario = User(username=datos.get('rut', ''), first_name=datos.get('nombre', ''),
                           last_name=datos.get('apellido', ''))
            try:
                # Mantener mínimos incluso si el entorno omite sus validadores.
                validate_password(clave, usuario, password_validators=[
                    MinimumLengthValidator(10), CommonPasswordValidator(),
                    NumericPasswordValidator(), UserAttributeSimilarityValidator()])
                validate_password(clave, usuario)
            except ValidationError as error:
                self.add_error('password1', error)
        if clave and datos.get('password2') and clave != datos['password2']:
            self.add_error('password2', 'Las contraseñas no coinciden.')
        return datos


class ComprobacionInvitacionForm(forms.Form):
    # Mismos campos y limpiadores: no crear otro alfabeto ni otra regla de RUT.
    codigo = deepcopy(RegistroInvitacionForm.base_fields['codigo'])
    rut = deepcopy(RegistroInvitacionForm.base_fields['rut'])
    clean_codigo = RegistroInvitacionForm.clean_codigo
    clean_rut = RegistroInvitacionForm.clean_rut

    def clean(self):
        datos = super().clean()
        if set(self.data) - (set(self.fields) | {'csrfmiddlewaretoken'}):
            raise ValidationError(invitaciones.NO_DISPONIBLE)
        if hasattr(self.data, 'getlist') and any(len(self.data.getlist(k)) > 1 for k in self.fields):
            raise ValidationError(invitaciones.NO_DISPONIBLE)
        return datos


@sensitive_variables()
def comprobar_invitacion(datos):
    """Solo lectura: sin reservar, consumir, crear cuentas ni modificar la sesión."""
    if not disponible():
        raise ValidationError('El registro por invitación aún no está habilitado.')
    formulario = ComprobacionInvitacionForm(datos)
    if not formulario.is_valid():
        raise ValidationError(invitaciones.NO_DISPONIBLE)
    coleccion = invitaciones._comprobar_almacenamiento()
    _comprobar_codigo(formulario.cleaned_data['codigo'], formulario.cleaned_data['rut'], coleccion)


def _comprobar_codigo(codigo, rut, coleccion, sesion=None):
    # Validar el secreto antes de consultar cuentas: no revelar RUT con códigos falsos.
    filtro = {'codigo_hash': invitaciones.huella_codigo(codigo), 'rut': rut,
              'cargo': 'Temporero/a', 'estado': 'PENDIENTE'}
    ahora = timezone.now()
    if coleccion is None:
        valido = InvitacionTrabajador.objects.filter(**filtro, vence_en__gt=ahora,
            reserva_uuid__isnull=True, reservada_en__isnull=True, utilizada_en__isnull=True).exists()
    else:
        filtro.update(vence_en={'$gt': invitaciones._fecha_mongo(ahora)},
                      reserva_uuid=None, reservada_en=None, utilizada_en=None)
        valido = coleccion.find_one(filtro, {'_id': 1}, session=sesion) is not None
    if not valido:
        raise ValidationError(invitaciones.NO_DISPONIBLE)


def _indice_unico(coleccion, campo):
    return any(list(i['key'].items()) == [(campo, 1)] and i.get('unique')
               and not i.get('sparse') and 'partialFilterExpression' not in i
               for i in coleccion.list_indexes())


def _comprobar_cuentas_mongo(base):
    # No crear colecciones, índices ni contadores ausentes.
    nombres = base.list_collection_names()
    for modelo, campos in ((User, ('id', 'username')), (Trabajador, ('rut', 'usuario_id', 'qr_uuid'))):
        tabla = modelo._meta.db_table
        if tabla not in nombres or not all(_indice_unico(base[tabla], c) for c in campos):
            raise ValidationError('Falta verificar la estructura de cuentas. Contacta a Recursos Humanos.')
        meta = base['__schema__'].find_one({'name': tabla})
        esperados = {f.column: {'type_code': f.db_type(connection)} for f in modelo._meta.concrete_fields}
        if not meta or meta.get('fields') != esperados:
            raise ValidationError('Los metadatos de cuentas requieren revisión.')
    meta = base['__schema__'].find_one({'name': User._meta.db_table})
    auto = meta.get('auto', {})
    if (auto.get('field_names') != ['id'] or not isinstance(auto.get('seq'), int)
            or isinstance(auto.get('seq'), bool) or auto['seq'] < 0):
        raise ValidationError('El contador de cuentas requiere revisión.')
    # Un contador atrasado se rechaza, nunca se repara desde el registro público.
    mayor = base[User._meta.db_table].find_one({}, {'id': 1}, sort=[('id', -1)])
    if mayor and (not isinstance(mayor.get('id'), int) or isinstance(mayor.get('id'), bool) or mayor['id'] > auto['seq']):
        raise ValidationError('El contador de cuentas requiere revisión.')


def _documento(instancia):
    resultado = {}
    for campo in instancia._meta.concrete_fields:
        valor = campo.get_db_prep_save(getattr(instancia, campo.attname), connection)
        if isinstance(valor, datetime):
            valor = invitaciones._fecha_mongo(valor)
        resultado[campo.column] = valor
    return resultado


@sensitive_variables()
def registrar(datos):
    if not disponible():
        raise ValidationError('El registro por invitación aún no está habilitado.')
    # El servicio valida también al invocarse sin una vista o sin JavaScript.
    formulario = RegistroInvitacionForm(datos)
    if not formulario.is_valid():
        raise ValidationError('Revisa los datos del formulario.')
    datos = formulario.cleaned_data
    coleccion = invitaciones._comprobar_almacenamiento()
    usuario = User(username=datos['rut'], first_name=datos['nombre'], last_name=datos['apellido'],
                   is_active=True, is_staff=False, is_superuser=False)
    usuario.set_password(datos['password1'])

    if connection.vendor != 'djongo':
        # El backend oficial necesita su propia transacción multidocumento.
        atomic = transaction.atomic
        if connection.vendor == 'mongodb':
            from django_mongodb_backend.transaction import atomic
        with atomic():
            _comprobar_codigo(datos['codigo'], datos['rut'], coleccion)
            identificador, reserva = invitaciones.reservar_invitacion(codigo=datos['codigo'], rut=datos['rut'])
            usuario.save(force_insert=True)
            Trabajador.objects.create(rut=datos['rut'], usuario=usuario, cargo='Temporero/a',
                                      cuartel_asignado=None)
            invitaciones.confirmar_uso(invitacion_id=identificador, reserva_uuid=reserva)
        from .actividad import registrar as auditar
        auditar(usuario, 'invitaciones', 'consumir', identificador, 'Alta de Temporero/a por invitación')
        return

    base = connection.connection
    _comprobar_cuentas_mongo(base)

    def completar(sesion):
        _comprobar_codigo(datos['codigo'], datos['rut'], coleccion, sesion)
        identificador, reserva = invitaciones.reservar_invitacion(
            codigo=datos['codigo'], rut=datos['rut'], sesion=sesion)
        # El contador utiliza la misma sesión: también retrocede si se aborta.
        meta = base['__schema__'].find_one_and_update(
            {'name': User._meta.db_table, 'auto.field_names': ['id']},
            {'$inc': {'auto.seq': 1}}, return_document=ReturnDocument.AFTER, session=sesion)
        if not meta:
            raise ValidationError('No se pudo reservar la cuenta. Intenta más tarde.')
        usuario.pk = meta['auto']['seq']
        trabajador = Trabajador(rut=datos['rut'], usuario_id=usuario.pk,
                                cargo='Temporero/a', cuartel_asignado=None)
        base[User._meta.db_table].insert_one(_documento(usuario), session=sesion)
        base[Trabajador._meta.db_table].insert_one(_documento(trabajador), session=sesion)
        invitaciones.confirmar_uso(invitacion_id=identificador, reserva_uuid=reserva, sesion=sesion)

    # Djongo no proporciona rollback multidocumento. No recurrir a escrituras sin sesión.
    with base.client.start_session() as sesion:
        sesion.with_transaction(completar, read_concern=ReadConcern('snapshot'),
            write_concern=WriteConcern('majority'), read_preference=ReadPreference.PRIMARY,
            max_commit_time_ms=5000)
