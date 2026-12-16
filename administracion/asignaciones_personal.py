"""Incorporación inicial de temporeros pendientes; sin traslados ni cambios históricos."""
from django import forms
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction, IntegrityError
from pymongo import ReadPreference
from pymongo.errors import DuplicateKeyError
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from .models import Cuadrilla, Cuartel, Huerto, MiembroCuadrilla, Trabajador
from .permisos import es_recursos_humanos, es_administrador_mongo, autorizacion_fresca
from .personal import pendiente_de_asignacion

NO_PENDIENTE = 'Solo puedes asignar temporeros activos pendientes y sin cuadrilla. Actualiza la lista.'
CAMBIO = 'La cuadrilla o la cuenta cambió. Actualiza la página antes de confirmar.'


def exigir_rrhh(usuario):
    # is_staff por sí solo nunca autoriza esta operación limitada a RR. HH.
    if not es_recursos_humanos(usuario):
        raise PermissionDenied('Esta asignación corresponde a Recursos Humanos.')


def validar_pendiente(trabajador):
    if not trabajador.usuario.is_active or not pendiente_de_asignacion(trabajador):
        raise ValidationError(NO_PENDIENTE)
    if MiembroCuadrilla.objects.filter(trabajador_id=trabajador.pk).exists():
        raise ValidationError(NO_PENDIENTE)


def cuadrillas_elegibles(usuario, *, seleccion=None):
    exigir_rrhh(usuario)
    # RR. HH. gestiona personal global; no existe una relación de propiedad por
    # cuartel para este rol. Reutilizar las condiciones del modelo, sin inventarla.
    consulta = Cuadrilla.objects.order_by('nombre').prefetch_related(
        'cuartel__huerto', 'planillera__trabajador')
    if seleccion is not None:
        try:
            clave = forms.UUIDField().clean(seleccion)
        except ValidationError:
            return []
        consulta = consulta.filter(pk=clave)
    elegibles = []
    for grupo in consulta:
        try:
            # Las dos FK obligatorias ya se resolvieron por lote. Cuadrilla.clean()
            # sigue validando la modalidad, el cargo y la cuenta activa.
            if not grupo.cuartel or not grupo.planillera:
                continue
            grupo.full_clean(exclude=('cuartel', 'planillera'), validate_unique=False)
        except (ValidationError, User.DoesNotExist, Cuartel.DoesNotExist, Huerto.DoesNotExist):
            continue
        elegibles.append(grupo)
    return elegibles


class AsignarCuadrillaForm(forms.Form):
    cuadrilla = forms.ChoiceField(label='Cuadrilla', choices=(),
        widget=forms.Select(attrs={'class': 'form-select form-select-lg'}))
    confirmar = forms.BooleanField(label='Confirmo la incorporación y su cuartel.',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}))

    def __init__(self, *args, usuario, **kwargs):
        super().__init__(*args, **kwargs)
        seleccion = (self.data.get('cuadrilla') or '') if self.is_bound else None
        self.cargar_opciones(usuario, seleccion)

    def cargar_opciones(self, usuario, seleccion=None):
        self.grupos = {str(g.pk): g for g in cuadrillas_elegibles(usuario, seleccion=seleccion)}
        self.fields['cuadrilla'].choices = [('', 'Selecciona una cuadrilla')] + [
            (clave, '{} · {} · {}'.format(g.nombre, g.cuartel.nombre, g.get_modalidad_pago_display()))
            for clave, g in self.grupos.items()]

    def clean(self):
        datos = super().clean()
        if set(self.data) - {'csrfmiddlewaretoken', 'cuadrilla', 'confirmar'}:
            raise ValidationError('Este formulario solo permite asignar a una cuadrilla existente.')
        if hasattr(self.data, 'getlist') and any(len(self.data.getlist(k)) > 1 for k in self.fields):
            raise ValidationError('Selecciona una sola cuadrilla y confirma una sola vez.')
        return datos


def _crear_miembro_mongo(base, documento, sesion):
    # La clave única existente del trabajador impide duplicar integrantes.
    base[MiembroCuadrilla._meta.db_table].insert_one(documento, session=sesion)


def _asignar_mongo(usuario, trabajador, grupo):
    connection.ensure_connection()
    base = connection.connection
    tablas = {m: m._meta.db_table for m in (User, Trabajador, Cuadrilla, Cuartel, Huerto, MiembroCuadrilla)}
    if not set(tablas.values()).issubset(base.list_collection_names()):
        raise ValidationError('La estructura de asignaciones requiere revisión. No se guardó la asignación.')
    # Solo lecturas: nunca crear o reparar índices desde una operación de personal.
    for modelo, campo in ((Trabajador, 'rut'), (MiembroCuadrilla, 'trabajador_id')):
        if not any(list(i['key'].items()) == [(campo, 1)] and i.get('unique')
                   and not i.get('sparse') and 'partialFilterExpression' not in i
                   for i in base[tablas[modelo]].list_indexes()):
            raise ValidationError('Falta verificar un índice único de asignaciones. No se guardó la asignación.')

    clave_grupo = Cuadrilla._meta.pk.get_db_prep_save(grupo.pk, connection)
    documento = {'trabajador_id': trabajador.pk, 'cuadrilla_id': clave_grupo}

    def completar(sesion):
        # Releer dentro de la misma transacción: no fiarse del formulario ni de
        # objetos ORM anteriores. Un conflicto concurrente hace revalidar todo.
        cuenta_rrhh = base[tablas[User]].find_one({'id': usuario.pk}, session=sesion)
        perfil_rrhh = base[tablas[Trabajador]].find_one({'usuario_id': usuario.pk}, session=sesion)
        if not (cuenta_rrhh and cuenta_rrhh.get('is_active') is True and perfil_rrhh
                and perfil_rrhh.get('cargo', '').strip().casefold() == 'recursos humanos'):
            raise PermissionDenied('Esta asignación corresponde a Recursos Humanos.')
        persona = base[tablas[Trabajador]].find_one({'rut': trabajador.pk}, session=sesion)
        cuenta = base[tablas[User]].find_one({'id': persona['usuario_id']}, session=sesion) if persona else None
        if not (persona and cuenta and cuenta.get('is_active') is True
                and cuenta.get('is_staff') is False and cuenta.get('is_superuser') is False
                and not es_administrador_mongo(base, persona['usuario_id'], sesion)
                and persona.get('cargo', '').strip().casefold() in ('temporero/a', 'temporero')
                and persona.get('cuartel_asignado_id') is None):
            raise ValidationError(NO_PENDIENTE)
        if base[tablas[MiembroCuadrilla]].find_one({'trabajador_id': trabajador.pk}, session=sesion):
            raise ValidationError(NO_PENDIENTE)
        actual = base[tablas[Cuadrilla]].find_one({'id': clave_grupo}, session=sesion)
        esperados = {'cuartel_id': grupo.cuartel_id, 'planillera_id': grupo.planillera_id,
                     'modalidad_pago': grupo.modalidad_pago}
        if not actual or any(actual.get(k) != v for k, v in esperados.items()):
            raise ValidationError(CAMBIO)
        cuartel = base[tablas[Cuartel]].find_one({'id': grupo.cuartel_id}, session=sesion)
        huerto = base[tablas[Huerto]].find_one({'id': cuartel['huerto_id']}, session=sesion) if cuartel else None
        planillera = base[tablas[User]].find_one({'id': grupo.planillera_id}, session=sesion)
        perfil = base[tablas[Trabajador]].find_one({'usuario_id': grupo.planillera_id}, session=sesion)
        if not (cuartel and huerto and planillera and planillera.get('is_active') is True and perfil
                and perfil.get('cargo', '').strip().casefold() == 'planillera/o'
                and (grupo.modalidad_pago != 'COLECTIVO_BIN' or huerto.get('tipo_unidad') == 'BIN')):
            raise ValidationError(CAMBIO)
        cambio = base[tablas[Trabajador]].update_one(
            {'rut': trabajador.pk, 'usuario_id': persona['usuario_id'], 'cuartel_asignado_id': None},
            {'$set': {'cuartel_asignado_id': grupo.cuartel_id}}, session=sesion)
        if cambio.modified_count != 1:
            raise ValidationError(NO_PENDIENTE)
        _crear_miembro_mongo(base, documento, sesion)

    # Djongo transaction.atomic no garantiza rollback multidocumento. No existe
    # alternativa silenciosa sin sesión si MongoDB no admite transacciones.
    with base.client.start_session() as sesion:
        sesion.with_transaction(completar, read_concern=ReadConcern('snapshot'),
            write_concern=WriteConcern('majority'), read_preference=ReadPreference.PRIMARY,
            max_commit_time_ms=5000)


@autorizacion_fresca
def asignar_pendiente(*, usuario, rut, datos):
    exigir_rrhh(usuario)
    # También revalidar actor y selección al llamar directamente al servicio.
    actual = User.objects.get(pk=usuario.pk)
    exigir_rrhh(actual)
    formulario = AsignarCuadrillaForm(datos, usuario=actual)
    if not formulario.is_valid():
        raise ValidationError('Revisa la cuadrilla seleccionada y confirma la asignación.')
    grupo = formulario.grupos[formulario.cleaned_data['cuadrilla']]
    trabajador = Trabajador.objects.prefetch_related('usuario').get(pk=rut)
    validar_pendiente(trabajador)
    try:
        if connection.vendor == 'djongo':
            _asignar_mongo(actual, trabajador, grupo)
        else:
            atomic = transaction.atomic
            if connection.vendor == 'mongodb':
                from django_mongodb_backend.transaction import atomic
            with atomic():
                # Condición explícita; no trasladar a alguien asignado entre solicitudes.
                if Trabajador.objects.filter(pk=rut, cuartel_asignado__isnull=True).update(
                        cuartel_asignado_id=grupo.cuartel_id) != 1:
                    raise ValidationError(NO_PENDIENTE)
                trabajador.cuartel_asignado_id = grupo.cuartel_id
                miembro = MiembroCuadrilla(trabajador=trabajador, cuadrilla=grupo)
                miembro.full_clean()
                miembro.save(force_insert=True)
    except (IntegrityError, DuplicateKeyError):
        raise ValidationError(NO_PENDIENTE) from None
    return grupo
