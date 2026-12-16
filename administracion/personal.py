"""Gestión de personal: cuentas y asignaciones actuales, sin borrar historial."""
import re

from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction, IntegrityError

from . import actividad
from .integridad import ReferenciaGeograficaField
from .models import Cuadrilla, Cuartel, Huerto, MiembroCuadrilla, Predio, Trabajador
from .permisos import (CARGOS_JEFE_CUADRILLA, puede_gestionar_personal, ids_administradores,
                       puede_gestionar_personal_lectura, autorizacion_fresca,
                       es_administrador_lectura as es_administrador)

CARGOS_OPERATIVOS = [('Temporero/a', 'Temporero/a'), ('Jefe/a de Cuadrilla', 'Jefe/a de Cuadrilla'),
                     ('Planillera/o', 'Planillera/o')]
CARGOS_ADMIN = CARGOS_OPERATIVOS + [('Recursos Humanos', 'Recursos Humanos')]


def cargo_canonico(cargo):
    valor = cargo.strip().casefold()
    if valor in ('temporero/a', 'temporero'):
        return 'Temporero/a'
    if valor in CARGOS_JEFE_CUADRILLA:
        return 'Jefe/a de Cuadrilla'
    if valor == 'planillera/o':
        return 'Planillera/o'
    if valor == 'recursos humanos':
        return 'Recursos Humanos'
    return cargo


def exigir_gestor(usuario):
    # Una escritura no puede apoyarse en una cuenta/perfil precargados, tampoco
    # cuando el actor conserva además el cargo de RR. HH. y pierde el grupo.
    if not puede_gestionar_personal(usuario):
        raise PermissionDenied('Solo administración o Recursos Humanos puede gestionar personal.')


def exigir_gestor_lectura(usuario):
    if not puede_gestionar_personal_lectura(usuario):
        raise PermissionDenied('Solo administración o Recursos Humanos puede gestionar personal.')


def pendiente_de_asignacion(trabajador, *, administradores=None):
    # Es una situación actual; no añade un estado ni infiere el origen del alta.
    return (cargo_canonico(trabajador.cargo) == 'Temporero/a'
            and trabajador.cuartel_asignado_id is None
            and trabajador.usuario_id not in (ids_administradores(trabajador._state.db or 'default')
                                              if administradores is None else administradores)
            and not trabajador.usuario.is_staff and not trabajador.usuario.is_superuser)


def personal_visible(usuario, *, rut=None):
    exigir_gestor_lectura(usuario)
    consulta = Trabajador.objects.all()
    if rut is not None:
        consulta = consulta.filter(pk=rut)
    if not es_administrador(usuario):
        # Materializar claves evita JOIN y booleanos aislados incompatibles con Djongo.
        cuentas = User.objects.filter(is_staff__in=[False], is_superuser__in=[False]).exclude(pk__in=ids_administradores())
        candidatos = consulta
        if rut is not None:
            candidatos = list(consulta)
            cuentas = cuentas.filter(pk__in=[p.usuario_id for p in candidatos])
        cuentas = list(cuentas.values_list('pk', flat=True))
        perfiles = [p.pk for p in candidatos if cargo_canonico(p.cargo) in dict(CARGOS_OPERATIVOS)]
        consulta = consulta.filter(pk__in=perfiles, usuario_id__in=cuentas)
    return consulta.order_by('rut')


def normalizar_rut(valor, comprobar=True):
    limpio = re.sub(r'[.\s]', '', valor or '').upper()
    if not re.fullmatch(r'[0-9]{1,8}-[0-9K]', limpio):
        if not comprobar:
            return None
        raise forms.ValidationError('Ingresa un RUT válido con dígito verificador.')
    cuerpo, digito = limpio.split('-')
    cuerpo = str(int(cuerpo))
    suma = sum(int(cifra) * (2 + i % 6) for i, cifra in enumerate(reversed(cuerpo)))
    resto = 11 - suma % 11
    esperado = '0' if resto == 11 else 'K' if resto == 10 else str(resto)
    if comprobar and (cuerpo == '0' or digito != esperado):
        raise forms.ValidationError('El dígito verificador del RUT no es correcto.')
    return cuerpo + '-' + digito


class PersonalForm(forms.Form):
    cargo = forms.ChoiceField(choices=CARGOS_OPERATIVOS)
    cuartel_id = ReferenciaGeograficaField(queryset=Cuartel.objects.none(), required=False)
    predio_id = ReferenciaGeograficaField(queryset=Predio.objects.all(), required=False, label='Predio')
    huerto_id = ReferenciaGeograficaField(queryset=Huerto.objects.all(), required=False, label='Huerto')

    def __init__(self, *args, usuario, instancia=None, **kwargs):
        exigir_gestor_lectura(usuario)
        self.instancia = instancia
        super().__init__(*args, **kwargs)
        self.fields['cargo'].choices = CARGOS_ADMIN if es_administrador(usuario) else CARGOS_OPERATIVOS
        self.fields['cuartel_id'].queryset = Cuartel.objects.order_by('nombre').prefetch_related('huerto__predio')
        if instancia is not None and not self.is_bound:
            self.initial.update(cargo=cargo_canonico(instancia.cargo), cuartel_id=instancia.cuartel_asignado_id)
        for campo in self.fields.values():
            campo.widget.attrs['class'] = 'form-select bg-light' if isinstance(campo, (forms.ModelChoiceField, forms.ChoiceField)) else 'form-control bg-light'

    def clean(self):
        datos = super().clean()
        if any(nombre in self.data for nombre in ('is_staff', 'is_superuser', 'groups', 'user_permissions', 'usuario_id', 'qr_uuid')):
            raise forms.ValidationError('Este formulario no permite cambiar privilegios, identidad ni QR.')
        predio, huerto, cuartel = (datos.get(campo) for campo in ('predio_id', 'huerto_id', 'cuartel_id'))
        if predio and huerto and huerto.predio_id != predio.pk:
            self.add_error('huerto_id', 'El huerto no pertenece al predio seleccionado.')
        if cuartel and ((huerto and cuartel.huerto_id != huerto.pk)
                       or (predio and (huerto or cuartel.huerto).predio_id != predio.pk)):
            self.add_error('cuartel_id', 'El cuartel no corresponde a la ubicación seleccionada.')
        if self.instancia is None:
            return datos
        cargo, cuartel = datos.get('cargo'), datos.get('cuartel_id')
        miembro = MiembroCuadrilla.objects.filter(trabajador_id=self.instancia.pk).first()
        if miembro:
            if cuartel is None or cuartel.pk != miembro.cuadrilla.cuartel_id:
                self.add_error('cuartel_id', 'Solicita al administrador retirar al trabajador de su cuadrilla antes de cambiarlo de cuartel.')
            if cargo and cargo != 'Temporero/a':
                self.add_error('cargo', 'Primero debe retirarse al trabajador de su cuadrilla.')
        anterior = cargo_canonico(self.instancia.cargo)
        if cargo and cargo != anterior:
            if Cuadrilla.objects.filter(planillera_id=self.instancia.usuario_id).exists():
                self.add_error('cargo', 'El administrador debe reasignar primero las cuadrillas de esta planillera.')
            from .models import AsignacionJefeCuadrilla
            from .panel_jefe import asignaciones_disponibles
            if asignaciones_disponibles() and AsignacionJefeCuadrilla.objects.filter(jefe_id=self.instancia.usuario_id).exists():
                self.add_error('cargo', 'El administrador debe reasignar primero las cuadrillas de este jefe.')
        return datos


def _existe_rut(modelo, campo, rut):
    # Prefiltro en MongoDB para no traer todos los identificadores a Python.
    # Admitir ceros iniciales, separadores históricos y K minúscula. La
    # normalización común decide la equivalencia exacta, incluso con espacios.
    cuerpo, dv = rut.split('-')
    separador = r'[^0-9-]*'
    patron = r'^[^1-9-]*' + separador.join(cuerpo + '-') + separador
    patron += ('[Kk]' if dv == 'K' else dv) + separador + '$'
    candidatos = modelo.objects.filter(**{campo + '__regex': patron}).values_list(campo, flat=True)
    return any(normalizar_rut(valor, comprobar=False) == rut for valor in candidatos)


class AltaInvalida(ValidationError):
    def __init__(self, formulario):
        self.formulario = formulario
        super().__init__([str(e) for errores in formulario.errors.values() for e in errores])


class AltaPersonalForm(PersonalForm):
    rut = forms.CharField(max_length=12, widget=forms.TextInput(attrs={'id': 'input_rut', 'placeholder': 'Ej: 11111111-1'}))
    nombre = forms.CharField(max_length=150)
    apellido = forms.CharField(max_length=150)
    password = forms.CharField(min_length=8, max_length=256, strip=False,
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))

    def __init__(self, *args, **kwargs):
        if args and args[0] is not None and 'cuartel_id' not in args[0] and 'cuartel' in args[0]:
            datos = args[0].copy()
            datos['cuartel_id'] = datos.get('cuartel', '')
            args = (datos,) + args[1:]
        super().__init__(*args, **kwargs)
        if self.is_bound:
            # Para validar solo hacen falta las claves, no las etiquetas del selector.
            self.fields['cuartel_id'].queryset = Cuartel.objects.all()
        # Conservar el nombre usado por los selectores dependientes existentes.
        self.fields['cuartel_id'].required = False
        self.fields['cuartel_id'].widget.attrs['id'] = 'select-cuartel'

    def clean_rut(self):
        rut = normalizar_rut(self.cleaned_data['rut'])
        if _existe_rut(Trabajador, 'rut', rut):
            raise forms.ValidationError('El RUT ya tiene una cuenta. Busca al trabajador y reactívalo; no crees otra cuenta.')
        if _existe_rut(User, 'username', rut):
            raise forms.ValidationError('Ya existe una cuenta con ese RUT. Solicita al administrador revisar su perfil; no repitas el alta.')
        return rut

    def clean(self):
        datos = super().clean()
        if datos.get('password'):
            cuenta = User(username=datos.get('rut', ''), first_name=datos.get('nombre', ''), last_name=datos.get('apellido', ''))
            try:
                validate_password(datos['password'], cuenta)
            except ValidationError as error:
                self.add_error('password', error)
        return datos


@autorizacion_fresca
def registrar_personal(*, usuario, datos):
    # Sin contexto de lectura, PersonalForm relee cuenta, grupo y cargo del gestor.
    formulario = AltaPersonalForm(datos, usuario=usuario)
    if not formulario.is_valid():
        raise AltaInvalida(formulario)
    valores = formulario.cleaned_data
    if connection.vendor == 'djongo':
        return _registrar_personal_mongo(valores)
    atomic = transaction.atomic
    if connection.vendor == 'mongodb':
        from django_mongodb_backend.transaction import atomic
    with atomic():
        # Cuenta, perfil y activación comparten la transacción del backend.
        cuenta = User.objects.create_user(username=valores['rut'], password=valores['password'],
            first_name=valores['nombre'], last_name=valores['apellido'], is_active=False,
            is_staff=False, is_superuser=False)
        trabajador = Trabajador.objects.create(rut=valores['rut'], usuario=cuenta,
            cargo=valores['cargo'], cuartel_asignado=valores['cuartel_id'])
        if User.objects.filter(pk=cuenta.pk).update(is_active=True) != 1:
            raise RuntimeError('La cuenta quedó pendiente de revisión; no repetir el alta sin comprobarla.')
    actividad.registrar(usuario, 'personal', 'crear', trabajador.usuario_id, valores['cargo'])
    return trabajador


def _registrar_personal_mongo(valores):
    # Reutilizar comprobación y serialización; no habilita el autorregistro.
    from .autorregistro import _comprobar_cuentas_mongo, _documento
    from .invitaciones import _rut_disponible
    from pymongo import ReturnDocument, ReadPreference
    from pymongo.errors import DuplicateKeyError
    from pymongo.read_concern import ReadConcern
    from pymongo.write_concern import WriteConcern
    connection.ensure_connection()
    base = connection.connection
    _comprobar_cuentas_mongo(base)
    cuenta = User(username=valores['rut'], first_name=valores['nombre'], last_name=valores['apellido'],
                  is_active=False, is_staff=False, is_superuser=False)
    cuenta.set_password(valores['password'])

    def completar(sesion):
        _rut_disponible(valores['rut'], sesion=sesion)
        meta = base['__schema__'].find_one_and_update(
            {'name': User._meta.db_table, 'auto.field_names': ['id']},
            {'$inc': {'auto.seq': 1}}, return_document=ReturnDocument.AFTER, session=sesion)
        if meta is None:
            raise ValidationError('No se pudo reservar la cuenta. Revisa la estructura antes de reintentar.')
        cuenta.pk = meta['auto']['seq']
        trabajador = Trabajador(rut=valores['rut'], usuario_id=cuenta.pk, cargo=valores['cargo'],
                                cuartel_asignado=valores['cuartel_id'])
        base[User._meta.db_table].insert_one(_documento(cuenta), session=sesion)
        _insertar_trabajador_personal(base, _documento(trabajador), sesion)
        if base[User._meta.db_table].update_one({'id': cuenta.pk}, {'$set': {'is_active': True}}, session=sesion).modified_count != 1:
            raise RuntimeError('No se pudo confirmar la cuenta.')
        return trabajador

    try:
        with base.client.start_session() as sesion:
            trabajador = sesion.with_transaction(completar, read_concern=ReadConcern('snapshot'),
                write_concern=WriteConcern('majority'), read_preference=ReadPreference.PRIMARY,
                max_commit_time_ms=5000)
        trabajador._state.adding = False
        trabajador._state.db = connection.alias
        return trabajador
    except DuplicateKeyError:
        # La unicidad de username/RUT es la defensa concurrente; no solo «existe».
        raise IntegrityError('La cuenta ya fue registrada. Revisa la lista; no repitas el alta.') from None


def _insertar_trabajador_personal(base, documento, sesion):
    base[Trabajador._meta.db_table].insert_one(documento, session=sesion)


@autorizacion_fresca
def editar_personal(*, usuario, trabajador, datos):
    exigir_gestor(usuario)
    if not personal_visible(usuario).filter(pk=trabajador.pk).exists():
        raise PermissionDenied('Este perfil solo puede ser gestionado por el administrador.')
    if trabajador.usuario_id == usuario.pk:
        raise ValidationError('No puedes cambiar tu propio cargo desde este panel.')
    formulario = PersonalForm(datos, usuario=usuario, instancia=trabajador)
    if not formulario.is_valid():
        raise ValidationError([str(e) for errores in formulario.errors.values() for e in errores])
    cargo = formulario.cleaned_data['cargo']
    # No cambiar etiquetas antiguas si el usuario no eligió un cargo diferente.
    if cargo == cargo_canonico(trabajador.cargo):
        cargo = trabajador.cargo
    cuartel = formulario.cleaned_data['cuartel_id']
    nuevo = cuartel.pk if cuartel else None
    guardado = Trabajador.objects.filter(pk=trabajador.pk).update(cargo=cargo, cuartel_asignado_id=nuevo)
    if guardado and actividad.activa():
        if cargo != trabajador.cargo:
            actividad.registrar(usuario, 'personal', 'cargo', trabajador.usuario_id, 'Nuevo cargo: ' + cargo)
        if nuevo != trabajador.cuartel_asignado_id:
            actividad.registrar(usuario, 'personal', 'asignar', trabajador.usuario_id,
                                f'Cuartel {nuevo}' if nuevo else 'Sin cuartel asignado')


@autorizacion_fresca
def establecer_estado(*, usuario, trabajador, activo):
    exigir_gestor(usuario)
    if not personal_visible(usuario).filter(pk=trabajador.pk).exists():
        raise PermissionDenied('Este perfil solo puede ser gestionado por el administrador.')
    if trabajador.usuario_id == usuario.pk:
        raise ValidationError('No puedes desactivar tu propia cuenta desde este panel.')
    if type(activo) is not bool:
        raise ValidationError('Selecciona un estado válido.')
    # Cambiar solo esta bandera conserva contraseña, QR, asignaciones y todo el historial.
    cambio = actividad.activa() and User.objects.filter(pk=trabajador.usuario_id, is_active=not activo).exists()
    if User.objects.filter(pk=trabajador.usuario_id).update(is_active=activo) != 1:
        raise ValidationError('La cuenta ya no está disponible. Recarga la lista.')
    if cambio:
        actividad.registrar(usuario, 'personal', 'activar' if activo else 'desactivar', trabajador.usuario_id)
