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

    def __init__(self, *args, instancia=None, datos_lectura=None, solo_validar=False, **kwargs):
        from .models import Cuartel, MiembroCuadrilla
        from .models import AsignacionJefeCuadrilla
        from .panel_jefe import asignaciones_disponibles
        from .permisos import CARGOS_JEFE_CUADRILLA
        self.instancia = instancia
        super().__init__(*args, **kwargs)
        cuarteles = Cuartel.objects.order_by('nombre')
        self.fields['cuartel'].queryset = cuarteles.prefetch_related('huerto')
        # Compartir solo lecturas del mismo GET. Cada envío obtiene su propio catálogo.
        sin_integrantes = solo_validar and self.is_bound and not self['trabajadores'].value()
        if self.is_bound or datos_lectura is None:
            usuarios = User.objects.only('first_name', 'last_name', 'username', 'is_active').order_by('first_name', 'username')
            perfiles = Trabajador.objects.only('usuario_id', 'cargo', 'cuartel_asignado_id')
            datos_lectura = {
                'usuarios': {} if sin_integrantes else {u.pk: u for u in usuarios},
                'perfiles': {p.pk: p for p in perfiles},
                'miembros': [] if sin_integrantes else list(MiembroCuadrilla.objects.all()),
                'supervision': asignaciones_disponibles(),
            }
        self.datos_lectura = datos_lectura
        usuarios = datos_lectura['usuarios']
        perfiles = datos_lectura['perfiles']
        miembros = datos_lectura['miembros']
        self.asignaciones_habilitadas = datos_lectura['supervision']
        self.fields['jefe'].disabled = not self.asignaciones_habilitadas
        cargos = {p.usuario_id: p.cargo.strip().casefold() for p in perfiles.values()}
        for nombre, roles in (('planillera', ('planillera/o',)), ('jefe', CARGOS_JEFE_CUADRILLA)):
            campo = self.fields[nombre]
            ids = {pk for pk, cargo in cargos.items() if cargo in roles}
            campo.queryset = User.objects.filter(pk__in=list(ids), is_active__in=[True]).order_by('first_name', 'username')
            if not self.is_bound:
                opciones = [u for u in usuarios.values() if u.is_active and u.pk in ids]
                campo.choices = [('', campo.empty_label)] + [(u.pk, campo.label_from_instance(u)) for u in opciones]

        ocupados = {m.trabajador_id for m in miembros if not instancia or m.cuadrilla_id != instancia.pk}
        actuales = [m.trabajador_id for m in miembros if instancia and m.cuadrilla_id == instancia.pk]
        conservar = set(actuales)
        disponibles = []
        for perfil in perfiles.values():
            cuenta = usuarios.get(perfil.usuario_id)
            if cuenta is not None:
                perfil.usuario = cuenta
            if perfil.cargo not in ('Temporero/a', 'Temporero', 'TEMPORERO'):
                continue
            if perfil.pk in conservar or (cuenta and cuenta.is_active and perfil.pk not in ocupados):
                disponibles.append(perfil)
        self.fields['trabajadores'].queryset = Trabajador.objects.filter(pk__in=[p.pk for p in disponibles]).order_by('rut')
        self.candidatos_lectura = sorted(disponibles, key=lambda p: p.pk)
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
