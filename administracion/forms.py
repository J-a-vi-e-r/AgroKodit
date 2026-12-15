import math
import uuid

from django import forms
from django.contrib.auth.models import User

from .models import Trabajador, RegistroCosecha


def cuarteles_autorizados(usuario, cuadrillas=None):
    from .models import Cuadrilla
    grupos = cuadrillas if cuadrillas is not None else Cuadrilla.objects.filter(planillera_id=usuario.pk)
    ids = {grupo.cuartel_id for grupo in grupos}
    propio = Trabajador.objects.filter(usuario_id=usuario.pk).values_list('cuartel_asignado_id', flat=True).first()
    if propio is not None:
        ids.add(propio)
    return ids


def trabajadores_cosecha(usuario=None):
    # Materializar los identificadores evita JOIN y subconsultas en Djongo.
    # IN expresa la condición booleana explícitamente, sin WHERE is_active aislado.
    usuarios_activos = list(User.objects.filter(is_active__in=[True]).values_list('pk', flat=True))
    consulta = Trabajador.objects.filter(
        usuario_id__in=usuarios_activos, cargo__in=['Temporero/a', 'Temporero', 'TEMPORERO'],
    ).order_by('rut')
    if usuario is not None:
        from .models import Cuadrilla, MiembroCuadrilla
        grupos = list(Cuadrilla.objects.filter(planillera_id=usuario.pk))
        propias = {grupo.pk: grupo.cuartel_id for grupo in grupos}
        cuarteles = cuarteles_autorizados(usuario, grupos)
        miembros = {miembro.trabajador_id: miembro.cuadrilla_id for miembro in MiembroCuadrilla.objects.all()}
        # Sin cuadrilla, solo su cuartel autorizado; con cuadrilla, debe ser propia y coherente.
        permitidos = [t.pk for t in consulta if
            (t.pk in miembros and miembros[t.pk] in propias and t.cuartel_asignado_id == propias[miembros[t.pk]]) or
            (t.pk not in miembros and t.cuartel_asignado_id in cuarteles)]
        consulta = consulta.filter(pk__in=permitidos)
    return consulta


class TrabajadorField(forms.ModelChoiceField):
    def label_from_instance(self, trabajador):
        return trabajador.usuario.get_full_name() or 'Nombre no disponible'


class BinCuadrillaForm(forms.Form):
    cuadrilla = forms.ModelChoiceField(queryset=None, widget=forms.Select(attrs={'class': 'form-select'}))
    entrega_uuid = forms.UUIDField(widget=forms.HiddenInput())
    confirmar = forms.BooleanField(required=False, label='Confirmo que todos los bines y aportes de hoy están registrados.')

    def __init__(self, *args, usuario, **kwargs):
        from .servicios_cuadrillas import cuadrillas_asignadas
        super().__init__(*args, **kwargs)
        self.fields['cuadrilla'].queryset = cuadrillas_asignadas(usuario)


class RegistroCosechaForm(forms.Form):
    trabajador = TrabajadorField(
        queryset=Trabajador.objects.none(), label='Trabajador', empty_label='Selecciona un trabajador',
        widget=forms.Select(attrs={'class': 'form-select form-select-lg'}),
    )
    cantidad = forms.FloatField(
        label='Cantidad cosechada',
        widget=forms.NumberInput(attrs={'class': 'form-control form-control-lg', 'step': 'any', 'min': '0', 'inputmode': 'decimal'}),
    )
    entrega_uuid = forms.UUIDField(widget=forms.HiddenInput())
    trabajador_qr = forms.UUIDField(required=False, widget=forms.HiddenInput())

    def __init__(self, *args, usuario=None, preparar_selector=True, **kwargs):
        super().__init__(*args, **kwargs)
        if preparar_selector:
            self.fields['trabajador'].queryset = trabajadores_cosecha(usuario)

    def clean_cantidad(self):
        cantidad = self.cleaned_data['cantidad']
        if not math.isfinite(cantidad) or cantidad <= 0:
            raise forms.ValidationError('Ingresa una cantidad mayor que cero y finita.')
        return cantidad

    def clean(self):
        datos = super().clean()
        trabajador, cantidad = datos.get('trabajador'), datos.get('cantidad')
        if trabajador is not None and datos.get('trabajador_qr') and trabajador.qr_uuid != datos['trabajador_qr']:
            self.add_error('trabajador', 'El QR no corresponde al trabajador seleccionado.')
        if trabajador is not None and cantidad is not None and trabajador.cuartel_asignado:
            identificador = datos.get('entrega_uuid')
            # El servicio decide si un UUID existente es un reintento válido.
            reintento = identificador and RegistroCosecha.objects.filter(entrega_uuid=identificador).exists()
            from .servicios_cuadrillas import datos_modalidad
            capacho = trabajador.cuartel_asignado.huerto.tipo_unidad == 'CAPACHO' or datos_modalidad(trabajador).get('aporte', False)
            if not reintento and capacho and cantidad != 1:
                self.add_error('cantidad', 'Cada entrega por CAPACHO debe registrar exactamente 1 capacho.')
        return datos


class PlanilleraField(forms.ModelChoiceField):
    def label_from_instance(self, usuario):
        return usuario.get_full_name() or usuario.username


class CuadrillaForm(forms.Form):
    operacion_uuid = forms.UUIDField(required=False, initial=uuid.uuid4, widget=forms.HiddenInput())
    nombre = forms.CharField(max_length=100, label='Nombre de la cuadrilla')
    cuartel = forms.ModelChoiceField(queryset=None, label='Cuartel', empty_label='Selecciona un cuartel')
    modalidad_pago = forms.ChoiceField(choices=[('INDIVIDUAL', 'Individual por entregas'), ('COLECTIVO_BIN', 'Colectivo por bin')], initial='INDIVIDUAL', label='Modalidad de pago', required=False)
    planillera = PlanilleraField(queryset=User.objects.none(), label='Planillera/o', empty_label='Selecciona una planillera')
    jefe = PlanilleraField(queryset=User.objects.none(), label='Jefe/a de Cuadrilla', required=False,
                          empty_label='Sin jefe asignado')
    trabajadores = forms.ModelMultipleChoiceField(queryset=Trabajador.objects.none(), required=False,
                                                 label='Trabajadores', widget=forms.CheckboxSelectMultiple())

    def __init__(self, *args, instancia=None, datos_lectura=None, **kwargs):
        from .models import Cuartel, MiembroCuadrilla
        from .models import AsignacionJefeCuadrilla
        from .panel_jefe import asignaciones_disponibles
        from .permisos import CARGOS_JEFE_CUADRILLA
        self.instancia = instancia
        super().__init__(*args, **kwargs)
        # Precargar relaciones mediante consultas separadas evita N+1 sin JOIN en Djongo.
        self.fields['cuartel'].queryset = Cuartel.objects.order_by('nombre').prefetch_related('huerto__predio')
        # Solo formularios sin datos enviados: informacion comun del mismo GET.
        # Un POST nunca confia en esta instantanea, tampoco si un llamador la pasa.
        self.datos_lectura = None
        if not self.is_bound:
            self.datos_lectura = datos_lectura if datos_lectura is not None else {
                'perfiles': list(Trabajador.objects.all()),
                'activos': set(User.objects.filter(is_active__in=[True]).values_list('pk', flat=True)),
                'miembros': list(MiembroCuadrilla.objects.all()),
                'supervision': asignaciones_disponibles(),
            }
        perfiles = self.datos_lectura['perfiles'] if self.datos_lectura is not None else list(Trabajador.objects.all())
        ids_planilleras = [perfil.usuario_id for perfil in perfiles
                          if perfil.cargo.strip().casefold() == 'planillera/o']
        self.fields['planillera'].queryset = User.objects.filter(pk__in=ids_planilleras, is_active__in=[True]).order_by('first_name', 'username')
        self.asignaciones_habilitadas = (self.datos_lectura['supervision'] if self.datos_lectura is not None
                                        else asignaciones_disponibles())
        ids_jefes = [perfil.usuario_id for perfil in perfiles
                     if perfil.cargo.strip().casefold() in CARGOS_JEFE_CUADRILLA]
        self.fields['jefe'].queryset = User.objects.filter(pk__in=ids_jefes, is_active__in=[True]).order_by('first_name', 'username')
        self.fields['jefe'].disabled = not self.asignaciones_habilitadas
        miembros = self.datos_lectura['miembros'] if self.datos_lectura is not None else MiembroCuadrilla.objects.all()
        ocupados = {miembro.trabajador_id for miembro in miembros
                    if instancia is None or miembro.cuadrilla_id != instancia.pk}
        if self.datos_lectura is not None:
            # Mismos cargos exactos y cuentas activas que trabajadores_cosecha().
            disponibles = {p.pk for p in perfiles if p.usuario_id in self.datos_lectura['activos']
                           and p.cargo in ('Temporero/a', 'Temporero', 'TEMPORERO') and p.pk not in ocupados}
        else:
            disponibles = {trabajador.pk for trabajador in trabajadores_cosecha() if trabajador.pk not in ocupados}
        if instancia is not None:
            # Conservar integrantes actuales inactivos al editar la cuadrilla; no
            # permitir nuevas incorporaciones de inactivos ni perder vínculos en silencio.
            if self.datos_lectura is not None:
                actuales = [m.trabajador_id for m in miembros if m.cuadrilla_id == instancia.pk]
                actuales_ids = set(actuales)
                disponibles.update(p.pk for p in perfiles if p.pk in actuales_ids
                                    and p.cargo in ('Temporero/a', 'Temporero', 'TEMPORERO'))
            else:
                actuales = list(MiembroCuadrilla.objects.filter(cuadrilla_id=instancia.pk).values_list('trabajador_id', flat=True))
                disponibles.update(Trabajador.objects.filter(pk__in=actuales,
                    cargo__in=['Temporero/a', 'Temporero', 'TEMPORERO']).values_list('pk', flat=True))
        self.fields['trabajadores'].queryset = Trabajador.objects.filter(pk__in=disponibles).order_by('rut').prefetch_related('usuario', 'cuartel_asignado')
        self.candidatos_lectura = None
        if self.datos_lectura is not None:
            from django.db.models import prefetch_related_objects
            self.candidatos_lectura = sorted((p for p in perfiles if p.pk in disponibles), key=lambda p: p.pk)
            prefetch_related_objects(self.candidatos_lectura, 'usuario', 'cuartel_asignado')
        if instancia is not None and not self.is_bound:
            self.initial.update(nombre=instancia.nombre, cuartel=instancia.cuartel_id, planillera=instancia.planillera_id, modalidad_pago=instancia.modalidad_pago,
                                trabajadores=actuales)
            if self.asignaciones_habilitadas:
                asignacion = AsignacionJefeCuadrilla.objects.filter(cuadrilla_id=instancia.pk).first()
                self.initial['jefe'] = asignacion.jefe_id if asignacion else None
        for nombre, campo in self.fields.items():
            if nombre != 'trabajadores':
                campo.widget.attrs['class'] = 'form-select' if isinstance(campo, (forms.ModelChoiceField, forms.ChoiceField)) else 'form-control'

    def clean(self):
        datos = super().clean()
        if not self.asignaciones_habilitadas and self.data.get('jefe'):
            self.add_error('jefe', 'La asignación requiere aplicar y verificar primero la migración 0017.')
        cuartel = datos.get('cuartel')
        datos['modalidad_pago'] = datos.get('modalidad_pago') or (self.instancia.modalidad_pago if self.instancia else 'INDIVIDUAL')
        if cuartel and datos['modalidad_pago'] == 'COLECTIVO_BIN' and cuartel.huerto.tipo_unidad != 'BIN':
            self.add_error('cuartel', 'El pago colectivo requiere un huerto con tarifa por BIN. Para otras unidades selecciona pago individual.')
        trabajadores = datos.get('trabajadores')
        if cuartel is not None and trabajadores is not None:
            if any(trabajador.cuartel_asignado_id != cuartel.pk for trabajador in trabajadores):
                self.add_error('trabajadores', 'Selecciona solo trabajadores asignados a este cuartel. Puedes cambiar su asignación en Personal y Trabajadores.')
        return datos
