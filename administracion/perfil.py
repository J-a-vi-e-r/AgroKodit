"""Datos propios. Mongo requiere transacción nativa; sin fallback inseguro."""
import re

from django import forms
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.utils import timezone
from pymongo import ReadPreference
from pymongo.errors import DuplicateKeyError
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from .models import DatosCuenta

VERSION_AVISO = 'uso-datos-1'


class PerfilForm(forms.Form):
    email = forms.EmailField(label='Correo electrónico', required=False, max_length=254)
    telefono = forms.CharField(label='Tu teléfono', required=False, max_length=32)
    telefono_emergencia = forms.CharField(label='Teléfono de emergencia', required=False, max_length=32)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nombre, campo in self.fields.items():
            campo.widget.attrs.update({'class': 'form-control', 'autocomplete': 'email' if nombre == 'email' else 'tel'})
            if nombre != 'email':
                campo.widget.attrs['inputmode'] = 'tel'
                campo.widget.attrs['aria-describedby'] = 'ayuda_' + nombre
                campo.help_text = 'Opcional. Entre 7 y 15 dígitos; puedes usar +, espacios, guiones o paréntesis.'

    def clean(self):
        datos = super().clean()
        extras = set(self.data) - set(self.fields) - {'csrfmiddlewaretoken'}
        repetidos = hasattr(self.data, 'getlist') and any(len(self.data.getlist(k)) != 1 for k in self.data)
        if extras or repetidos:
            raise ValidationError('Solo puedes modificar tus datos de contacto.')
        return datos

    def clean_email(self):
        return User.objects.normalize_email(self.cleaned_data['email'])

    def _telefono(self, campo):
        valor = self.cleaned_data[campo]
        if not valor:
            return ''
        if not re.fullmatch(r'\+?[0-9 ()-]+', valor):
            raise ValidationError('Utiliza solo dígitos y los separadores indicados.')
        normal = re.sub(r'[ ()-]', '', valor)
        if not re.fullmatch(r'\+?[0-9]{7,15}', normal):
            raise ValidationError('Introduce entre 7 y 15 dígitos.')
        return normal

    def clean_telefono(self):
        return self._telefono('telefono')

    def clean_telefono_emergencia(self):
        return self._telefono('telefono_emergencia')


def _identificador(usuario):
    if not getattr(usuario, 'is_authenticated', False) or not getattr(usuario, 'pk', None):
        raise PermissionDenied('Inicia sesión para consultar tu perfil.')
    return usuario.pk


def _activo_sql(usuario):
    cuenta = User.objects.filter(pk=_identificador(usuario)).first()
    # Djongo 1.3.7 no traduce el predicado SQL booleano abreviado de Django.
    # La cuenta sigue comprobándose fresca; no se usa el is_active del objeto recibido.
    if cuenta is None or not cuenta.is_active:
        raise PermissionDenied('La cuenta no está activa.')
    return cuenta


def consultar(usuario):
    cuenta = _activo_sql(usuario)
    if connection.vendor == 'djongo':
        _estructura_mongo()
    return cuenta, DatosCuenta.objects.filter(usuario_id=cuenta.pk).first()


def _estructura_mongo():
    connection.ensure_connection()
    base = connection.connection
    tabla = DatosCuenta._meta.db_table
    if tabla not in base.list_collection_names():
        raise ValidationError('Mi perfil necesita completar la preparación de su estructura.')
    meta = base['__schema__'].find_one({'name': tabla})
    campos = {f.column: {'type_code': f.db_type(connection)} for f in DatosCuenta._meta.concrete_fields}
    indice = any(list(i['key'].items()) == [('usuario_id', 1)] and i.get('unique')
        and not i.get('sparse') and 'partialFilterExpression' not in i for i in base[tabla].list_indexes())
    if not meta or meta.get('fields') != campos or not indice:
        raise ValidationError('La estructura de Mi perfil requiere verificación.')
    return base


def _modificar_mongo(usuario, *, contactos=None, aviso=False):
    identificador = _identificador(usuario)
    base = _estructura_mongo()
    cuentas, perfiles = base[User._meta.db_table], base[DatosCuenta._meta.db_table]

    def completar(sesion):
        if cuentas.find_one({'id': identificador, 'is_active': True}, {'id': 1}, session=sesion) is None:
            raise PermissionDenied('La cuenta no está activa.')
        if aviso:
            anterior = perfiles.find_one({'usuario_id': identificador}, session=sesion)
            if anterior and anterior.get('version_aviso_presentado') == VERSION_AVISO:
                return
            perfiles.update_one({'usuario_id': identificador}, {'$set': {
                'version_aviso_presentado': VERSION_AVISO, 'aviso_presentado_en': timezone.now()},
                '$setOnInsert': {'telefono': '', 'telefono_emergencia': ''}}, upsert=True, session=sesion)
        else:
            resultado = cuentas.update_one({'id': identificador, 'is_active': True},
                {'$set': {'email': contactos['email']}}, session=sesion)
            if resultado.matched_count != 1:
                raise PermissionDenied('La cuenta no está activa.')
            perfiles.update_one({'usuario_id': identificador}, {'$set': {
                'telefono': contactos['telefono'], 'telefono_emergencia': contactos['telefono_emergencia']},
                '$setOnInsert': {'version_aviso_presentado': '', 'aviso_presentado_en': None}}, upsert=True, session=sesion)

    for intento in range(2):
        try:
            with base.client.start_session() as sesion:
                sesion.with_transaction(completar, read_concern=ReadConcern('snapshot'),
                    write_concern=WriteConcern('majority'), read_preference=ReadPreference.PRIMARY,
                    max_commit_time_ms=5000)
            return
        except DuplicateKeyError as error:
            # Solo la carrera del propietario al crear por primera vez este documento.
            if (intento or (error.details or {}).get('keyPattern') != {'usuario_id': 1}
                    or perfiles.find_one({'usuario_id': identificador}, {'usuario_id': 1}) is None):
                raise


def guardar(*, usuario, datos):
    _identificador(usuario)
    formulario = PerfilForm(datos)
    if not formulario.is_valid():
        raise ValidationError('Revisa los datos de contacto.')
    contactos = formulario.cleaned_data
    if connection.vendor == 'djongo':
        _modificar_mongo(usuario, contactos=contactos)
    else:
        with transaction.atomic():
            cuenta = _activo_sql(usuario)
            if User.objects.filter(pk=cuenta.pk, is_active=True).update(email=contactos['email']) != 1:
                raise PermissionDenied
            perfil, _ = DatosCuenta.objects.get_or_create(usuario_id=cuenta.pk)
            DatosCuenta.objects.filter(pk=perfil.pk).update(telefono=contactos['telefono'],
                telefono_emergencia=contactos['telefono_emergencia'])


def cerrar_aviso(*, usuario, version):
    if version != VERSION_AVISO:
        raise ValidationError('El aviso cambió. Actualiza la página antes de cerrarlo.')
    if connection.vendor == 'djongo':
        _modificar_mongo(usuario, aviso=True)
    else:
        with transaction.atomic():
            cuenta = _activo_sql(usuario)
            perfil, _ = DatosCuenta.objects.get_or_create(usuario_id=cuenta.pk)
            if perfil.version_aviso_presentado != VERSION_AVISO:
                DatosCuenta.objects.filter(pk=perfil.pk).update(version_aviso_presentado=VERSION_AVISO,
                    aviso_presentado_en=timezone.now())


def actualizar_recordatorio(request, email, telefono):
    if request.session.get('recordatorio_contacto') == 'pospuesto':
        return
    if (email or '').strip() or (telefono or '').strip():
        request.session.pop('recordatorio_contacto', None)
    else:
        request.session['recordatorio_contacto'] = 'pendiente'


def preparar_aviso(request, usuario):
    """Solo después del login POST. Nunca guarda la presentación en un GET."""
    request.session.pop('recordatorio_contacto', None)
    datos = DatosCuenta.objects.filter(usuario_id=usuario.pk).values_list(
        'version_aviso_presentado', 'telefono').first()
    actual, telefono = datos or (None, '')
    actualizar_recordatorio(request, usuario.email, telefono)
    if actual != VERSION_AVISO:
        request.session['aviso_uso_pendiente'] = VERSION_AVISO
    else:
        request.session.pop('aviso_uso_pendiente', None)
