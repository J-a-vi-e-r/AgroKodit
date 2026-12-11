"""Validaciones comunes y eliminación individual sin cascadas ni cambios de esquema."""
import json
import math

from django import forms
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connections, router
from django.http import Http404
from django.shortcuts import get_object_or_404
from .permisos import exigir_administrador, autorizacion_fresca

from .models import (Predio, Huerto, Cuartel, Trabajador, RegistroCosecha,
                     Cuadrilla, TrazabilidadCosecha)


def clave_geografica(valor):
    return forms.IntegerField(min_value=1, max_value=9223372036854775807).clean(valor)


def _convertir_clave_geografica(modelo, valor):
    if modelo._meta.pk.get_internal_type() == 'ObjectIdAutoField':
        return modelo._meta.pk.to_python(valor)
    return clave_geografica(valor)


def obtener_geografico(modelo, clave):
    try:
        clave = _convertir_clave_geografica(modelo, clave)
    except ValidationError:
        raise Http404('Identificador de ubicación inválido.')
    return get_object_or_404(modelo, pk=clave)


class ReferenciaGeograficaField(forms.ModelChoiceField):
    def to_python(self, value):
        if value not in self.empty_values:
            modelo = self.queryset.model
            value = _convertir_clave_geografica(modelo, value.pk if isinstance(value, modelo) else value)
        return super().to_python(value)


def _limitar_referencias(formulario):
    for nombre in ('predio', 'huerto'):
        if nombre in formulario.fields:
            anterior = formulario.fields[nombre]
            formulario.fields[nombre] = ReferenciaGeograficaField(queryset=anterior.queryset,
                widget=anterior.widget, required=anterior.required, label=anterior.label,
                empty_label=anterior.empty_label)


def _alias(objeto):
    return objeto._state.db or router.db_for_write(type(objeto), instance=objeto)


def _trazas_referencian(objeto):
    alias = _alias(objeto)
    conexion = connections[alias]
    tabla = TrazabilidadCosecha._meta.db_table
    if tabla not in conexion.introspection.table_names():
        return False
    campo = {Predio: 'predio_id', Huerto: 'huerto_id', Cuartel: 'cuartel_id'}[type(objeto)]
    # Incluye recepciones incompletas y ubicaciones antiguas sin relaciones ORM.
    for fila in TrazabilidadCosecha.objects.using(alias).only('ubicacion_historica'):
        try:
            datos = json.loads(fila.ubicacion_historica)
        except (TypeError, ValueError):
            raise ValidationError('Hay trazabilidad con ubicación por revisar; no se puede eliminar o trasladar con seguridad.')
        if not isinstance(datos, dict) or datos.get(campo) is None:
            raise ValidationError('Hay trazabilidad con ubicación desconocida; revísala antes de eliminar o trasladar.')
        if str(datos[campo]) == str(objeto.pk):
            return True
    return False


def comprobar_eliminacion(objeto):
    """Solo admitir elementos vacíos: nunca eliminar hijos ni desasignar personal."""
    alias = _alias(objeto)
    if type(objeto) is Predio:
        dependencias = Huerto.objects.using(alias).filter(predio_id=objeto.pk).exists()
    elif type(objeto) is Huerto:
        dependencias = Cuartel.objects.using(alias).filter(huerto_id=objeto.pk).exists()
    elif type(objeto) is Cuartel:
        dependencias = (RegistroCosecha.objects.using(alias).filter(cuartel_id=objeto.pk).exists()
                        or Cuadrilla.objects.using(alias).filter(cuartel_id=objeto.pk).exists()
                        or Trabajador.objects.using(alias).filter(cuartel_asignado_id=objeto.pk).exists())
    else:
        raise PermissionDenied('El elemento no admite esta eliminación.')
    if dependencias or _trazas_referencian(objeto):
        raise ValidationError('No se puede eliminar: tiene elementos asociados, cosechas o trazabilidad. El historial y las asignaciones se conservan.')


@autorizacion_fresca
def eliminar_geografico(*, usuario, objeto):
    exigir_administrador(usuario)
    comprobar_eliminacion(objeto)
    alias = _alias(objeto)
    conexion = connections[alias]
    if conexion.vendor == 'mongodb':
        # El backend oficial compila este borrado directo sin el recolector de cascadas.
        type(objeto).objects.using(alias).filter(pk=objeto.pk)._raw_delete(alias)
        return
    tabla = conexion.ops.quote_name(objeto._meta.db_table)
    columna = conexion.ops.quote_name(objeto._meta.pk.column)
    clave = objeto._meta.pk.get_db_prep_value(objeto.pk, conexion)
    # No usar el recolector de cascadas de Django: solo puede borrarse este documento.
    # Una escritura concurrente nunca debe convertir un borrado vacío en un borrado de cosechas.
    with conexion.cursor() as cursor:
        # Djongo necesita el nombre de tabla en el filtro para no interpretar id.id.
        cursor.execute('DELETE FROM {} WHERE {}.{} = %s'.format(tabla, tabla, columna), [clave])


def validar_cambio_huerto(instancia, datos):
    if not instancia.pk:
        return
    alias = _alias(instancia)
    if datos.get('predio') is not None and datos['predio'].pk != instancia.predio_id:
        cuarteles = list(Cuartel.objects.using(alias).filter(huerto_id=instancia.pk).values_list('pk', flat=True))
        if (RegistroCosecha.objects.using(alias).filter(cuartel_id__in=cuarteles).exists()
                or Cuadrilla.objects.using(alias).filter(cuartel_id__in=cuarteles).exists()
                or Trabajador.objects.using(alias).filter(cuartel_asignado_id__in=cuarteles).exists()
                or _trazas_referencian(instancia)):
            raise ValidationError({'predio': 'No se puede trasladar un huerto con historial o asignaciones. Conserva su ubicación original.'})
    unidad = datos.get('tipo_unidad')
    if unidad is not None and unidad != instancia.tipo_unidad and unidad != 'BIN':
        cuarteles = list(Cuartel.objects.using(alias).filter(huerto_id=instancia.pk).values_list('pk', flat=True))
        if Cuadrilla.objects.using(alias).filter(cuartel_id__in=cuarteles, modalidad_pago='COLECTIVO_BIN').exists():
            raise ValidationError({'tipo_unidad': 'Este huerto tiene cuadrillas con pago colectivo por bin. Revisa su modalidad antes de cambiar la unidad.'})


class PredioValidadoForm(forms.ModelForm):
    class Meta:
        model = Predio
        fields = ('nombre', 'ubicacion')


class HuertoValidadoForm(forms.ModelForm):
    class Meta:
        model = Huerto
        fields = ('nombre', 'predio', 'estado_cosecha', 'tipo_unidad', 'tarifa_pago')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _limitar_referencias(self)
        if 'tarifa_pago' in self.fields:
            self.fields['tarifa_pago'] = forms.IntegerField(min_value=0, max_value=2147483647)

    def clean(self):
        datos = super().clean()
        validar_cambio_huerto(self.instance, datos)
        return datos


class CrearHuertoForm(HuertoValidadoForm):
    class Meta(HuertoValidadoForm.Meta):
        fields = ('nombre', 'predio')


class EditarHuertoForm(HuertoValidadoForm):
    class Meta(HuertoValidadoForm.Meta):
        fields = ('nombre', 'estado_cosecha')


class TarifaHuertoForm(HuertoValidadoForm):
    class Meta(HuertoValidadoForm.Meta):
        fields = ('tipo_unidad', 'tarifa_pago')


class CuartelValidadoForm(forms.ModelForm):
    hectareas = forms.FloatField(min_value=0)

    class Meta:
        model = Cuartel
        fields = ('nombre', 'huerto', 'hectareas')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _limitar_referencias(self)

    def clean_hectareas(self):
        valor = self.cleaned_data['hectareas']
        if not math.isfinite(valor) or valor <= 0:
            raise forms.ValidationError('Las hectáreas deben ser un número finito mayor que cero.')
        return valor

    def clean(self):
        datos = super().clean()
        nuevo = datos.get('huerto')
        if self.instance.pk and nuevo is not None and nuevo.pk != self.instance.huerto_id:
            alias = _alias(self.instance)
            if (RegistroCosecha.objects.using(alias).filter(cuartel_id=self.instance.pk).exists()
                    or Cuadrilla.objects.using(alias).filter(cuartel_id=self.instance.pk).exists()
                    or Trabajador.objects.using(alias).filter(cuartel_asignado_id=self.instance.pk).exists()
                    or _trazas_referencian(self.instance)):
                raise forms.ValidationError({'huerto': 'No se puede trasladar un cuartel con historial o asignaciones. Conserva su ubicación original.'})
        return datos


FORMULARIOS_GEOGRAFICOS = {Predio: PredioValidadoForm, Huerto: HuertoValidadoForm, Cuartel: CuartelValidadoForm}


@autorizacion_fresca
def guardar_desde_admin(*, usuario, objeto):
    """Revalidar también llamadas directas a save_model, con una copia anterior real."""
    exigir_administrador(usuario)
    clase = FORMULARIOS_GEOGRAFICOS.get(type(objeto))
    if clase is None:
        raise PermissionDenied
    anterior = type(objeto).objects.using(_alias(objeto)).filter(pk=objeto.pk).first() if objeto.pk else None
    datos = {nombre: getattr(objeto, objeto._meta.get_field(nombre).attname) for nombre in clase.Meta.fields}
    formulario = clase(datos, instance=anterior)
    if not formulario.is_valid():
        raise ValidationError(formulario.errors.as_data())
    guardado = formulario.save()
    objeto.pk = guardado.pk
    objeto._state.db = guardado._state.db
    objeto._state.adding = False
