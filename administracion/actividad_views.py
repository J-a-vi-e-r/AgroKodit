"""Consulta administrativa paginada, sin resolver responsables por asignación."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import DatabaseError
from django.http import Http404
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from pymongo.errors import PyMongoError

from .actividad import ACCIONES, MODULOS, SIN_DATOS, activa
from .models import ActividadAdministrativa
from .permisos import exigir_administrador_lectura

CHILE = ZoneInfo('America/Santiago')


class Filtros(forms.Form):
    desde = forms.DateField(required=False, widget=forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}))
    hasta = forms.DateField(required=False, widget=forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}))
    responsable = forms.RegexField(r'^(?:[0-9a-f]{24}|[0-9]{1,19})$', required=False,
                                   widget=forms.TextInput(attrs={'placeholder': 'ID de cuenta'}))
    modulo = forms.ChoiceField(label='Módulo', required=False, choices=[('', 'Todos'), *MODULOS.items()])
    accion = forms.ChoiceField(label='Acción', required=False, choices=[('', 'Todas'), *ACCIONES.items()])

    def clean(self):
        datos = super().clean()
        desde, hasta = datos.get('desde'), datos.get('hasta')
        if desde and hasta and desde > hasta:
            self.add_error('hasta', 'La fecha final debe ser igual o posterior al inicio.')
        for campo in ('desde', 'hasta'):
            if datos.get(campo) and not 2 <= datos[campo].year <= 9998:
                self.add_error(campo, 'Elige otra fecha.')
        return datos


@never_cache
@login_required
@require_GET
def listado(request):
    if not activa():
        raise Http404
    exigir_administrador_lectura(request.user)
    form = Filtros(request.GET)
    contexto = {'filtros': form}
    plantilla = 'administracion/actividad.html'
    if not form.is_valid():
        return render(request, plantilla, contexto, status=400)
    datos = form.cleaned_data
    criterios = {k: datos[k] for k in ('responsable', 'modulo', 'accion') if datos[k]}
    if datos['desde']:
        criterios['fecha__gte'] = datetime.combine(datos['desde'], time.min, CHILE)
    if datos['hasta']:
        criterios['fecha__lt'] = datetime.combine(datos['hasta'] + timedelta(days=1), time.min, CHILE)
    try:
        consulta = ActividadAdministrativa.objects.filter(**criterios)
        pagina = Paginator(consulta, 25).get_page(request.GET.get('pagina'))
        pagina.object_list = list(pagina.object_list)
    except (DatabaseError, PyMongoError):
        return render(request, plantilla, {'filtros': form, 'fallo': True}, status=503)
    for fila in pagina:
        fila.titulo = ACCIONES.get(fila.accion, SIN_DATOS)
        fila.seccion = MODULOS.get(fila.modulo, SIN_DATOS)
        fila.local = fila.fecha.astimezone(CHILE)
    contexto.update(pagina=pagina, filtrado=any(datos.values()))
    return render(request, plantilla, contexto)
